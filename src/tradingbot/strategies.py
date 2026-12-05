"""Kandidaten-Strategien.

Jede Strategie bekommt einen DataFrame mit Candles (time, open, high, low,
close, volume) und gibt zwei boolesche Serien zurück:
- entry: am Schluss dieser Kerze ist ein Kaufsignal entstanden
- exit:  am Schluss dieser Kerze ist ein Verkaufssignal entstanden

Gehandelt wird erst zum Eröffnungskurs der nächsten Kerze, damit der
Backtest nicht in die Zukunft schaut. Stop-Loss regelt die Backtest-Engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import pandas as pd


@dataclass
class Strategy:
    name: str
    description: str
    signals: Callable[[pd.DataFrame], tuple[pd.Series, pd.Series]]
    stop_loss: float | None = 0.05  # 5 % unter Einstiegskurs
    trailing_stop: bool = False  # Stop zieht mit dem Höchstkurs nach
    params: dict = field(default_factory=dict)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index nach Wilder (0 bis 100)."""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss
    return 100 - 100 / (1 + rs)


def sma_cross(fast: int = 20, slow: int = 50) -> Strategy:
    def signals(df: pd.DataFrame):
        f = df["close"].rolling(fast).mean()
        s = df["close"].rolling(slow).mean()
        above = f > s
        prev = above.shift(1, fill_value=False)
        return above & ~prev, ~above & prev

    return Strategy(
        name=f"Trendfolge SMA {fast}/{slow}",
        description=f"Kauf, wenn der {fast}er-Durchschnitt den {slow}er nach oben kreuzt; Verkauf beim Kreuzen nach unten.",
        signals=signals,
        params={"fast": fast, "slow": slow},
    )


def rsi_dip(period: int = 14, buy_below: float = 30, sell_above: float = 55) -> Strategy:
    def signals(df: pd.DataFrame):
        r = rsi(df["close"], period)
        return r < buy_below, r > sell_above

    return Strategy(
        name=f"Dip-Kauf RSI<{buy_below:g}",
        description=f"Kauf, wenn RSI({period}) unter {buy_below:g} fällt; Verkauf, wenn er über {sell_above:g} steigt.",
        signals=signals,
        params={"period": period, "buy_below": buy_below, "sell_above": sell_above},
    )


def breakout(lookback: int = 48, exit_lookback: int = 24) -> Strategy:
    def signals(df: pd.DataFrame):
        upper = df["high"].rolling(lookback).max().shift(1)
        lower = df["low"].rolling(exit_lookback).min().shift(1)
        return df["close"] > upper, df["close"] < lower

    return Strategy(
        name=f"Breakout {lookback}",
        description=f"Kauf über dem Hoch der letzten {lookback} Kerzen; Verkauf unter dem Tief der letzten {exit_lookback} Kerzen, mit nachziehendem Stop.",
        signals=signals,
        trailing_stop=True,
        params={"lookback": lookback, "exit_lookback": exit_lookback},
    )


def default_strategies() -> list[Strategy]:
    return [sma_cross(), rsi_dip(), breakout()]
