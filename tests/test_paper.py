import json

import numpy as np
import pandas as pd
import pytest

from tradingbot import paper

DAY = 86400
T0 = 1_700_006_400  # Mitternacht UTC


def make_market(n=600, seed=3):
    rng = np.random.default_rng(seed)
    closes = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.03, n)))
    opens = np.r_[closes[0], closes[:-1]]
    return pd.DataFrame({
        "time": pd.to_datetime(T0 + np.arange(n) * DAY, unit="s", utc=True),
        "open": opens,
        "high": np.maximum(opens, closes) * 1.02,
        "low": np.minimum(opens, closes) * 0.98,
        "close": closes,
        "volume": 1.0,
    })


def fake_fetch(market):
    def fetch(product, start, end):
        t = (market["time"] - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1)
        return market[(t >= start) & (t < end)].reset_index(drop=True)
    return fetch


def now_after(day_index):
    """Zeitpunkt kurz nach Abschluss der Kerze `day_index` (laufende Kerze day_index+1)."""
    return T0 + (day_index + 1) * DAY + 600


def test_ignores_unfinished_candle(tmp_path):
    market = make_market()
    _, _, statuses = paper.run(tmp_path, ["ADA-EUR"], now=now_after(400), fetch=fake_fetch(market))
    assert statuses["ADA-EUR"]["time"] == str(market["time"].iloc[400])


def test_first_run_starts_flat_and_saves_state(tmp_path):
    market = make_market()
    state, rows, statuses = paper.run(tmp_path, ["ADA-EUR"], now=now_after(400), fetch=fake_fetch(market))
    acc = state["accounts"]["ADA-EUR"]
    assert acc["cash"] == 100 and acc["units"] == 0
    assert rows == []
    saved = json.loads((tmp_path / "state.json").read_text())
    assert saved["accounts"]["ADA-EUR"]["last_bar"] == str(market["time"].iloc[400])


def test_daily_runs_match_backtest(tmp_path):
    """Täglich laufen lassen muss exakt dasselbe ergeben wie ein Backtest ab dem Starttag."""
    market = make_market()
    fetch = fake_fetch(market)
    start, end = 330, 599
    for day in range(start, end + 1):
        state, _, statuses = paper.run(tmp_path, ["ADA-EUR"], now=now_after(day), fetch=fetch)

    # Referenz: dieselbe Konto-Logik über die volle Historie, ab dem Starttag
    # gehandelt, ohne Zwangsverkauf am Ende -> Konto am letzten Tag vergleichen
    window = market.iloc[: end + 1].reset_index(drop=True)
    strat = paper.chosen_strategy()
    entry, exit_ = strat.signals(window)
    from tradingbot.backtest import account_for
    acc = account_for(strat)
    first = window.index[window["time"] == market["time"].iloc[start]][0]
    trades = []
    for i in range(first + 1, len(window)):
        r = window.loc[i]
        trades += acc.on_bar(r["time"], r["open"], r["high"], r["low"], r["close"],
                             bool(entry.iloc[i - 1]), bool(exit_.iloc[i - 1]))
    assert statuses["ADA-EUR"]["value"] == pytest.approx(acc.value(window["close"].iloc[-1]))

    logged = pd.read_csv(tmp_path / "trades.csv")
    assert len(logged) == len(trades)
    assert len(trades) > 0  # der Test soll auch wirklich Trades abdecken


def test_missed_days_are_caught_up(tmp_path):
    market = make_market()
    fetch = fake_fetch(market)
    daily, gaps = tmp_path / "daily", tmp_path / "gaps"
    for day in range(330, 600):
        paper.run(daily, ["BTC-EUR"], now=now_after(day), fetch=fetch)
    for day in [330, 400, 401, 450, 599]:  # viele Tage ausgefallen
        _, _, s_gaps = paper.run(gaps, ["BTC-EUR"], now=now_after(day), fetch=fetch)
    s_daily = json.loads((daily / "state.json").read_text())["accounts"]["BTC-EUR"]
    s_gap = json.loads((gaps / "state.json").read_text())["accounts"]["BTC-EUR"]
    assert s_gap["cash"] == pytest.approx(s_daily["cash"])
    assert s_gap["units"] == pytest.approx(s_daily["units"])


def test_rerun_same_day_changes_nothing(tmp_path):
    market = make_market()
    fetch = fake_fetch(market)
    for day in range(330, 500):
        paper.run(tmp_path, ["ETH-EUR"], now=now_after(day), fetch=fetch)
    before = (tmp_path / "state.json").read_text()
    trades_before = (tmp_path / "trades.csv").read_text()
    paper.run(tmp_path, ["ETH-EUR"], now=now_after(499) + 3600, fetch=fetch)
    after = json.loads((tmp_path / "state.json").read_text())
    assert after["accounts"] == json.loads(before)["accounts"]
    assert (tmp_path / "trades.csv").read_text() == trades_before


def test_report_renders(tmp_path):
    market = make_market()
    fetch = fake_fetch(market)
    for day in range(330, 420):
        state, rows, statuses = paper.run(tmp_path, ["ADA-EUR", "BTC-EUR"], now=now_after(day), fetch=fetch)
    text = paper.report(state, statuses, rows, tmp_path / "trades.csv")
    assert "| ADA-EUR |" in text and "**Gesamt**" in text
