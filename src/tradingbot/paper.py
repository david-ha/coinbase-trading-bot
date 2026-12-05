"""Paper Trading: die gewählte Regel täglich mit Live-Kursen simulieren.

Jeder Lauf
1. lädt die Tageskerzen der letzten ~320 Tage (genug für den 200-Tage-Filter;
   nach ausgefallenen Läufen entsprechend mehr),
2. verarbeitet alle seit dem letzten Lauf abgeschlossenen Kerzen mit genau
   derselben Logik wie der Backtest (`Account.on_bar`),
3. speichert Kontostand, Trades und einen Bericht im Ordner `paper/`.

Es wird kein echtes Geld bewegt und kein API-Key gebraucht.
Verpasste Tage (z. B. wenn ein Lauf ausfällt) werden beim nächsten Lauf
automatisch nachgeholt.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

from tradingbot.backtest import Account, Trade, account_for
from tradingbot.data import GRANULARITY_SECONDS, fetch_candles
from tradingbot.strategies import Strategy, breakout, with_trend_filter

GRANULARITY = "ONE_DAY"
HISTORY_DAYS = 320
WARMUP_DAYS = 260  # Vorlauf für 200-Tage-Durchschnitt und 48-Tage-Hoch
DEFAULT_PRODUCTS = ["ADA-EUR", "BTC-EUR", "ETH-EUR"]
TRADE_FIELDS = ["product", "entry_time", "entry_price", "exit_time", "exit_price", "reason", "pnl_pct"]


def chosen_strategy() -> Strategy:
    """Die in Schritt 2 gewählte Regel: Breakout 48 + 200-Tage-Trendfilter, Tageskerzen."""
    return with_trend_filter(breakout(48, 24), 200)


def closed_candles(df: pd.DataFrame, now: int) -> pd.DataFrame:
    """Nur abgeschlossene Kerzen behalten (die heutige läuft noch)."""
    step = pd.Timedelta(seconds=GRANULARITY_SECONDS[GRANULARITY])
    return df[df["time"] + step <= pd.Timestamp(now, unit="s", tz="UTC")].reset_index(drop=True)


def load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"started": None, "accounts": {}}


def process_product(
    product: str, df: pd.DataFrame, state: dict, strategy: Strategy, initial_cash: float, fee: float
) -> tuple[dict, list[Trade], dict]:
    """Verarbeitet neue Kerzen für einen Coin. Gibt (Konto-State, neue Trades, Status) zurück."""
    entry_sig, exit_sig = strategy.signals(df)
    entry_sig, exit_sig = entry_sig.fillna(False), exit_sig.fillna(False)
    last_time = df["time"].iloc[-1]

    saved = state["accounts"].get(product)
    new_trades: list[Trade] = []
    if saved is None:
        # Erster Lauf: frisch starten, gehandelt wird ab der nächsten Kerze
        acc = account_for(strategy, initial_cash, fee)
        meta = {"start_price": float(df["close"].iloc[-1]), "start_time": str(last_time)}
    else:
        meta = {k: saved[k] for k in ("start_price", "start_time")}
        acc = Account(**{k: v for k, v in saved.items() if k in Account.__dataclass_fields__})
        last_bar = pd.Timestamp(saved["last_bar"])
        for i in df.index[df["time"] > last_bar]:
            if i == 0:
                continue
            row = df.loc[i]
            new_trades += acc.on_bar(
                row["time"], row["open"], row["high"], row["low"], row["close"],
                bool(entry_sig.iloc[i - 1]), bool(exit_sig.iloc[i - 1]),
            )

    close = float(df["close"].iloc[-1])
    sma200 = df["close"].rolling(200).mean().iloc[-1]
    high48 = df["high"].rolling(48).max().iloc[-1]
    status = {
        "time": str(last_time),
        "close": close,
        "value": acc.value(close),
        "in_position": acc.units > 0,
        "entry_price": acc.entry_price,
        "stop": acc.stop,
        "uptrend": bool(close > sma200) if pd.notna(sma200) else None,
        "sma200": float(sma200) if pd.notna(sma200) else None,
        "high48": float(high48),
        "buy_signal": bool(entry_sig.iloc[-1]),
        "sell_signal": bool(exit_sig.iloc[-1]),
        "hold_value": initial_cash * close / meta["start_price"],
    }
    acc_state = {**asdict(acc), **meta, "last_bar": str(last_time)}
    return acc_state, new_trades, status


def run(
    state_dir: Path,
    products: list[str],
    now: int | None = None,
    fetch: Callable[[str, int, int], pd.DataFrame] | None = None,
    initial_cash: float = 100.0,
    fee: float = 0.005,
) -> tuple[dict, list[dict], dict]:
    now = now or int(datetime.now(timezone.utc).timestamp())
    fetch = fetch or (lambda p, s, e: fetch_candles(p, GRANULARITY, s, e))
    strategy = chosen_strategy()
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / "state.json"
    state = load_state(state_path)
    state["started"] = state["started"] or datetime.fromtimestamp(now, timezone.utc).isoformat()
    state["strategy"] = {"name": strategy.name, "params": strategy.params, "granularity": GRANULARITY}

    new_rows, statuses = [], {}
    for product in products:
        start = now - HISTORY_DAYS * 86400
        if saved := state["accounts"].get(product):
            # Nach ausgefallenen Läufen weiter zurück laden, damit auch die
            # nachgeholten Kerzen genug Vorlauf für den 200-Tage-Filter haben
            last_bar = int(pd.Timestamp(saved["last_bar"]).timestamp())
            start = min(start, last_bar - WARMUP_DAYS * 86400)
        df = closed_candles(fetch(product, start, now), now)
        if df.empty:
            continue
        acc_state, trades, status = process_product(product, df, state, strategy, initial_cash, fee)
        state["accounts"][product] = acc_state
        statuses[product] = status
        new_rows += [
            {"product": product, "entry_time": str(t.entry_time), "entry_price": t.entry_price,
             "exit_time": str(t.exit_time), "exit_price": t.exit_price, "reason": t.reason,
             "pnl_pct": round(t.pnl_pct, 6)}
            for t in trades
        ]

    state["last_run"] = datetime.fromtimestamp(now, timezone.utc).isoformat()
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    trades_path = state_dir / "trades.csv"
    write_header = not trades_path.exists()
    with trades_path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=TRADE_FIELDS)
        if write_header:
            w.writeheader()
        w.writerows(new_rows)
    return state, new_rows, statuses


def eur(x: float | None, digits: int = 2) -> str:
    return "-" if x is None else f"{x:,.{digits}f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def report(state: dict, statuses: dict, new_rows: list[dict], trades_path: Path) -> str:
    n_trades = max(sum(1 for _ in trades_path.open(encoding="utf-8")) - 1, 0) if trades_path.exists() else 0
    lines = [
        "# Paper Trading",
        f"Regel: **{state['strategy']['name']}** auf Tageskerzen, 100 € virtuelles Startkapital je Coin.",
        f"Gestartet: {state['started'][:10]} · Letzter Lauf: {state['last_run'][:16].replace('T', ' ')} UTC · "
        f"Abgeschlossene Trades insgesamt: {n_trades}",
        "",
        "| Coin | Kontostand | Nur halten | Position | Stop | Trend (200 Tage) | Signal für morgen |",
        "|---|---|---|---|---|---|---|",
    ]
    total = hold = 0.0
    for product, s in statuses.items():
        total += s["value"]
        hold += s["hold_value"]
        pos = f"gekauft zu {eur(s['entry_price'], 4)}" if s["in_position"] else "kein Coin"
        trend = "-" if s["uptrend"] is None else ("aufwärts" if s["uptrend"] else "abwärts, keine Käufe")
        signal = "Kaufen" if s["buy_signal"] and not s["in_position"] else (
            "Verkaufen" if s["sell_signal"] and s["in_position"] else "nichts tun")
        lines.append(
            f"| {product} | {eur(s['value'])} | {eur(s['hold_value'])} | {pos} | {eur(s['stop'], 4)} | {trend} | {signal} |"
        )
    lines.append(f"| **Gesamt** | **{eur(total)}** | **{eur(hold)}** | | | | |")
    if new_rows:
        lines += ["", "## Neue Trades in diesem Lauf", ""]
        lines += [f"- {r['product']}: {r['entry_time'][:10]} → {r['exit_time'][:10]}, "
                  f"{r['pnl_pct'] * 100:+.1f} % ({r['reason']})" for r in new_rows]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Paper Trading: ein täglicher Lauf")
    p.add_argument("--state-dir", type=Path, default=Path("paper"))
    p.add_argument("--products", nargs="+", default=DEFAULT_PRODUCTS)
    p.add_argument("--fee", type=float, default=0.005)
    args = p.parse_args(argv)

    state, new_rows, statuses = run(args.state_dir, args.products, fee=args.fee)
    text = report(state, statuses, new_rows, args.state_dir / "trades.csv")
    (args.state_dir / "REPORT.md").write_text(text, encoding="utf-8")
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)


if __name__ == "__main__":
    main()
