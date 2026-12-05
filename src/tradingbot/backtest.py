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


@dataclass
class Account:
    """Ein Konto für einen Coin, das Kerze für Kerze nach den Regeln handelt.

    Wird vom Backtest und vom Paper Trading gleich benutzt, damit beide
    exakt dieselben Regeln anwenden. Lässt sich als dict speichern.
    """

    cash: float = 100.0
    units: float = 0.0
    fee: float = 0.005
    slippage: float = 0.0005
    stop_loss: float | None = 0.05
    trailing_stop: bool = False
    fees_paid: float = 0.0
    entry_price: float | None = None
    entry_time: str | None = None
    stop: float | None = None
    cost_basis: float = 0.0

    def on_bar(self, time, o, h, l, c, entry_signal_prev: bool, exit_signal_prev: bool) -> list[Trade]:
        """Verarbeitet eine abgeschlossene Kerze.

        `entry_signal_prev`/`exit_signal_prev` sind die Signale vom Schluss der
        Vorkerze; sie werden zum Eröffnungskurs dieser Kerze ausgeführt.
        Gibt die in dieser Kerze abgeschlossenen Trades zurück.
        """
        closed: list[Trade] = []

        # 1) Signale der Vorkerze zum Eröffnungskurs ausführen
        if self.units == 0 and entry_signal_prev:
            self.buy(time, o)
        elif self.units > 0 and exit_signal_prev:
            closed.append(self.sell(time, o, "signal"))

        # 2) Stop-Loss innerhalb der Kerze
        if self.units > 0 and self.stop is not None:
            if o <= self.stop:
                closed.append(self.sell(time, o, "stop"))
            elif l <= self.stop:
                closed.append(self.sell(time, self.stop, "stop"))
            elif self.trailing_stop:
                self.stop = max(self.stop, h * (1 - self.stop_loss))
        return closed

    def buy(self, time, price: float) -> None:
        price *= 1 + self.slippage
        f = self.cash * self.fee
        self.fees_paid += f
        self.cost_basis = self.cash
        self.units = (self.cash - f) / price
        self.cash = 0.0
        self.entry_price, self.entry_time = price, str(time)
        self.stop = price * (1 - self.stop_loss) if self.stop_loss else None

    def sell(self, time, price: float, reason: str) -> Trade:
        price *= 1 - self.slippage
        gross = self.units * price
        f = gross * self.fee
        self.fees_paid += f
        self.cash = gross - f
        trade = Trade(
            pd.Timestamp(self.entry_time), self.entry_price, pd.Timestamp(time), price, reason,
            self.cash / self.cost_basis - 1,
        )
        self.units, self.entry_price, self.entry_time, self.stop = 0.0, None, None, None
        return trade

    def value(self, price: float) -> float:
        return self.cash + self.units * price


def account_for(strategy: Strategy, initial_cash: float = 100.0, fee: float = 0.005, slippage: float = 0.0005) -> Account:
    return Account(
        cash=initial_cash, fee=fee, slippage=slippage,
        stop_loss=strategy.stop_loss, trailing_stop=strategy.trailing_stop,
    )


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

    acc = account_for(strategy, initial_cash, fee, slippage)
    trades: list[Trade] = []
    equity = []
    for i, row in enumerate(df.itertuples(index=False)):
        prev_entry = bool(entry_sig[i - 1]) if i > 0 else False
        prev_exit = bool(exit_sig[i - 1]) if i > 0 else False
        trades += acc.on_bar(row.time, row.open, row.high, row.low, row.close, prev_entry, prev_exit)
        equity.append(acc.value(row.close))

    if acc.units > 0:  # offene Position am Ende zum Schlusskurs bewerten
        trades.append(acc.sell(df["time"].iloc[-1], df["close"].iloc[-1], "end"))
        equity[-1] = acc.cash

    return Result(strategy.name, trades, pd.Series(equity, index=df["time"]), acc.fees_paid, initial_cash)


def buy_and_hold_return(df: pd.DataFrame, fee: float = 0.005) -> float:
    """Vergleichswert: am Anfang kaufen, am Ende verkaufen."""
    return df["close"].iloc[-1] / df["open"].iloc[0] * (1 - fee) ** 2 - 1
