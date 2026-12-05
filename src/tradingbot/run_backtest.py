"""Kommandozeile: alle Strategien auf gespeicherte Kursdaten anwenden.

Beispiel:
    python -m tradingbot.run_backtest --products ADA-EUR BTC-EUR --fee 0.005
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import pandas as pd

from tradingbot.backtest import buy_and_hold_return, run_backtest
from tradingbot.data import csv_path, load_csv
from tradingbot.strategies import default_strategies


def pct(x: float) -> str:
    return f"{x * 100:+.1f} %"


def evaluate(df: pd.DataFrame, fee: float, slippage: float, granularity: str = "ONE_HOUR") -> list[dict]:
    """Testet jede Strategie auf dem ganzen Zeitraum und zeigt beide Hälften getrennt."""
    mid = len(df) // 2
    halves = (df.iloc[:mid], df.iloc[mid:])
    rows = []
    for strat in default_strategies(granularity):
        res = run_backtest(df, strat, fee=fee, slippage=slippage)
        # Hälften aus dem Kontoverlauf des ganzen Laufs, damit Indikatoren
        # (z. B. der 200-Tage-Filter) in der 2. Hälfte nicht neu anlaufen müssen
        eq = res.equity
        h1 = eq.iloc[mid - 1] / res.initial_cash - 1
        h2 = eq.iloc[-1] / eq.iloc[mid - 1] - 1
        rows.append({
            "Strategie": strat.name,
            "Rendite": pct(res.total_return),
            "1. Hälfte": pct(h1),
            "2. Hälfte": pct(h2),
            "Max. Verlust": pct(res.max_drawdown),
            "Trades": len(res.trades),
            "Trefferquote": f"{res.win_rate * 100:.0f} %",
            "Gebühren (von 100 €)": f"{res.fees_paid:.2f} €",
        })
    bh = buy_and_hold_return(df, fee)
    bh1, bh2 = (buy_and_hold_return(h, fee) for h in halves)
    rows.append({
        "Strategie": "Kaufen und halten (Vergleich)", "Rendite": pct(bh), "1. Hälfte": pct(bh1),
        "2. Hälfte": pct(bh2), "Max. Verlust": pct(float((df["close"] / df["close"].cummax() - 1).min())),
        "Trades": 1, "Trefferquote": "-", "Gebühren (von 100 €)": f"{100 * fee * 2:.2f} €",
    })
    return rows


def to_markdown(rows: list[dict]) -> str:
    cols = list(rows[0])
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(r[c]) for c in cols) + " |" for r in rows]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Backtest aller Kandidaten-Strategien")
    p.add_argument("--products", nargs="+", default=["ADA-EUR", "BTC-EUR"])
    p.add_argument("--granularity", default="ONE_HOUR")
    p.add_argument("--data-dir", type=Path, default=Path("data"))
    p.add_argument("--fee", type=float, default=0.005, help="Gebühr pro Kauf/Verkauf, 0.005 = 0,5 %%")
    p.add_argument("--slippage", type=float, default=0.0005)
    p.add_argument("--out", type=Path, default=Path("results/backtest.md"))
    args = p.parse_args(argv)

    parts = [
        "# Backtest-Ergebnisse",
        f"Startkapital 100 €, Gebühr {args.fee * 100:.2f} % pro Kauf und Verkauf, "
        f"Slippage {args.slippage * 100:.2f} %, Kerzen: {args.granularity}.",
    ]
    for product in args.products:
        df = load_csv(csv_path(args.data_dir, product, args.granularity))
        parts.append(f"\n## {product}\n{df['time'].min():%d.%m.%Y} bis {df['time'].max():%d.%m.%Y}, {len(df)} Kerzen\n")
        parts.append(to_markdown(evaluate(df, args.fee, args.slippage, args.granularity)))

    report = "\n".join(parts) + "\n"
    print(report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(report)


if __name__ == "__main__":
    main()
