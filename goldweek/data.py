"""Spot gold (XAU/USD) price history from Dukascopy's public data feed.

Provider and convention
-----------------------
Dukascopy Bank SA publishes its own XAU/USD quotes (USD per troy ounce) as
compressed files, free of charge. They are that bank's bid and ask quotes for
over-the-counter spot gold, not an exchange price and not COMEX futures.
There is no consolidated tape for spot gold, so another provider's quote at
the same second can differ by some cents.

Files used (all times UTC):
  <year>/<month-1>/<SIDE>_candles_hour_1.bi5         one month of hourly bars
  <year>/<month-1>/<day>/<SIDE>_candles_min_1.bi5    one day of 1-minute bars
  <year>/<month-1>/<day>/<hour>h_ticks.bi5           one hour of ticks

Hourly files exist from May 2003 and only for completed months. The month in
progress is built from the 1-minute files, and the day in progress from the
tick files. Hours with no quotes (weekend, daily break, holidays) are dropped;
nothing is filled in.

The price used everywhere is the mid: (bid + ask) / 2.

Volume in these files is Dukascopy's own quoted size. It is not market volume
and is not used as a feature.
"""
from __future__ import annotations

import datetime as dt
import lzma
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

BASE = "https://datafeed.dukascopy.com/datafeed/XAUUSD"
POINT = 1000.0  # file integers are price * 1000
FIRST_MONTH = (2003, 5)

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "goldweek" / "raw"
HOURLY_FILE = ROOT / "data" / "goldweek" / "xauusd_hourly.parquet"

_CANDLE = np.dtype([("t", ">u4"), ("open", ">u4"), ("close", ">u4"),
                    ("low", ">u4"), ("high", ">u4"), ("vol", ">f4")])
_TICK = np.dtype([("ms", ">u4"), ("ask", ">u4"), ("bid", ">u4"),
                  ("askvol", ">f4"), ("bidvol", ">f4")])

_local = threading.local()

# The feed answers 429 when it wants fewer requests. A file is then asked for a few
# more times with long pauses. If it is still refused, nothing more is requested in
# this run: asking again only makes the refusal last longer.
REFUSAL_TRIES = 4
REFUSAL_PAUSE = 20.0
_refused = threading.Event()


def _session() -> requests.Session:
    if not hasattr(_local, "s"):
        s = requests.Session()
        s.headers["User-Agent"] = "Mozilla/5.0 (research; python-requests)"
        _local.s = s
    return _local.s


def _fetch(rel: str, *, final: bool, tries: int = 40, keep: bool = True) -> bytes | None:
    """Return the file's bytes, or None when the server says it does not exist.

    `final` files (completed months and days) are read from disk when present
    and never fetched again. The feed often answers 503 for a while; that is
    retried with a growing pause. A 429 ("too many requests") is given a few
    long pauses and then ends all requests for this run. With `keep`, a
    successful download is saved, and if every try fails the saved copy is
    returned in its place.
    """
    path = RAW / rel
    if final and path.exists():
        return path.read_bytes()
    url = f"{BASE}/{rel}"
    pause = 1.0
    refusals = 0
    for _ in range(tries):
        if _refused.is_set():
            break
        try:
            r = _session().get(url, timeout=40)
        except requests.RequestException:
            r = None
        if r is not None and r.status_code == 200:
            if keep:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(path.suffix + ".part")
                tmp.write_bytes(r.content)
                tmp.replace(path)
            return r.content
        if r is not None and r.status_code == 404:
            return None
        if r is not None and r.status_code == 429:
            refusals += 1
            if refusals >= REFUSAL_TRIES:
                _refused.set()
                break
            time.sleep(REFUSAL_PAUSE * refusals + random.random())
            continue
        time.sleep(pause + random.random())
        pause = min(pause * 1.6, 45.0)
    if keep and path.exists():
        return path.read_bytes()
    if _refused.is_set():
        raise RuntimeError(f"the price feed is refusing requests (too many requests); stopped at {url}")
    raise RuntimeError(f"could not download {url}")


def _candles(raw: bytes | None, start: dt.datetime) -> pd.DataFrame:
    cols = ["open", "high", "low", "close"]
    if not raw:
        return pd.DataFrame(columns=cols, index=pd.DatetimeIndex([], tz="UTC"))
    a = np.frombuffer(lzma.decompress(raw), dtype=_CANDLE)
    a = a[a["vol"] > 0]  # zero volume marks an hour or minute with no quotes
    idx = pd.Timestamp(start, tz="UTC") + pd.to_timedelta(a["t"].astype("int64"), unit="s")
    return pd.DataFrame({c: a[c].astype("float64") / POINT for c in cols}, index=idx)


def _mid(bid: pd.DataFrame, ask: pd.DataFrame) -> pd.DataFrame:
    both = bid.join(ask, how="inner", lsuffix="_b", rsuffix="_a")
    out = pd.DataFrame(index=both.index)
    for c in ["open", "high", "low", "close"]:
        out[c] = (both[f"{c}_b"] + both[f"{c}_a"]) / 2.0
    out["spread_close"] = both["close_a"] - both["close_b"]
    return out


def month_hourly(year: int, month: int) -> pd.DataFrame | None:
    """Hourly mid bars for one completed month, or None if not published."""
    start = dt.datetime(year, month, 1)
    sides = []
    for side in ("BID", "ASK"):
        raw = _fetch(f"{year}/{month - 1:02d}/{side}_candles_hour_1.bi5", final=True)
        if raw is None:
            return None
        sides.append(_candles(raw, start))
    return _mid(*sides)


