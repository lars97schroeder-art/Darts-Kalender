#!/usr/bin/env python3
"""Baut docs/darts.ics für die PDC Darts-WM (jedes Jahr Dezember/Januar).

Quelle: darts1.de/Startzeiten (Uhrzeit je Match; deutsche Zeit = Schweizer Zeit).
Bekannte Matches stehen in data/matches.json. Gefundenes ergänzt oder
aktualisiert diese Liste; liefert die Quelle nichts, bleibt alles wie es ist.
Testen mit lokaler Kopie der Seite:  python scripts/update.py seite.html
"""
import json
import re
import sys
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import unescape
from zoneinfo import ZoneInfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAYERS = ROOT / "data" / "players.json"
MATCHES = ROOT / "data" / "matches.json"
NAMES = ROOT / "data" / "names.json"
RANKING = ROOT / "data" / "ranking.json"
ICS = ROOT / "docs" / "darts.ics"
def season(today=None):
    """WM-Saison: Startjahr Y, Zeitraum 1. Dezember Y bis 5. Januar Y+1."""
    today = today or datetime.now(ZoneInfo("Europe/Zurich")).date()
    y = today.year if today.month >= 7 else today.year - 1
    return y, date(y, 12, 1), date(y + 1, 1, 5)


SEASON, FIRST_DAY, LAST_DAY = season()
SEASON_NAME = f"{SEASON}/{(SEASON + 1) % 100:02d}"
DARTS1 = "https://www.darts1.de/dart-wm/dart-wm-startzeiten.php"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")
ROUND_ORDER = ["1. Runde", "2. Runde", "3. Runde", "Achtelfinale", "Viertelfinale", "Halbfinale", "Finale"]


# ---------------------------------------------------------------- Hilfen
def name_key(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z ]+", " ", s).split())


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", errors="replace")


def round_from_number(n):
    """Runde aus der Spielnummer im Turnierbaum (128 Spieler), unabhängig davon,
    wie die Seite die Runde nennt: 1–64 = 1. Runde, 65–96 = 2. Runde, 97–112 = 3. Runde,
    113–120 = Achtelfinale, 121–124 = Viertelfinale, 125–126 = Halbfinale, 127 = Finale."""
    for last, name in zip((64, 96, 112, 120, 124, 126, 127), ROUND_ORDER):
        if 1 <= n <= last:
            return name
    return None


def round_from_label(text):
    t = text.lower()
    if "halbfinal" in t:
        return "Halbfinale"
    if "viertelfinal" in t:
        return "Viertelfinale"
    if "achtelfinal" in t:
        return "Achtelfinale"
    if "finale" in t:
        return "Finale"
    m = re.search(r"(\d)\.\s*runde", t)
    if m and 1 <= int(m.group(1)) <= 4:  # darts1.de nennt das Achtelfinale "4.Runde"
        return ROUND_ORDER[int(m.group(1)) - 1]
    return None


# ------------------------------------------------------- Quelle: darts1.de
# Aufbau: <p class="event"> mit <time datetime="2026-12-13T20:00"> und
# <span itemprop="name">4 x 1.Runde ...</span>, danach <table class="spielplan">
# mit Zeilen <tr id="SpielNN"><td>A</td><td>21:15 Uhr | 3:2</td><td>B</td></tr>
EVENT_RE = re.compile(r'<time[^>]*datetime="(\d{4}-\d\d-\d\d)T(\d\d):(\d\d)".*?'
                      r'itemprop="name"[^>]*>(.*?)</span>(.*?)(?=<p class="event"|\Z)', re.S)
ROW_RE = re.compile(r'<tr id="Spiel(\d+)">\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>', re.S)
MATCH_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")


def text(fragment):
    fragment = re.sub(r"<!--.*?-->", "", fragment, flags=re.S)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", unescape(fragment)).strip()


def session_rounds(label, n):
    """'2 x 3.Runde, 2 x Achtelfinale' -> Runde je Zeile."""
    rounds = [round_from_label(r) for c, r in re.findall(r"(\d+)\s*x\s*([^,(]+)", label) for _ in range(int(c))]
    rounds += [round_from_label(label)] * max(0, n - len(rounds))
    return rounds[:n]


