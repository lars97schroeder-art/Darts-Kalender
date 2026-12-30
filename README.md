# Darts-WM – Kalender (jedes Jahr)

Automatisch aktualisierter Kalender (Zeitzone Europe/Zurich, Erinnerung 30 Min. vorher) mit allen kommenden Spielen

- der deutschen Spieler und von Ricky Evans,
- der 10 bestplatzierten Spieler der Weltrangliste, die noch im Turnier sind.

**Abonnieren auf dem iPhone:** in Safari öffnen und „Abonnieren“ tippen:

webcal://lars97schroeder-art.github.io/Darts-Kalender/darts.ics

Während der WM (1. Dezember bis 4. Januar) holt GitHub zwischen 14 und 18 Uhr sowie 21 und 2 Uhr alle 15 Minuten die aktuellen Startzeiten von darts1.de. Gespielte Matches verschwinden automatisch. Danach ist Winterpause; am 1. Dezember startet die Aktualisierung für die nächste WM von selbst.

**Vor jeder neuen WM:** In `data/players.json` unter `immer` die deutschen Teilnehmer (und Ricky Evans) prüfen. Das Skript meldet im Log, wer aus der Liste nicht im WM-Feld steht.
Spieler ändern: `data/players.json` bearbeiten.