def day_minutes(day: dt.date, *, final: bool) -> pd.DataFrame | None:
    """1-minute mid bars for one day, or None if not published yet."""
    start = dt.datetime(day.year, day.month, day.day)
    sides = []
    for side in ("BID", "ASK"):
        raw = _fetch(f"{day.year}/{day.month - 1:02d}/{day.day:02d}/{side}_candles_min_1.bi5",
                     final=final)
        if raw is None:
            return None
        sides.append(_candles(raw, start))
    return _mid(*sides)


def hour_ticks(day: dt.date, hour: int) -> pd.DataFrame | None:
    """Tick mid prices for one hour of one day (used only for the day in progress)."""
    # Never saved: a tick file read during its hour is incomplete.
    raw = _fetch(f"{day.year}/{day.month - 1:02d}/{day.day:02d}/{hour:02d}h_ticks.bi5",
                 final=False, tries=8, keep=False)
    if raw is None:
        return None
    if not raw:
        return pd.DataFrame(columns=["mid", "spread"], index=pd.DatetimeIndex([], tz="UTC"))
    a = np.frombuffer(lzma.decompress(raw), dtype=_TICK)
    start = pd.Timestamp(dt.datetime(day.year, day.month, day.day, hour), tz="UTC")
    idx = start + pd.to_timedelta(a["ms"].astype("int64"), unit="ms")
    ask = a["ask"].astype("float64") / POINT
    bid = a["bid"].astype("float64") / POINT
    return pd.DataFrame({"mid": (ask + bid) / 2.0, "spread": ask - bid}, index=idx)


def _to_hourly(minutes: pd.DataFrame) -> pd.DataFrame:
    if minutes.empty:
        return minutes
    g = minutes.groupby(minutes.index.floor("h"))
    return pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
        "close": g["close"].last(), "spread_close": g["spread_close"].last(),
    })


def _ticks_to_hourly(ticks: pd.DataFrame) -> pd.DataFrame:
    g = ticks.groupby(ticks.index.floor("h"))
    return pd.DataFrame({
        "open": g["mid"].first(), "high": g["mid"].max(), "low": g["mid"].min(),
        "close": g["mid"].last(), "spread_close": g["spread"].last(),
    })


def _months(first: tuple[int, int], last: tuple[int, int]):
    y, m = first
    while (y, m) <= last:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def load_hourly(now: pd.Timestamp | None = None, *, workers: int = 4,
                log=print) -> pd.DataFrame:
    """All hourly mid bars from May 2003 up to `now`.

    Index is the start of each hour in UTC. The column `complete` is False for
    the one bar that was still forming at `now`.
    """
    now = (now or pd.Timestamp.now(tz="UTC")).tz_convert("UTC")
    this_month = (now.year, now.month)
    prev = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)

    months = list(_months(FIRST_MONTH, prev))
    with ThreadPoolExecutor(workers) as pool:
        parts = list(pool.map(lambda ym: month_hourly(*ym), months))
    frames = []
    for ym, part in zip(months, parts):
        if part is None:
            # A month that just ended may not have its hourly file yet.
            if ym == prev:
                log(f"hourly file for {ym} not published yet; using minute files")
                frames.append(_month_from_minutes(ym, now, workers))
            else:
                log(f"no hourly file for {ym}")
        else:
            frames.append(part)
    frames.append(_month_from_minutes(this_month, now, workers))

    out = pd.concat([f for f in frames if f is not None and len(f)]).sort_index()
    out = out[~out.index.duplicated(keep="last")]
    out = out[out.index <= now]
    out["complete"] = out.index + pd.Timedelta(hours=1) <= now
    return out


def _month_from_minutes(ym: tuple[int, int], now: pd.Timestamp, workers: int) -> pd.DataFrame | None:
    y, m = ym
    first = dt.date(y, m, 1)
    days = []
    d = first
    while d.month == m and d <= now.date():
        days.append(d)
        d += dt.timedelta(days=1)
    today = now.date()
    with ThreadPoolExecutor(workers) as pool:
        # Yesterday's file is fetched again each run in case it was read while still being written.
        parts = list(pool.map(lambda day: day_minutes(day, final=day < today - dt.timedelta(days=1)), days))
    frames = []
    for day, part in zip(days, parts):
        if part is not None:
            frames.append(_to_hourly(part))
        elif day >= today - dt.timedelta(days=1):
            # The minute file is written after the day ends; use ticks until then.
            hours = range(24) if day < today else range(now.hour + 1)
            ticks = []
            for h in hours:
                try:
                    ticks.append(hour_ticks(day, h))
                except RuntimeError:
                    if _refused.is_set():
                        raise                  # a refusal ends the run; no forecast from old hours
                    break                      # keep only the unbroken run of hours
            ticks = [t for t in ticks if t is not None and len(t)]
            if ticks:
                frames.append(_ticks_to_hourly(pd.concat(ticks)))
    return pd.concat(frames) if frames else None


def save_hourly(df: pd.DataFrame) -> None:
    HOURLY_FILE.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(HOURLY_FILE)


def read_hourly() -> pd.DataFrame:
    return pd.read_parquet(HOURLY_FILE)


if __name__ == "__main__":
    t0 = time.time()
    df = load_hourly()
    save_hourly(df)
    print(f"{len(df):,} hourly bars, {df.index[0]} to {df.index[-1]}, "
          f"last close {df['close'].iloc[-1]:.2f}, {time.time() - t0:.0f}s")