def source_darts1(html):
    out = []
    for d, hh, mm, label, body in EVENT_RE.findall(html):
        day = date.fromisoformat(d)
        if not FIRST_DAY <= day <= LAST_DAY:
            continue
        rows = ROW_RE.findall(body)
        rounds = session_rounds(text(label), len(rows))
        sess = datetime(day.year, day.month, day.day, int(hh), int(mm))
        gap = 180 // (len(rows) - 1) if len(rows) > 1 else 0
        for i, (num, a, mid, b) in enumerate(rows):
            a, b, mid = text(a), text(b), text(mid)
            if not a or not b or re.search(r"sieger|winner|verlierer|\bTBA\b", a + " " + b, re.I):
                continue
            # Gegner noch offen: eine Seite steht fest, die andere ist "Bunting / Sakai"
            # (Sieger eines noch nicht gespielten Matches). Größere Platzhalter überspringen.
            slashes = sorted((a.count("/"), b.count("/")))
            if slashes != [0, 0] and slashes != [0, 1]:
                continue
            tm = MATCH_TIME_RE.search(mid) if "Uhr" in mid else None
            if tm:
                t = f"{int(tm.group(1)):02d}:{tm.group(2)}"
            else:  # schon gespielt (Ergebnis statt Uhrzeit): Zeit aus Position schätzen
                t = (sess + timedelta(minutes=15 + i * gap)).strftime("%H:%M")
            rnd = round_from_number(int(num)) or rounds[i]
            score = re.fullmatch(r"(\d+)\s*:\s*(\d+)", mid) if not tm else None
            loser = None
            if score and int(score.group(1)) != int(score.group(2)):
                loser = "b" if int(score.group(1)) > int(score.group(2)) else "a"
            if rnd:
                out.append({"a": a, "b": b, "round": rnd, "date": d, "time": t, "src": "darts1.de",
                            "loser": loser, "num": int(num)})
    return out


# ------------------------------------------------------- Weltrangliste
OOM_URL = "https://www.darts1.de/ranglisten/PDC-Order-of-Merit.php"
OOM_ROW_RE = re.compile(r"<tr>\s*<td>\s*(\d+)\s*</td>\s*<td>(.*?)</td>", re.S)


