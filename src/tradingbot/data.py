"""Historische Kursdaten (Candles) von der öffentlichen Coinbase-API laden.

Nutzt den öffentlichen Advanced-Trade-Endpunkt, der keinen API-Key braucht:
GET https://api.coinbase.com/api/v3/brokerage/market/products/{product_id}/candles
Pro Anfrage liefert er höchstens 350 Candles, deshalb wird der Zeitraum in
Blöcke zerlegt.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://api.coinbase.com/api/v3/brokerage/market/products/{product_id}/candles"

# Kerzenlänge in Sekunden je Granularität der API
GRANULARITY_SECONDS = {
    "ONE_MINUTE": 60,
    "FIVE_MINUTE": 300,
    "FIFTEEN_MINUTE": 900,
    "THIRTY_MINUTE": 1800,
    "ONE_HOUR": 3600,
    "TWO_HOUR": 7200,
    "FOUR_HOUR": 14400,
    "SIX_HOUR": 21600,
    "ONE_DAY": 86400,
}

MAX_CANDLES_PER_REQUEST = 300  # API-Limit ist 350, wir bleiben darunter
COLUMNS = ["time", "open", "high", "low", "close", "volume"]


def fetch_candles(
    product_id: str,
    granularity: str,
    start: int,
    end: int,
    session: requests.Session | None = None,
    pause: float = 0.15,
) -> pd.DataFrame:
    """Lädt alle Candles zwischen `start` und `end` (Unix-Sekunden, UTC).

    Gibt einen DataFrame mit den Spalten time (UTC), open, high, low, close,
    volume zurück, aufsteigend nach Zeit sortiert und ohne Duplikate.
    """
    if granularity not in GRANULARITY_SECONDS:
        raise ValueError(f"Unbekannte Granularität: {granularity}")
    if start >= end:
        raise ValueError("start muss vor end liegen")

    step = GRANULARITY_SECONDS[granularity] * MAX_CANDLES_PER_REQUEST
    session = session or requests.Session()
    url = BASE_URL.format(product_id=product_id)

    rows: list[dict] = []
    chunk_start = start
    while chunk_start < end:
        chunk_end = min(chunk_start + step, end)
        rows.extend(_get_chunk(session, url, granularity, chunk_start, chunk_end))
        chunk_start = chunk_end
        if chunk_start < end and pause:
            time.sleep(pause)

    return _to_frame(rows)


def _get_chunk(session, url, granularity, start, end, retries: int = 3) -> list[dict]:
    params = {"start": str(start), "end": str(end), "granularity": granularity}
    for attempt in range(retries):
        resp = session.get(url, params=params, timeout=30)
        if resp.status_code == 429 and attempt < retries - 1:  # Rate-Limit
            time.sleep(2 ** attempt)
            continue
        resp.raise_for_status()
        return resp.json().get("candles", [])
    return []


def _to_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=COLUMNS)
    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df["start"].astype("int64"), unit="s", utc=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df = df[COLUMNS].drop_duplicates("time").sort_values("time")
    return df.reset_index(drop=True)


def csv_path(data_dir: Path, product_id: str, granularity: str) -> Path:
    return Path(data_dir) / f"{product_id}_{granularity}.csv"


def load_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    return df


def update_csv(
    product_id: str,
    granularity: str,
    days: int,
    data_dir: Path = Path("data"),
    session: requests.Session | None = None,
    now: int | None = None,
) -> tuple[Path, pd.DataFrame]:
    """Lädt fehlende Candles nach und speichert alles als CSV.

    Gibt es die Datei schon, wird nur ab der letzten gespeicherten Kerze
    nachgeladen. Sonst werden die letzten `days` Tage geladen.
    """
    now = now or int(datetime.now(timezone.utc).timestamp())
    path = csv_path(data_dir, product_id, granularity)
    existing = load_csv(path) if path.exists() else None

    if existing is not None and not existing.empty:
        start = int(existing["time"].max().timestamp()) + GRANULARITY_SECONDS[granularity]
    else:
        start = now - days * 86400

    new = fetch_candles(product_id, granularity, start, now, session=session) if start < now else None
    frames = [f for f in (existing, new) if f is not None and not f.empty]
    df = (
        pd.concat(frames).drop_duplicates("time").sort_values("time").reset_index(drop=True)
        if frames
        else pd.DataFrame(columns=COLUMNS)
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return path, df
