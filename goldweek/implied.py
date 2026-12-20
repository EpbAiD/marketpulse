"""Options-implied volatility for gold: the Cboe Gold ETF Volatility Index (GVZ).

Run:  python -m goldweek.implied      download or refresh the daily history

GVZ is Cboe's estimate of the 30-day volatility that options on the largest
gold fund are priced for, in percent a year. Cboe publishes one closing value
per US trading day in its own history file, from 18 September 2009.

The close is set after the US options session (16:15 New York). A forecast
uses the latest value dated before the New York date of its data cutoff, so
it never depends on a value that might not have been published yet. The
`same_day` variant also takes the cutoff day's own close when the cutoff is at
or after 17:00 New York; it is measured for comparison only.
"""
from __future__ import annotations

import io

import numpy as np
import pandas as pd
import requests

from . import data
from .weeks import NY

URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/GVZ_History.csv"
FILE = data.RAW.parent / "implied" / "cboe_gvz.csv"
MAX_AGE_DAYS = 6        # an older latest value is treated as missing


def download() -> pd.Series:
    r = requests.get(URL, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    text = r.text
    if not text.lstrip().upper().startswith("DATE,GVZ"):
        raise ValueError("unexpected file from Cboe")
    s = _parse(text)
    if len(s) < 4000 or not (5 < s.min() and s.max() < 150):
        raise ValueError("Cboe file failed the sanity check")
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(text)
    return s


def _parse(text: str) -> pd.Series:
    d = pd.read_csv(io.StringIO(text))
    d.columns = [c.strip().upper() for c in d.columns]
    s = pd.Series(pd.to_numeric(d["GVZ"], errors="coerce").to_numpy(),
                  index=pd.to_datetime(d["DATE"], format="%m/%d/%Y"), name="gvz")
    return s.dropna().sort_index()


def read() -> pd.Series | None:
    return _parse(FILE.read_text()) if FILE.exists() else None


def at(cut_utc, gvz: pd.Series, same_day: bool = False) -> np.ndarray:
    """The value a forecast with each data cutoff may use, or NaN when there is none recent enough."""
    local = pd.DatetimeIndex(cut_utc).tz_convert(NY)
    day = pd.DatetimeIndex(local.tz_localize(None).normalize())
    if same_day:
        day = day + pd.to_timedelta(np.where(local.hour >= 17, 1, 0), unit="D")
    pos = gvz.index.searchsorted(day, side="left") - 1          # last value dated before `day`
    out = np.full(len(day), np.nan)
    ok = pos >= 0
    age = (day[ok] - gvz.index[pos[ok]]) / pd.Timedelta(days=1)
    out[ok] = np.where(age <= MAX_AGE_DAYS, gvz.to_numpy()[pos[ok]], np.nan)
    return out


def attach(t: pd.DataFrame, gvz: pd.Series | None = None) -> pd.DataFrame:
    """Add the columns `gvz` and `gvz_same` to a checkpoint table."""
    gvz = read() if gvz is None else gvz
    if gvz is None:
        return t.assign(gvz=np.nan, gvz_same=np.nan)
    return t.assign(gvz=at(t["cut_utc"], gvz), gvz_same=at(t["cut_utc"], gvz, same_day=True))


VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
VIX_FILE = FILE.with_name("cboe_vix.csv")


def _parse_vix(text: str) -> pd.Series:
    d = pd.read_csv(io.StringIO(text))
    d.columns = [c.strip().upper() for c in d.columns]
    s = pd.Series(pd.to_numeric(d["CLOSE"], errors="coerce").to_numpy(),
                  index=pd.to_datetime(d["DATE"], format="%m/%d/%Y"), name="vix")
    return s.dropna().sort_index()


def download_vix() -> pd.Series:
    """Cboe's stock-market volatility index (VIX), daily closes from 1990. Used with the same one-day delay as GVZ."""
    r = requests.get(VIX_URL, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    s = _parse_vix(r.text)
    if len(s) < 9000 or not (5 < s.min() and s.max() < 150):
        raise ValueError("Cboe VIX file failed the sanity check")
    VIX_FILE.parent.mkdir(parents=True, exist_ok=True)
    VIX_FILE.write_text(r.text)
    return s


def read_vix() -> pd.Series | None:
    return _parse_vix(VIX_FILE.read_text()) if VIX_FILE.exists() else None


def attach_vix(t: pd.DataFrame, vix: pd.Series | None = None) -> pd.DataFrame:
    """Add the column `vix`: the latest close dated before the day of each row's data cutoff."""
    vix = read_vix() if vix is None else vix
    if vix is None:
        return t.assign(vix=np.nan)
    return t.assign(vix=pd.Series(at(t["cut_utc"], vix)).ffill().bfill().to_numpy())


if __name__ == "__main__":
    v = download_vix()
    print(f"VIX: {len(v):,} daily values, {v.index[0].date()} to {v.index[-1].date()}, latest {v.iloc[-1]:.2f}")
    s = download()
    print(f"{len(s):,} daily values, {s.index[0].date()} to {s.index[-1].date()}, latest {s.iloc[-1]:.2f}")