def load_ranking(offline):
    """PDC Order of Merit von darts1.de; bei Problemen der zuletzt gespeicherte Stand."""
    saved = json.loads(RANKING.read_text(encoding="utf-8"))["ranking"] if RANKING.exists() else []
    if offline:
        return saved
    try:
        rows = sorted((int(n), text(name)) for n, name in OOM_ROW_RE.findall(fetch(OOM_URL)))
        ranking = [name for _, name in rows if name]
        if len(ranking) >= 32:
            if ranking != saved:
                RANKING.write_text(json.dumps({"ranking": ranking}, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
            return ranking
        print(f"WARNUNG: Weltrangliste nur {len(ranking)} Einträge – nehme gespeicherten Stand.")
    except Exception as e:
        print(f"Weltrangliste nicht abrufbar: {e}")
    return saved


def top_remaining(ranking, raw, n):
    """Die n bestplatzierten Spieler, die im WM-Feld stehen und noch nicht verloren haben."""
    field = {name_key(x) for r in raw for x in (r["a"], r["b"]) if "/" not in x}
    out = {name_key(r[r["loser"]]) for r in raw if r.get("loser")}
    top = [p for p in ranking if name_key(p) in field and name_key(p) not in out]
    return top[:n], out


# ------------------------------------------------------------ Zusammenführen
def assign(raw, players):
    """Paarungen -> unsere Matches. Wer in players.json weiter oben steht, steht vorne."""
    rank = {name_key(p): i for i, p in enumerate(players)}
    pretty = {name_key(p): p for p in players}
    out = []
    for r in raw:
        ka, kb = name_key(r["a"]), name_key(r["b"])
        tracked = [k for k in (ka, kb) if k in rank]
        if not tracked:
            continue
        me = min(tracked, key=rank.get)
        opp = r["b"] if me == ka else r["a"]
        out.append({"player": pretty[me], "opponent": pretty.get(name_key(opp), opp),
                    "round": r["round"], "date": r["date"], "time": r["time"], "src": r["src"],
                    "num": r["num"]})
    return out


FIELDS = ("player", "opponent", "round", "date", "time")


def merge(store, found, now):
    """Kalender jedes Mal komplett aus der Seite neu aufbauen. Schlüssel ist die feste
    Spielnummer im Turnierbaum (Spiel001–Spiel127): ändert sich Gegner, Zeit oder
    Reihenfolge, wird derselbe Termin aktualisiert statt ein neuer angelegt.
    Liefert die Seite nichts, bleibt der alte Stand."""
    if not found:
        return store, False
    new = {}
    for f in found:
        key = f"Spiel{f['num']:03d}"
        if key in new:
            continue
        old = store.get(key)
        if old and all(old.get(x) == f[x] for x in FIELDS):
            new[key] = old
        else:
            print("NEU:" if not old else "GEÄNDERT:", key, {x: f[x] for x in FIELDS})
            new[key] = {x: f[x] for x in FIELDS + ("src",)} | {"updated": now}
    for k in sorted(set(store) - set(new)):
        print("ENTFERNT:", k, {x: store[k].get(x) for x in FIELDS})
    return new, new != store


# -------------------------------------------------------------- Kalender
def esc(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line):
    b, out = line.encode(), []
    while len(b) > 75:
        cut = 75 if not out else 74
        while (b[cut] & 0xC0) == 0x80:
            cut -= 1
        out.append(b[:cut].decode())
        b = b[cut:]
    out.append(b.decode())
    return "\r\n ".join(out)


VTIMEZONE = [
    "BEGIN:VTIMEZONE", "TZID:Europe/Zurich",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200", "TZNAME:CEST",
    "DTSTART:19700329T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
    "BEGIN:STANDARD", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "TZNAME:CET",
    "DTSTART:19701025T030000", "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
    "END:VTIMEZONE",
]


INITIAL_RE = re.compile(r"^((?:[A-ZÄÖÜ]\.\s*)+)(.+)$")


def full_names(raw, overrides):
    """Abgekürzte Namen ('M.Vandenbogaerde') zu vollen Namen auflösen:
    zuerst names.json, sonst ein eindeutig passender voller Name von derselben Seite."""
    known = {x for r in raw for x in (r["a"], r["b"]) if not INITIAL_RE.match(x) and "/" not in x}

    def from_surname(part):
        """'Bunting' -> 'Stephen Bunting', 'Ra.Smith' -> 'Raymond Smith' (aus Namen derselben Seite)."""
        part = part.strip()
        m = re.match(r"^([A-ZÄÖÜ][a-zäöü]?)\.\s*(.+)$", part)
        first, last = (m.group(1), m.group(2)) if m else ("", part)
        hits = [k for k in known if (k.endswith(" " + last) or k == last) and k.startswith(first)]
        return hits[0] if len(hits) == 1 else overrides.get(part, part)

    def resolve(name):
        if "/" in name:  # Gegner noch offen
            return " oder ".join(from_surname(x) for x in name.split("/"))
        if name in overrides:
            return overrides[name]
        m = INITIAL_RE.match(name)
        if not m:
            return name
        first, last = m.group(1)[0], m.group(2).strip()
        hits = [k for k in known if k.endswith(" " + last) and k.startswith(first)]
        if len(hits) == 1:
            return hits[0]
        print(f"HINWEIS: Voller Name für '{name}' unbekannt – bitte in data/names.json eintragen.")
        return name

    for r in raw:
        r["a"], r["b"] = resolve(r["a"]), resolve(r["b"])
    return raw


def build_ics(store, now_local, shown):
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//darts-wm-kalender//DE",
           "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
           f"X-WR-CALNAME:Darts-WM {SEASON_NAME}", "X-WR-TIMEZONE:Europe/Zurich",
           "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"] + VTIMEZONE
    for key, m in sorted(store.items(), key=lambda kv: (kv[1]["date"], kv[1]["time"], kv[0])):
        start = datetime.strptime(f"{m['date']} {m['time']}", "%Y-%m-%d %H:%M")
        long_match = ROUND_ORDER.index(m["round"]) >= 2
        end = start + timedelta(hours=1, minutes=30 if long_match else 0)
        if end + timedelta(hours=1) < now_local:  # gespielte Matches nicht mehr anzeigen
            continue
        # Nicht in den nächsten Tag ragen lassen: spätestens 23:59 Uhr Schluss
        end = min(end, start.replace(hour=23, minute=59))
        if name_key(m["player"]) not in shown and name_key(m["opponent"]) not in shown:
            continue  # Spieler gehört nicht mehr zu den angezeigten (z. B. aus den Top 10 gerutscht)
        open_opp = " oder " in m["opponent"]
        title = f"{m['player']} ({m['round']})" if open_opp else f"{m['player']} - {m['opponent']} ({m['round']})"
        tentative = m["round"] != "1. Runde"
        note = "VORLÄUFIG: Die Reihenfolge ab der 2. Runde kann sich noch ändern.\n" if tentative else ""
        desc = (f"PDC World Darts Championship {SEASON_NAME}, Alexandra Palace London.\n"
                + (f"Gegner noch offen: Sieger aus {m['opponent']}\n" if open_opp
                   else f"{m['player']} vs. {m['opponent']}\n") + note +
                f"Zeit in Schweizer Lokalzeit. Quelle: {DARTS1}")
        uid = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-") + f"@darts-wm-{SEASON + 1}"
        out += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{m['updated']}", f"LAST-MODIFIED:{m['updated']}",
                f"DTSTART;TZID=Europe/Zurich:{start:%Y%m%dT%H%M%S}",
                f"DTEND;TZID=Europe/Zurich:{end:%Y%m%dT%H%M%S}",
                f"SUMMARY:{esc(title)}", f"DESCRIPTION:{esc(desc)}",
                "LOCATION:Alexandra Palace\\, London",
                "STATUS:" + ("TENTATIVE" if tentative else "CONFIRMED"), "TRANSP:TRANSPARENT",
                "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{esc(title)}",
                "TRIGGER:-PT30M", "END:VALARM", "END:VEVENT"]
    out.append("END:VCALENDAR")
    return "\r\n".join(fold(x) for x in out) + "\r\n"


