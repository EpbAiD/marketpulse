"""Hourly prices for many liquid markets, used only to train the pooled models (see pooled.py).

Run:  python -m goldweek.markets        download what is missing and rebuild the per-market files

Gold alone gives about 1,100 finished weeks, too few for a flexible model to
learn from. The same free feed carries currencies, silver, oil, copper and
share indices, each with its own two decades of hourly bars. A model trained
on all of them sees some fifty times more weeks; whether what it learns
carries over to gold is then tested on gold alone.

Convention: Dukascopy's hourly BID candles for completed months, one file per
market and month. Only returns and ranges relative to the price are used, so
the bid side is enough and the size of a price point does not matter. Months
a market did not exist are skipped. Nothing is filled in.

The seven dollar pairs are also read for the completed days of the month in
progress, from the feed's 1-minute files, because the dollar is an input to
gold's own rows up to the latest week. The other markets only supply training
weeks, which must have ended before the gold week being forecast, so the
month in progress is not needed for them.

Gold itself is never read from here: its rows come from its own mid-price
history (data.py), the same one the forecast and the record use.
"""
from __future__ import annotations

import datetime as dt
import lzma
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

from . import data, weeks

ROOT_URL = "https://datafeed.dukascopy.com/datafeed"
DIR = data.RAW.parent / "markets"
RAW = DIR / "raw"
FIRST = (2003, 5)
MIN_BARS = 30_000          # about five years of hours; shorter histories are left out

GROUPS = {
    "currency": [
        "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD",
        "EURJPY", "EURGBP", "EURCHF", "EURAUD", "EURCAD", "EURNZD",
        "GBPJPY", "GBPCHF", "GBPAUD", "GBPCAD", "GBPNZD",
        "AUDJPY", "AUDNZD", "AUDCAD", "AUDCHF", "CADJPY", "CADCHF", "CHFJPY",
        "NZDJPY", "NZDCAD", "NZDCHF",
        "USDSEK", "USDNOK", "USDSGD", "USDMXN", "USDZAR", "USDPLN", "USDHUF", "USDCZK",
        "EURSEK", "EURNOK", "EURPLN", "EURHUF",
    ],
    "metal": ["XAGUSD"],
    "commodity": ["BRENTCMDUSD", "LIGHTCMDUSD", "COPPERCMDUSD", "GASCMDUSD"],
    "index": ["USA500IDXUSD", "USATECHIDXUSD", "USA30IDXUSD", "DEUIDXEUR", "GBRIDXGBP", "JPNIDXJPY",
              "FRAIDXEUR", "EUSIDXEUR", "AUSIDXAUD", "HKGIDXHKD", "CHEIDXCHF"],
}
SYMBOLS = [s for group in GROUPS.values() for s in group]
# The dollar against the other major currencies: +1 when the dollar is the first currency of the pair.
DOLLAR = {"EURUSD": -1, "GBPUSD": -1, "AUDUSD": -1, "NZDUSD": -1, "USDJPY": 1, "USDCHF": 1, "USDCAD": 1}


def _fetch(sym: str, year: int, month: int, tries: int = 12) -> bytes | None:
    """One month of hourly bid candles, or None when the feed has none or keeps refusing."""
    path = RAW / sym / f"{year}_{month:02d}.bi5"
    none = path.with_suffix(".none")
    if path.exists():
        return path.read_bytes()
    if none.exists():
        return None
    url = f"{ROOT_URL}/{sym}/{year}/{month - 1:02d}/BID_candles_hour_1.bi5"
    pause = 1.0
    for _ in range(tries):
        try:
            r = data._session().get(url, timeout=40)
        except requests.RequestException:
            r = None
        if r is not None and r.status_code == 200:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(r.content)
            tmp.replace(path)
            return r.content
        if r is not None and r.status_code == 404:
            path.parent.mkdir(parents=True, exist_ok=True)
            none.write_bytes(b"")
            return None
        time.sleep(pause + random.random())
        pause = min(pause * 1.6, 30.0)
    return None                      # left as a gap; the next run tries again


