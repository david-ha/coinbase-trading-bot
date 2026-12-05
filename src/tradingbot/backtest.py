"""Einfache Backtest-Engine: nur Kauf (long), immer ganz rein oder ganz raus.

Regeln der Simulation:
- Signale entstehen am Schluss einer Kerze, gehandelt wird zum Eröffnungskurs
  der nächsten Kerze (kein Blick in die Zukunft).
- Jeder Kauf und Verkauf kostet `fee` (Anteil vom Handelsvolumen) plus
  `slippage` (schlechterer Kurs als erwartet).
- Stop-Loss wird innerhalb der Kerze über das Tief geprüft. Öffnet die Kerze
  schon unter dem Stop, wird zum Eröffnungskurs verkauft.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from tradingbot.strategies import Strategy


@dataclass
class Trade:
    entry_time: pd.Timestamp
    entry_price: float
    exit_time: pd.Timestamp
    exit_price: float
    reason: str  # "signal", "stop" oder "end"
    pnl_pct: float  # Ergebnis nach Gebühren


@dataclass
class Result:
    strategy: str
    trades: list[Trade]
    equity: pd.Series  # Kontostand nach jeder Kerze
    fees_paid: float
    initial_cash: float

    @property
    def total_return(self) -> float:
        return self.equity.iloc[-1] / self.initial_cash - 1

    @property
    def max_drawdown(self) -> float:
        peak = self.equity.cummax()
        return float((self.equity / peak - 1).min())

    @property
    def win_rate(self) -> float:
        if not self.trades:
            return 0.0
        return sum(t.pnl_pct > 0 for t in self.trades) / len(self.trades)


def run_backtest(
    df: pd.DataFrame,
    strategy: Strategy,
    fee: float = 0.005,
    slippage: float = 0.0005,
    initial_cash: float = 100.0,
) -> Result:
    df = df.reset_index(drop=True)
    entry_sig, exit_sig = strategy.signals(df)
    entry_sig = entry_sig.fillna(False).to_numpy()
    exit_sig = exit_sig.fillna(False).to_numpy()

    cash, units = initial_cash, 0.0
    fees_paid = 0.0
    entry_price = entry_time = stop = None
    cost_basis = 0.0
    trades: list[Trade] = []
    equity = []

    def sell(i: int, price: float, reason: str):
        nonlocal cash, units, fees_paid, entry_price, stop
        price *= 1 - slippage
        gross = units * price
        f = gross * fee
        fees_paid += f
        cash = gross - f
        trades.append(Trade(entry_time, entry_price, df.at[i, "time"], price, reason, cash / cost_basis - 1))
        units, entry_price, stop = 0.0, None, None

    for i in range(len(df)):
        o, h, l, c = (df.at[i, k] for k in ("open", "high", "low", "close"))

        # 1) Ausführung der Signale aus der Vorkerze zum Eröffnungskurs
        if i > 0:
            if units == 0 and entry_sig[i - 1]:
                price = o * (1 + slippage)
                f = cash * fee
                fees_paid += f
                cost_basis = cash
                units = (cash - f) / price
                cash = 0.0
                entry_price, entry_time = price, df.at[i, "time"]
                stop = price * (1 - strategy.stop_loss) if strategy.stop_loss else None
            elif units > 0 and exit_sig[i - 1]:
                sell(i, o, "signal")

        # 2) Stop-Loss innerhalb der Kerze
        if units > 0 and stop is not None:
            if o <= stop:
                sell(i, o, "stop")
            elif l <= stop:
                sell(i, stop, "stop")
            elif strategy.trailing_stop:
                stop = max(stop, h * (1 - strategy.stop_loss))

        equity.append(cash + units * c)

    if units > 0:  # offene Position am Ende zum Schlusskurs bewerten
        sell(len(df) - 1, df["close"].iloc[-1], "end")
        equity[-1] = cash

    return Result(strategy.name, trades, pd.Series(equity, index=df["time"]), fees_paid, initial_cash)


def buy_and_hold_return(df: pd.DataFrame, fee: float = 0.005) -> float:
    """Vergleichswert: am Anfang kaufen, am Ende verkaufen."""
    return df["close"].iloc[-1] / df["open"].iloc[0] * (1 - fee) ** 2 - 1