# ------------------------------------------------------------------ Start
def main():
    cfg = json.loads(PLAYERS.read_text(encoding="utf-8"))
    always, top_n = cfg["immer"], cfg.get("top_n", 10)
    store = json.loads(MATCHES.read_text(encoding="utf-8"))["matches"]
    try:
        html = Path(sys.argv[1]).read_text(encoding="utf-8") if len(sys.argv) > 1 else fetch(DARTS1)
    except Exception as e:
        print(f"darts1.de nicht abrufbar: {e}")
        html = ""
    overrides = json.loads(NAMES.read_text(encoding="utf-8"))["names"]
    raw = full_names(source_darts1(html), overrides)
    for m in store.values():  # auch schon gespeicherte Kurz-Namen ersetzen
        m["opponent"] = overrides.get(m["opponent"], m["opponent"])
    print(f"darts1.de: {len(raw)} Paarungen erkannt")
    ranking = load_ranking(offline=len(sys.argv) > 1)
    top, eliminated = top_remaining(ranking, raw, top_n) if raw else (cfg.get("letzte_top", []), set())
    if raw and top != cfg.get("letzte_top"):
        cfg["letzte_top"] = top
        PLAYERS.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Top {top_n} noch im Turnier: {', '.join(top)}")
    field = {name_key(x) for r in raw for x in (r["a"], r["b"]) if "/" not in x}
    missing = [p for p in always if field and name_key(p) not in field]
    if missing:
        print(f"HINWEIS: Nicht im WM-Feld {SEASON_NAME}: {', '.join(missing)} – data/players.json prüfen.")
    players = always + [p for p in top if name_key(p) not in {name_key(x) for x in always}]
    found = assign(raw, players)
    print(f"{len(found)} Matches unserer Spieler:")
    for f in found:
        print(f"  {f['date']} {f['time']}  {f['player']} - {f['opponent']} ({f['round']})")
    if not found:
        print("WARNUNG: Nichts erkannt – Kalender bleibt auf dem letzten Stand.")

    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    store, changed = merge(store, found, now)
    if changed:
        MATCHES.write_text(json.dumps({"matches": store}, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    ICS.parent.mkdir(exist_ok=True)
    now_local = datetime.now(ZoneInfo("Europe/Zurich")).replace(tzinfo=None)
    ics = build_ics(store, now_local, {name_key(p) for p in players})
    ICS.write_text(ics, encoding="utf-8", newline="")
    print(f"{ics.count('BEGIN:VEVENT')} kommende Termine in {ICS.relative_to(ROOT)} "
          f"({len(store)} insgesamt bekannt)")


if __name__ == "__main__":
    main()
