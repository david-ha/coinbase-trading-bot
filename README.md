# Coinbase Trading Bot

Regelbasierter Krypto-Trading-Bot für Coinbase, in Python.

## Fahrplan

1. **Grundgerüst und Kursdaten** (dieser Stand): historische Kurse über die öffentliche Coinbase-API laden, ohne API-Key.
2. **Regeln festlegen und Backtest**: Strategien an alten Kursen testen, inklusive Gebühren.
3. **Paper Trading in der Cloud**: automatisch nach Zeitplan, mit Live-Kursen, aber nur simulierte Trades.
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

## Tests

```bash
pytest -q
```
