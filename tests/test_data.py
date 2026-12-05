from pathlib import Path

import pytest

from tradingbot import data


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    """Simuliert die API: liefert stündliche Candles im angefragten Fenster, neueste zuerst."""

    def __init__(self, fail_first_with=None):
        self.calls = []
        self.fail_first_with = fail_first_with

    def get(self, url, params, timeout):
        self.calls.append(params)
        if self.fail_first_with and len(self.calls) == 1:
            return FakeResponse({}, status=self.fail_first_with)
        start, end = int(params["start"]), int(params["end"])
        candles = [
            {"start": str(t), "low": "0.9", "high": "1.1", "open": "1.0",
             "close": str(1 + t / 1e9), "volume": "10"}
            for t in range(start, end, 3600)
        ]
        return FakeResponse({"candles": list(reversed(candles))})


def test_fetch_splits_into_chunks_and_sorts():
    session = FakeSession()
    start, end = 0, 3600 * 700  # 700 Stunden -> 3 Anfragen à max. 300
    df = data.fetch_candles("ADA-EUR", "ONE_HOUR", start, end, session=session, pause=0)

    assert len(session.calls) == 3
    assert len(df) == 700
    assert df["time"].is_monotonic_increasing
    assert df["time"].is_unique
    assert list(df.columns) == data.COLUMNS
    assert df["close"].dtype == float


def test_fetch_retries_on_rate_limit(monkeypatch):
    monkeypatch.setattr(data.time, "sleep", lambda s: None)
    session = FakeSession(fail_first_with=429)
    df = data.fetch_candles("ADA-EUR", "ONE_HOUR", 0, 3600 * 10, session=session, pause=0)
    assert len(df) == 10


def test_fetch_rejects_bad_input():
    with pytest.raises(ValueError):
        data.fetch_candles("ADA-EUR", "TEN_HOURS", 0, 10)
    with pytest.raises(ValueError):
        data.fetch_candles("ADA-EUR", "ONE_HOUR", 10, 0)


def test_update_csv_is_incremental(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(data.time, "sleep", lambda s: None)
    now = 3600 * 24 * 10

    session = FakeSession()
    path, df = data.update_csv("ADA-EUR", "ONE_HOUR", days=2, data_dir=tmp_path, session=session, now=now)
    assert path.exists()
    assert len(df) == 48

    # Zwei Stunden später: nur die neuen Kerzen werden nachgeladen
    session2 = FakeSession()
    _, df2 = data.update_csv("ADA-EUR", "ONE_HOUR", days=2, data_dir=tmp_path, session=session2, now=now + 7200)
    assert len(session2.calls) == 1
    assert int(session2.calls[0]["start"]) == now
    assert len(df2) == 50
    assert df2["time"].is_unique
