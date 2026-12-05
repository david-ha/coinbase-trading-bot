import numpy as np
import pandas as pd
import pytest

from tradingbot.backtest import buy_and_hold_return, run_backtest
from tradingbot.strategies import Strategy, breakout, default_strategies, rsi, rsi_dip, sma_cross, with_trend_filter


def make_df(closes, spread=0.0):
    closes = np.asarray(closes, dtype=float)
    opens = np.r_[closes[0], closes[:-1]]
    return pd.DataFrame({
        "time": pd.date_range("2026-01-01", periods=len(closes), freq="h", tz="UTC"),
        "open": opens,
        "high": np.maximum(opens, closes) * (1 + spread),
        "low": np.minimum(opens, closes) * (1 - spread),
        "close": closes,
        "volume": 1.0,
    })


def scripted(entries, exits, stop_loss=None, trailing=False):
    """Strategie mit fest vorgegebenen Signal-Indizes."""
    def signals(df):
        e = pd.Series(False, index=df.index)
        x = pd.Series(False, index=df.index)
        e.iloc[list(entries)] = True
        x.iloc[list(exits)] = True
        return e, x
    return Strategy("test", "", signals, stop_loss=stop_loss, trailing_stop=trailing)


def test_trades_at_next_open_without_fees():
    df = make_df([10, 10, 12, 15, 15])
    # Signal am Schluss von Kerze 0 -> Kauf zum Open von Kerze 1 (=10)
    # Verkaufssignal am Schluss von Kerze 2 -> Verkauf zum Open von Kerze 3 (=12)
    res = run_backtest(df, scripted([0], [2]), fee=0, slippage=0)
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t.entry_price == 10 and t.exit_price == 12
    assert res.total_return == pytest.approx(0.2)
    assert t.reason == "signal"


def test_fees_reduce_return():
    df = make_df([10, 10, 12, 15, 15])
    res = run_backtest(df, scripted([0], [2]), fee=0.01, slippage=0)
    assert res.total_return == pytest.approx(1.2 * 0.99 * 0.99 - 1)
    assert res.fees_paid == pytest.approx(1.0 + 120 * 0.99 * 0.01)


def test_stop_loss_triggers_inside_candle():
    df = make_df([10, 10, 9.8, 9.0, 9.0])  # Kerze 3 fällt von 9.8 auf 9.0
    res = run_backtest(df, scripted([0], [], stop_loss=0.05), fee=0, slippage=0)
    t = res.trades[0]
    assert t.reason == "stop"
    assert t.exit_price == pytest.approx(9.5)
    assert res.total_return == pytest.approx(-0.05)


def test_gap_below_stop_sells_at_open():
    df = make_df([10, 10, 10, 8, 8])
    df.loc[3, "open"] = 8.5  # Eröffnung schon unter dem Stop von 9.5
    res = run_backtest(df, scripted([0], [], stop_loss=0.05), fee=0, slippage=0)
    assert res.trades[0].exit_price == pytest.approx(8.5)


def test_trailing_stop_follows_high():
    df = make_df([10, 10, 20, 18, 18])  # Hoch 20 -> Stop 19, Kerze 3 fällt auf 18
    res = run_backtest(df, scripted([0], [], stop_loss=0.05, trailing=True), fee=0, slippage=0)
    t = res.trades[0]
    assert t.reason == "stop"
    assert t.exit_price == pytest.approx(19)


def test_open_position_closed_at_end():
    df = make_df([10, 10, 11, 12])
    res = run_backtest(df, scripted([0], []), fee=0, slippage=0)
    assert res.trades[0].reason == "end"
    assert res.equity.iloc[-1] == pytest.approx(120)


def test_max_drawdown():
    df = make_df([10, 10, 20, 10, 15])
    res = run_backtest(df, scripted([0], []), fee=0, slippage=0)
    assert res.max_drawdown == pytest.approx(-0.5)


def test_buy_and_hold():
    df = make_df([10, 10, 20])
    assert buy_and_hold_return(df, fee=0) == pytest.approx(1.0)


def test_rsi_extremes():
    up = pd.Series(np.arange(1, 50, dtype=float))
    assert rsi(up).iloc[-1] == pytest.approx(100)
    down = pd.Series(np.arange(50, 1, -1, dtype=float))
    assert rsi(down).iloc[-1] == pytest.approx(0)


def test_sma_cross_signals_once_per_cross():
    closes = [10] * 60 + [20] * 60 + [5] * 60
    entry, exit_ = sma_cross(5, 20).signals(make_df(closes))
    assert entry.sum() == 1 and exit_.sum() == 1
    assert entry.idxmax() < exit_.idxmax()


def test_breakout_uses_only_past_highs():
    closes = [10] * 60 + [11]
    entry, _ = breakout(48, 24).signals(make_df(closes))
    assert entry.iloc[-1] and entry.iloc[:-1].sum() == 0


def test_rsi_dip_buys_after_drop():
    closes = list(np.linspace(10, 12, 40)) + list(np.linspace(12, 8, 20))
    entry, _ = rsi_dip().signals(make_df(closes))
    assert entry.iloc[-1]


def test_all_strategies_run_on_random_walk():
    rng = np.random.default_rng(0)
    closes = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 2000)))
    df = make_df(closes, spread=0.003)
    for strat in default_strategies():
        res = run_backtest(df, strat)
        assert len(res.equity) == len(df)
        assert res.equity.min() > 0
        assert all(t.entry_time < t.exit_time or t.reason == "end" for t in res.trades)


def test_trend_filter_blocks_entries_in_downtrend():
    # langer Abwärtstrend, dann kurzer Ausbruch nach oben, der unter dem 100er-Schnitt bleibt
    closes = list(np.linspace(100, 50, 250)) + [50] * 48 + [51]
    df = make_df(closes)
    plain, _ = breakout(48, 24).signals(df)
    filtered, _ = with_trend_filter(breakout(48, 24), 100).signals(df)
    assert plain.iloc[-1]
    assert not filtered.iloc[-1]


def test_trend_filter_allows_entries_in_uptrend():
    closes = list(np.linspace(50, 100, 150)) + [100] * 60 + [105]
    filtered, _ = with_trend_filter(breakout(48, 24), 100).signals(make_df(closes))
    assert filtered.iloc[-1]


def test_default_strategies_scale_filter_with_granularity():
    names = {s.name: s for s in default_strategies("FOUR_HOUR")}
    assert names["Breakout 48 + Trendfilter"].params["trend_filter_bars"] == 1200
