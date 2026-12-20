"""Finer-than-hourly history: realised variance from 5-minute moves.

Run:  python -m goldweek.fine              download what is missing, then build
      python -m goldweek.fine --offline    build from the files already on disk

Downloads Dukascopy's 1-minute bid bars for every day since May 2003 (one
small file per day), keeps the price at each 5-minute mark, and stores for
each hour the sum of squared 5-minute log returns. That is a sharper
measurement of how much the price moved inside the hour than the hourly bar
gives. Bid quotes are used alone here; for measuring movement the half-spread
offset does not matter. Days that fail to download are listed and left out,
never filled in.

The feed starts refusing requests after a few thousand files. The saved
series therefore stops at the first run of more than three missing days: a
series with long holes in it would make trailing averages mean different
things in different years. Single missing days (the feed has no file for
some holidays) are left as they are.
"""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import data

FILE = data.ROOT / "data" / "goldweek" / "xauusd_rv5min.parquet"
FAILED = data.ROOT / "data" / "goldweek" / "rv5min_failed_days.txt"


def _day(day: dt.date, offline: bool = False):
    rel = f"{day.year}/{day.month - 1:02d}/{day.day:02d}/BID_candles_min_1.bi5"
    if offline and not (data.RAW / rel).exists():
        return day, "not downloaded"
    try:
        raw = data._fetch(rel, final=True, tries=12)
    except RuntimeError:
        return day, "failed"
    if raw is None:
        return day, "missing"
    m = data._candles(raw, dt.datetime(day.year, day.month, day.day))
    if m.empty:
        return day, None
    five = m["close"].groupby(m.index.floor("5min")).last()
    return day, five


def build(last_day: dt.date | None = None, workers: int = 4, offline: bool = False) -> pd.DataFrame:
    last_day = last_day or (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1))
    days, d = [], dt.date(2003, 5, 5)
    while d <= last_day:
        if d.weekday() != 5:                      # no quotes on Saturdays
            days.append(d)
        d += dt.timedelta(days=1)
    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(lambda d: _day(d, offline), days))
    bad = [f"{d} {r}" for d, r in res if isinstance(r, str)]
    FAILED.write_text("\n".join(bad))
    run, stop = 0, None
    for d, r in res:                       # stop at the first long hole
        run = run + 1 if isinstance(r, str) else 0
        if run > 3:
            stop = d - dt.timedelta(days=3)
            break
    res = [(d, r) for d, r in res if stop is None or d < stop]
    five = pd.concat([r for _, r in res if isinstance(r, pd.Series)]).sort_index()
    ret = np.log(five / five.shift())
    gap = five.index.to_series().diff() > pd.Timedelta(minutes=30)   # do not square a closure gap
    ret[gap.to_numpy()] = 0.0
    sq = (ret ** 2).fillna(0.0)
    out = pd.DataFrame({"rv5": sq.groupby(sq.index.floor("h")).sum(),
                        "n5": sq.groupby(sq.index.floor("h")).size()})
    FILE.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(FILE)
    return out


if __name__ == "__main__":
    import sys
    o = build(offline="--offline" in sys.argv)
    print(f"{len(o):,} hours with 5-minute data, {o.index[0]} to {o.index[-1]}; "
          f"days not downloaded: {len(FAILED.read_text().splitlines())}")
