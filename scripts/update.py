#!/usr/bin/env python3
"""Baut docs/darts.ics für die PDC Darts-WM 2026/27.

Quellen (beide werden versucht, Ausfälle schaden nicht):
  1. darts1.de/Startzeiten  – genaue Uhrzeit je Match (hat Vorrang)
  2. Sofascore-API          – strukturierte Daten, findet neue Paarungen

Bekannte Matches stehen in data/matches.json. Gefundenes ergänzt oder
aktualisiert diese Liste; liefert keine Quelle etwas, bleibt alles wie es ist.
"""
import json
import re
import sys
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
PLAYERS = ROOT / "data" / "players.json"
MATCHES = ROOT / "data" / "matches.json"
ICS = ROOT / "docs" / "darts.ics"
ZURICH = ZoneInfo("Europe/Zurich")
FIRST_DAY, LAST_DAY = date(2026, 12, 11), date(2027, 1, 3)
DARTS1 = "https://www.darts1.de/dart-wm/dart-wm-startzeiten.php"
SOFA = "https://api.sofascore.com/api/v1/sport/darts/scheduled-events/{}"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")
ROUND_ORDER = ["1. Runde", "2. Runde", "3. Runde", "Achtelfinale", "Viertelfinale", "Halbfinale", "Finale"]


# ---------------------------------------------------------------- Hilfen
def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]+", " ", s).split()


def name_key(s):
    """'Littler, Luke' und 'Luke Littler' -> gleicher Schlüssel."""
    if "," in s:
        last, first = s.split(",", 1)
        s = f"{first} {last}"
    return " ".join(norm(s))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", errors="replace")


def round_from_date(d):
    if d <= date(2026, 12, 19):
        return "1. Runde"
    if d <= date(2026, 12, 23):
        return "2. Runde"
    if d <= date(2026, 12, 28):
        return "3. Runde"
    return {date(2027, 1, 1): "Viertelfinale", date(2027, 1, 2): "Halbfinale",
            date(2027, 1, 3): "Finale"}.get(d)  # 29./30.12. nicht eindeutig


def round_from_label(text):
    t = text.lower()
    if "semi" in t or "halbfinal" in t:
        return "Halbfinale"
    if "quarter" in t or "viertelfinal" in t:
        return "Viertelfinale"
    if "achtelfinal" in t or "round of 16" in t or "1/8" in t:
        return "Achtelfinale"
    if re.search(r"\bfinale?\b", t):
        return "Finale"
    for n, alts in ((1, ("round of 128", "1/64")), (2, ("round of 64", "1/32")), (3, ("round of 32", "1/16"))):
        if any(a in t for a in alts):
            return f"{n}. Runde"
    m = re.search(r"(?:(\d)\.\s*runde|round\s*(\d))", t)
    if m:
        n = int(m.group(1) or m.group(2))
        return ROUND_ORDER[n - 1] if 1 <= n <= 3 else None
    return None


# ------------------------------------------------------- Quelle: darts1.de
class TextLines(HTMLParser):
    BLOCK = {"p", "div", "tr", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}

    def __init__(self):
        super().__init__()
        self.lines, self.cur, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.flush()
        elif tag in ("td", "th"):
            self.cur.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.cur.append(data)

    def flush(self):
        line = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        if line:
            self.lines.append(line)
        self.cur = []


DATE_RE = re.compile(r"(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag),?\s+"
                     r"(\d{1,2})\.\s*(Dezember|Januar)\s+(\d{4})", re.I)
