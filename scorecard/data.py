"""Prices, daily moves and model inputs on one shared trading calendar."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import config as C

H = C.HORIZON
FEATURES = ["y", "rv1", "rv5", "rv22", "rv66", "vix"]


def last_final_session(now_utc: datetime | None = None):
    """Latest date whose US close is certainly final.

    The S&P 500 closes at 20:00 or 21:00 UTC depending on daylight saving, so
    a bar dated D is only trusted from 21:15 UTC on D. Anything newer is a
    price from a session still in progress and is dropped.
    """
    now = now_utc or datetime.now(timezone.utc)
    return (now - timedelta(hours=21, minutes=15)).date()


def _download(ticker: str, adjusted: bool = False) -> pd.Series:
    """Daily closes. `adjusted` adds dividends back in, for measuring what a fund returned."""
    import yfinance as yf

    error = None
    for attempt in range(3):
        try:
            raw = yf.download(ticker, start=C.HISTORY_START, progress=False, auto_adjust=adjusted)
            close = raw["Close"]
            if isinstance(close, pd.DataFrame):
                close = close.iloc[:, 0]
            close = close.dropna()
            if len(close) > 500:
                close.index = pd.to_datetime(close.index).tz_localize(None).normalize()
                return close[~close.index.duplicated(keep="last")].sort_index()
            error = RuntimeError(f"only {len(close)} rows returned")
        except Exception as exc:  # network and Yahoo errors are retried
            error = exc
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"could not download {ticker}: {error}")


def align(raw: dict[str, pd.Series], vix: pd.Series, final_date) -> tuple[pd.DataFrame, pd.Series, dict]:
    """Put every series on the S&P 500 calendar, up to the last final session.

    A market that did not trade on an S&P day keeps its previous close. The
    returned `stale` says, per asset, how many of the latest calendar days
    had no bar of their own (0 on a normal day).
    """
    cal = raw[C.CALENDAR_ASSET].loc[:pd.Timestamp(final_date)].index
    prices = pd.DataFrame({a: s.reindex(cal, method="ffill") for a, s in raw.items()})
    stale = {a: int((cal > s.loc[:cal[-1]].index[-1]).sum()) for a, s in raw.items()}
    return prices, vix.reindex(cal, method="ffill"), stale


def load_market(now_utc: datetime | None = None):
    raw = {a: _download(m["ticker"]) for a, m in C.ASSETS.items()}
    vix = _download(C.VIX_TICKER)
    return align(raw, vix, last_final_session(now_utc))


def daily_moves(prices: pd.DataFrame) -> pd.DataFrame:
    out = {}
    for asset, meta in C.ASSETS.items():
        p = prices[asset]
        if meta["kind"] == "return":
            # The clip only bites on the two days in April 2020 when the oil
            # future went negative; without it those days are infinite.
            out[asset] = p.pct_change(fill_method=None).clip(-0.5, 0.5)
        else:
            out[asset] = p.diff()
    return pd.DataFrame(out)


def rms(x: pd.Series, n: int) -> pd.Series:
    """Typical daily move over n days: root of the mean squared move.

    Not a standard deviation on purpose. Ten days that each fall 1% have a
    standard deviation of zero, and that is not a calm fortnight.
    """
    return np.sqrt((x ** 2).rolling(n).mean())


def build_inputs(prices: pd.DataFrame, vix: pd.Series) -> pd.DataFrame:
    """One row per asset and trading day with everything known at that close.

    `ds` is the day's position on the calendar. `y` is the log of the typical
    daily move over the 10 days ending that day, so `y` ten rows later is the
    thing being forecast.
    """
    moves = daily_moves(prices)
    frames = []
    for asset, meta in C.ASSETS.items():
        floor = C.FLOOR[meta["kind"]]
        r = moves[asset]

        def lg(s):
            return np.log(s.clip(lower=floor))

        d = pd.DataFrame({
            "y": lg(rms(r, H)),
            "rv1": lg(r.abs()),
            "rv5": lg(rms(r, 5)),
            "rv22": lg(rms(r, 22)),
            "rv66": lg(rms(r, 66)),
            "vix": np.log(vix),
        })
        d["usual_vol"] = np.exp(d["y"]).rolling(C.RISK_WINDOW, min_periods=C.RISK_MIN).median()
        d["ds"] = np.arange(len(d))
        d["date"] = d.index
        d["unique_id"] = asset
        d["close"] = prices[asset]
        frames.append(d.reset_index(drop=True))
    first = max(int(f.dropna(subset=FEATURES)["ds"].iloc[0]) for f in frames)
    out = pd.concat([f[f["ds"] >= first] for f in frames], ignore_index=True)
    if out[FEATURES].isna().any().any():
        raise ValueError("gap in the model inputs after the common start date")
    return out


def outcomes(inputs: pd.DataFrame) -> pd.DataFrame:
    """What happened over the 10 trading days after each row, where known."""
    rows = []
    for asset, f in inputs.groupby("unique_id"):
        f = f.sort_values("ds")
        base, later = f["close"], f["close"].shift(-H)
        lowest = f["close"].rolling(H).min().shift(-H)      # lowest close of the 10 days
        if C.ASSETS[asset]["kind"] == "return":
            move = (later / base.where(base > 0) - 1).clip(lower=-1)
            low = (lowest / base.where(base > 0) - 1).clip(lower=-1)
        else:
            move = later - base
            low = lowest - base
        rows.append(pd.DataFrame({
            "asset": asset,
            "ds": f["ds"].values,
            "realised_log_vol": f["y"].shift(-H).values,
            "realised_move": move.values,
            "realised_low": low.values,
            "end_date": f["date"].shift(-H).values,
        }))
    return pd.concat(rows, ignore_index=True).dropna(subset=["realised_log_vol", "realised_move"])
