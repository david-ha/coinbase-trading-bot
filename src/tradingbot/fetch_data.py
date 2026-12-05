"""Kommandozeile: Kursdaten laden.

Beispiel:
    python -m tradingbot.fetch_data --products ADA-EUR BTC-EUR --granularity ONE_HOUR --days 365
"""

from __future__ import annotations

import argparse
from pathlib import Path

from tradingbot.data import GRANULARITY_SECONDS, update_csv


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Coinbase-Kursdaten als CSV speichern")
    parser.add_argument("--products", nargs="+", default=["ADA-EUR", "BTC-EUR"])
    parser.add_argument("--granularity", default="ONE_HOUR", choices=list(GRANULARITY_SECONDS))
    parser.add_argument("--days", type=int, default=365, help="Zeitraum beim ersten Laden")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args(argv)

    for product in args.products:
        path, df = update_csv(product, args.granularity, args.days, args.data_dir)
        if df.empty:
            print(f"{product}: keine Daten")
            continue
        print(
            f"{product}: {len(df)} Candles von {df['time'].min()} bis {df['time'].max()}, "
            f"letzter Schlusskurs {df['close'].iloc[-1]} -> {path}"
        )


if __name__ == "__main__":
    main()