def _decode(raw: bytes, year: int, month: int, day: int = 1) -> pd.DataFrame | None:
    try:
        a = np.frombuffer(lzma.decompress(raw), dtype=data._CANDLE)
    except (lzma.LZMAError, ValueError):
        return None
    a = a[a["vol"] > 0]
    if not len(a):
        return None
    idx = pd.Timestamp(dt.datetime(year, month, day), tz="UTC") + pd.to_timedelta(a["t"].astype("int64"), unit="s")
    return pd.DataFrame({c: a[c].astype("float64") for c in ("open", "high", "low", "close")}, index=idx)


def month_in_progress(sym: str, now: pd.Timestamp | None = None, tries: int = 12) -> pd.DataFrame | None:
    """Hourly bars for the completed days of the month in progress, built from the feed's 1-minute bid bars."""
    now = now or pd.Timestamp.now(tz="UTC")
    parts = []
    for day in pd.date_range(now.normalize().replace(day=1), now.normalize() - pd.Timedelta(days=1), freq="D"):
        path = RAW / sym / f"{day:%Y_%m_%d}.bi5"
        raw = path.read_bytes() if path.exists() else None
        url = f"{ROOT_URL}/{sym}/{day.year}/{day.month - 1:02d}/{day.day:02d}/BID_candles_min_1.bi5"
        pause = 1.0
        for _ in range(0 if raw is not None else tries):
            try:
                r = data._session().get(url, timeout=40)
            except requests.RequestException:
                r = None
            if r is not None and r.status_code == 200:
                raw = r.content
                if day < now.normalize() - pd.Timedelta(days=1):      # yesterday's file may still be being written
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(raw)
                break
            if r is not None and r.status_code == 404:
                break
            time.sleep(pause + random.random())
            pause = min(pause * 1.6, 30.0)
        m = _decode(raw, day.year, day.month, day.day) if raw else None
        if m is not None:
            parts.append(m)
    if not parts:
        return None
    g = pd.concat(parts).sort_index()
    k = g.groupby(g.index.floor("h"))
    return pd.DataFrame({"open": k["open"].first(), "high": k["high"].max(), "low": k["low"].min(), "close": k["close"].last()})


def last_month(now: pd.Timestamp | None = None) -> tuple[int, int]:
    now = now or pd.Timestamp.now(tz="UTC")
    return (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)


def build(sym: str, months: list[tuple[int, int]]) -> pd.DataFrame | None:
    frames = []
    for y, m in months:
        raw = _fetch(sym, y, m, tries=1)
        part = _decode(raw, y, m) if raw else None
        if part is not None:
            frames.append(part)
    if not frames:
        return None
    if sym in DOLLAR:
        part = month_in_progress(sym)
        if part is not None:
            frames.append(part)
    out = pd.concat(frames).sort_index()
    out = out[~out.index.duplicated(keep="last")]
    out = out[(out[["open", "high", "low", "close"]] > 0).all(axis=1)]
    out["spread_close"] = 0.0
    out["complete"] = True
    out.to_parquet(DIR / f"{sym}.parquet")
    return out


def download(symbols: list[str] | None = None, workers: int = 6) -> None:
    symbols = symbols or SYMBOLS
    months = list(data._months(FIRST, last_month()))
    jobs = [(s, y, m) for s in symbols for y, m in months]
    done = [0]

    def one(job):
        _fetch(*job)
        done[0] += 1
        if done[0] % 1000 == 0:
            print(f"{done[0]:,} of {len(jobs):,} monthly files", flush=True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, jobs))
    DIR.mkdir(parents=True, exist_ok=True)
    for s in symbols:
        h = build(s, months)
        if h is None:
            print(f"{s}: no data", flush=True)
        else:
            print(f"{s}: {len(h):,} bars, {h.index[0].date()} to {h.index[-1].date()}", flush=True)


def available() -> list[str]:
    """Markets with a long enough history on disk."""
    out = []
    for s in SYMBOLS:
        f = DIR / f"{s}.parquet"
        if f.exists() and len(pd.read_parquet(f, columns=["close"])) >= MIN_BARS:
            out.append(s)
    return out


def bars(sym: str) -> weeks.Bars:
    return weeks.Bars(pd.read_parquet(DIR / f"{sym}.parquet"))


if __name__ == "__main__":
    t0 = time.time()
    download([a for a in sys.argv[1:] if not a.startswith("-")] or None)
    print(f"{len(available())} markets ready, {time.time() - t0:.0f}s")