TIME_RE = re.compile(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b")
ROUND_RE = re.compile(r"\d\.\s*Runde|Achtelfinale|Viertelfinale|Halbfinale|Finale", re.I)
SPLIT_RE = re.compile(r"\s+[-–—]\s+|\s+vs\.?\s+|\s+gegen\s+", re.I)
PLACEHOLDER_RE = re.compile(r"sieger|winner|verlierer|/|\bTBA\b|\bN\.?N\.?\b|offen", re.I)


def clean_name(s):
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    s = TIME_RE.sub(" ", s)
    s = re.sub(r"\b\d+\s*:\s*\d+\b|\d+|\bUhr\b", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -–—|:")


def source_darts1(html, debug=False):
    tp = TextLines()
    tp.feed(html)
    tp.flush()
    if debug:  # Diagnose: Aufbau der Seite im Log zeigen
        print(f"--- darts1.de: {len(html)} Zeichen, {len(tp.lines)} Textzeilen ---")
        shown = [l for l in tp.lines if TIME_RE.search(l) or DATE_RE.search(l) or "Hopp" in l]
        for l in shown[:120]:
            print("   |", l[:200])
        for word in ("Pruim", "Nijman", "27. Dezember"):
            i = html.find(word)
            print(f"--- HTML um '{word}' ---\n", html[max(0, i - 700):i + 900] if i >= 0 else "(nicht gefunden)")
    out, cur_date, cur_round = [], None, None
    for line in tp.lines:
        dm = DATE_RE.search(line)
        if dm:
            cur_date = date(int(dm.group(3)), 12 if dm.group(2).lower() == "dezember" else 1, int(dm.group(1)))
            cur_round = None
        rm = ROUND_RE.search(line)
        if rm:
            cur_round = round_from_label(rm.group(0))
        tm = TIME_RE.search(line)
        if not (cur_date and tm and FIRST_DAY <= cur_date <= LAST_DAY):
            continue
        parts = [clean_name(x) for x in SPLIT_RE.split(line[tm.end():])]
        parts = [x for x in parts if x]
        if len(parts) != 2 or any(PLACEHOLDER_RE.search(p) or len(p.split()) < 2 for p in parts):
            continue
        rnd = cur_round or round_from_date(cur_date)
        if rnd:
            out.append({"a": parts[0], "b": parts[1], "round": rnd, "date": cur_date.isoformat(),
                        "time": f"{int(tm.group(1)):02d}:{tm.group(2)}", "src": "darts1.de"})
    return out


# ------------------------------------------------------- Quelle: Sofascore
def source_sofascore(day_json):
    out = []
    for ev in day_json.get("events", []):
        t = ev.get("tournament", {})
        tname = (t.get("uniqueTournament", {}) or {}).get("name", "") + " " + t.get("name", "")
        tl = tname.lower()
        if "world championship" not in tl or "wdf" in tl or "women" in tl or "youth" in tl:
            continue
        a, b = ev.get("homeTeam", {}).get("name", ""), ev.get("awayTeam", {}).get("name", "")
        ts = ev.get("startTimestamp")
        if not (a and b and ts) or PLACEHOLDER_RE.search(a + b):
            continue
        start = datetime.fromtimestamp(ts, timezone.utc).astimezone(ZURICH)
        if not FIRST_DAY <= start.date() <= LAST_DAY:
            continue
        rnd = round_from_label((ev.get("roundInfo") or {}).get("name", "")) or round_from_date(start.date())
        if rnd:
            out.append({"a": a, "b": b, "round": rnd, "date": start.date().isoformat(),
                        "time": start.strftime("%H:%M"), "src": "Sofascore"})
    return out


# ------------------------------------------------------------ Zusammenführen
def assign(raw, players):
    """Rohe Paarungen -> unsere Matches (Spieler mit höchster Priorität vorne)."""
    rank = {name_key(p): i for i, p in enumerate(players)}
    pretty = {name_key(p): p for p in players}
    out = []
    for r in raw:
        ka, kb = name_key(r["a"]), name_key(r["b"])
        tracked = [k for k in (ka, kb) if k in rank]
        if not tracked:
            continue
        me = min(tracked, key=rank.get)
        opp_raw = r["b"] if me == ka else r["a"]
        opp = pretty.get(name_key(opp_raw), opp_raw if "," not in opp_raw
                         else " ".join(reversed([x.strip() for x in opp_raw.split(",", 1)])))
        out.append({"player": pretty[me], "opponent": opp, "round": r["round"],
                    "date": r["date"], "time": r["time"], "src": r["src"]})
    return out


def merge(store, found, now):
    changed = False
    seen = set()
    for f in found:  # darts1.de kommt zuerst und hat Vorrang
        key = f"{f['player']}|{f['round']}"
        if key in seen:
            continue
        seen.add(key)
        # dasselbe Match unter anderer Runde/Spieler entfernen (keine Doppelten)
        for k in [k for k, m in store.items() if k != key and m["date"] == f["date"]
                  and {m["player"], m["opponent"]} == {f["player"], f["opponent"]}]:
            del store[k]
            changed = True
        old = store.get(key)
        if old and all(old.get(x) == f[x] for x in ("player", "opponent", "round", "date", "time")):
            continue
        print("NEU:" if not old else "GEÄNDERT:", key, f)
        store[key] = {**f, "updated": now}
        changed = True
    return changed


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


def surname(full):
    return full.split(" ", 1)[-1]


def build_ics(store):
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//darts-wm-kalender//DE",
           "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
           "X-WR-CALNAME:Darts-WM 2026/27", "X-WR-TIMEZONE:Europe/Zurich",
           "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"] + VTIMEZONE
    for key, m in sorted(store.items(), key=lambda kv: (kv[1]["date"], kv[1]["time"], kv[0])):
        start = datetime.strptime(f"{m['date']} {m['time']}", "%Y-%m-%d %H:%M")
        long_match = ROUND_ORDER.index(m["round"]) >= 2
        end = start + timedelta(hours=1, minutes=30 if long_match else 0)
        title = f"{m['player']} - {surname(m['opponent'])} ({m['round']})"
        tentative = m["round"] != "1. Runde"
        note = "VORLÄUFIG: Die Reihenfolge ab der 2. Runde kann sich noch ändern.\n" if tentative else ""
        desc = (f"PDC World Darts Championship 2026/27, Alexandra Palace London.\n"
                f"{m['player']} vs. {m['opponent']}\n{note}"
                f"Zeit in Schweizer Lokalzeit. Quelle: {m.get('src', 'darts1.de')}")
        uid = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-") + "@darts-wm-2027"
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
    players = json.loads(PLAYERS.read_text(encoding="utf-8"))["players"]
    store = json.loads(MATCHES.read_text(encoding="utf-8"))["matches"]
    raw = []

    # Testmodus: python scripts/update.py seite.html  (nur darts1-Parser, offline)
    if len(sys.argv) > 1:
        raw += source_darts1(Path(sys.argv[1]).read_text(encoding="utf-8"))
    else:
        try:
            page = fetch(DARTS1)
            r = source_darts1(page)
            print(f"darts1.de: {len(r)} Paarungen erkannt")
            if not r:
                source_darts1(page, debug=True)
            raw += r
        except Exception as e:
            print(f"darts1.de nicht abrufbar: {e}")
        today = datetime.now(ZURICH).date()
        d, n, errors = max(today - timedelta(days=1), FIRST_DAY), 0, 0
        while d <= LAST_DAY and errors < 3:
            try:
                r = source_sofascore(json.loads(fetch(SOFA.format(d.isoformat()))))
                n += len(r)
                raw += r
            except Exception as e:
                errors += 1
                print(f"Sofascore {d}: {e}")
            d += timedelta(days=1)
        print(f"Sofascore: {n} WM-Paarungen erkannt")

    found = assign(raw, players)
    print(f"{len(found)} Matches unserer Spieler gefunden:")
    for f in found:
        print(f"  {f['date']} {f['time']}  {f['player']} - {f['opponent']} ({f['round']}) [{f['src']}]")
    if not found:
        print("WARNUNG: Nichts erkannt – Kalender bleibt auf dem letzten Stand.")

    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if merge(store, found, now):
        MATCHES.write_text(json.dumps({"matches": store}, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    ICS.parent.mkdir(exist_ok=True)
    ICS.write_text(build_ics(store), encoding="utf-8", newline="")
    print(f"{len(store)} Termine in {ICS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
