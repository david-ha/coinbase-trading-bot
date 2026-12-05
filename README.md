# Coinbase Trading Bot

Regelbasierter Krypto-Trading-Bot für Coinbase, in Python.

## Fahrplan

1. **Grundgerüst und Kursdaten** (fertig): historische Kurse über die öffentliche Coinbase-API laden, ohne API-Key.
2. **Regeln festlegen und Backtest** (fertig): Strategien an alten Kursen testen, inklusive Gebühren.
3. **Paper Trading in der Cloud** (in Arbeit): automatisch nach Zeitplan, mit Live-Kursen, aber nur simulierte Trades.
4. **Live mit kleinem Betrag**: API-Key nur mit Handelsrechten (keine Auszahlung), feste Limits.

## Kursdaten laden

Lokal:

```bash
pip install -r requirements.txt
PYTHONPATH=src python -m tradingbot.fetch_data --products ADA-EUR BTC-EUR --granularity ONE_HOUR --days 365
```

Die Daten landen als CSV in `data/` (z. B. `data/ADA-EUR_ONE_HOUR.csv`) mit den Spalten
`time, open, high, low, close, volume`. Ein erneuter Aufruf lädt nur die fehlenden Kerzen nach.

In der Cloud: auf GitHub unter **Actions → „Kursdaten laden“ → Run workflow** starten.
Die CSV-Dateien gibt es danach als Download beim Workflow-Lauf.

## Backtest

```bash
PYTHONPATH=src python -m tradingbot.run_backtest --products ADA-EUR BTC-EUR --granularity ONE_HOUR --fee 0.005
```

Testet die Kandidaten-Strategien aus `src/tradingbot/strategies.py` mit 100 € Startkapital:

- **Trendfolge SMA 20/50**: Kauf, wenn der kurze Durchschnitt den langen nach oben kreuzt.
- **Dip-Kauf RSI<30**: Kauf nach starkem Rückgang, Verkauf bei Erholung.
- **Breakout 48**: Kauf über dem Hoch der letzten 48 Kerzen, nachziehender Stop.

Alle mit 5 % Stop-Loss. Gehandelt wird zum Eröffnungskurs der Kerze nach dem Signal,
mit Gebühr (Standard 0,5 % pro Kauf und Verkauf) und etwas Slippage. Verglichen wird mit
„Kaufen und halten“. Die Ergebnisse werden zusätzlich für beide Hälften des Zeitraums
gezeigt: Eine Strategie, die nur in einer Hälfte funktioniert, ist wahrscheinlich Zufall.

In der Cloud: **Actions → „Backtest“ → Run workflow**. Der Lauf testet Stunden-, 4-Stunden-
und Tageskerzen und zeigt die Tabellen in der Zusammenfassung.

## Paper Trading

Gewählte Regel aus dem Backtest: **Breakout 48 + 200-Tage-Trendfilter auf Tageskerzen**
für ADA-EUR, BTC-EUR und ETH-EUR, mit je 100 € virtuellem Startkapital.

- Kauf zum Tagesbeginn, wenn der Vortag über dem Hoch der letzten 48 Tage geschlossen hat
  und der Kurs über seinem 200-Tage-Durchschnitt liegt
- Verkauf, wenn der Kurs unter das Tief der letzten 24 Tage fällt, oder per Stop-Loss
  (5 % unter dem höchsten Kurs seit dem Kauf)

Der Workflow **Paper Trading** läuft täglich um 00:17 UTC (01:17 Uhr deutscher Winterzeit), verarbeitet die
abgeschlossene Tageskerze mit genau derselben Logik wie der Backtest und schreibt das Ergebnis
nach `paper/`:

- `paper/REPORT.md`: Kontostand je Coin, Vergleich mit „Nur halten“, offene Positionen, Signale
- `paper/trades.csv`: alle abgeschlossenen Trades
- `paper/state.json`: gespeicherter Kontostand für den nächsten Lauf

Ausgefallene Läufe werden beim nächsten Lauf nachgeholt. Manuell starten:
**Actions → „Paper Trading“ → Run workflow**. Lokal:

```bash
PYTHONPATH=src python -m tradingbot.paper --state-dir paper
```

## GitHub-Actions-Minuten

Automatisch läuft nur der nächtliche Paper-Trading-Lauf (ca. 1 Minute pro Tag) und die Tests
bei PRs, die Code ändern. Backtest und Kursdaten-Download laufen nur, wenn man sie unter
**Actions** manuell startet.

## Tests

```bash
pytest -q
```
