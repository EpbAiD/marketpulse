"""Ranges, scores and head-to-head comparisons."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C

H = C.HORIZON
LO, HI = (1 - C.COVERAGE) / 2, 1 - (1 - C.COVERAGE) / 2
KEYS = ["asof_date", "asset"]


def range_factors(history: pd.DataFrame, at_ds) -> pd.DataFrame:
    """How far the 10-day move has landed from zero, relative to the forecast.

    `history` holds one method's past forecasts for one asset with what
    happened next. For a forecast made at position p only rows whose 10 days
    had finished by p are used, so a range never borrows from its own future.
    Returns the lower and upper multipliers to apply to a new forecast.
    """
    at_ds = np.asarray(list(at_ds), dtype=int)
    empty = pd.DataFrame({"ds": at_ds, "q_lo": np.nan, "q_hi": np.nan})
    if history.empty or not len(at_ds):
        return empty
    h = history.dropna(subset=["log_vol", "realised_move"]).drop_duplicates("ds").set_index("ds").sort_index()
    if h.empty:
        return empty
    z = h["realised_move"] / (np.exp(h["log_vol"]) * np.sqrt(H))
    full = z.reindex(range(int(z.index.min()), int(max(at_ds.max(), z.index.max())) + 1))
    past = full.shift(H).rolling(C.CALIB_WINDOW, min_periods=C.CALIB_MIN)
    return pd.DataFrame({
        "ds": at_ds,
        "q_lo": past.quantile(LO).reindex(at_ds).values,
        "q_hi": past.quantile(HI).reindex(at_ds).values,
    })


def add_ranges(rows: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Attach range_lo and range_hi to forecast rows (needs ds, asset, entrant, log_vol)."""
    out = []
    for (entrant, asset), g in rows.groupby(["entrant", "asset"], sort=False):
        hist = history[(history["entrant"] == entrant) & (history["asset"] == asset)]
        q = range_factors(hist, g["ds"]).set_index("ds")
        width = np.exp(g["log_vol"].values) * np.sqrt(H)
        g = g.copy()
        g["range_lo"] = q["q_lo"].reindex(g["ds"]).values * width
        g["range_hi"] = q["q_hi"].reindex(g["ds"]).values * width
        out.append(g)
    return pd.concat(out, ignore_index=True) if out else rows.assign(range_lo=np.nan, range_hi=np.nan)


def score(forecasts: pd.DataFrame, outcomes: pd.DataFrame) -> pd.DataFrame:
    """Join forecasts (needs ds, asset) to outcomes; rows not yet finished drop out."""
    s = forecasts.merge(outcomes, on=["asset", "ds"], how="inner")
    s["abs_log_err"] = (s["log_vol"] - s["realised_log_vol"]).abs()
    has_range = s["range_lo"].notna() & s["range_hi"].notna()
    inside = (s["realised_move"] >= s["range_lo"]) & (s["realised_move"] <= s["range_hi"])
    s["inside"] = np.where(has_range, inside.astype(float), np.nan)
    return s


def official(scored: pd.DataFrame) -> pd.DataFrame:
    """Each method's forecast of record: challengers in testing are left out."""
    return scored[scored["role"] != "challenger"]


def summarise(scored: pd.DataFrame) -> pd.DataFrame:
    """One line per method: how far off, compared with naive, and range hit rate.

    'vs_naive' compares the two on exactly the same forecasts, so a method
    that started later is not flattered or punished by the days it missed.
    """
    scored = official(scored)
    ref = scored.loc[scored["entrant"] == C.REFERENCE, KEYS + ["abs_log_err"]].rename(
        columns={"abs_log_err": "ref_err"})
    lines = []
    for entrant in C.ENTRANTS:
        g = scored[scored["entrant"] == entrant]
        if g.empty:
            continue
        both = g.merge(ref, on=KEYS)
        lines.append({
            "entrant": entrant,
            "days": g["asof_date"].nunique(),
            "forecasts": len(g),
            "typical_miss_pct": (np.exp(g["abs_log_err"].mean()) - 1) * 100,
            "vs_naive": both["abs_log_err"].mean() / both["ref_err"].mean() if len(both) else np.nan,
            "ranges": int(g["inside"].notna().sum()),
            "inside_pct": g["inside"].mean() * 100,
        })
    return pd.DataFrame(lines)


def block_test(incumbent: pd.DataFrame, candidate: pd.DataFrame) -> dict:
    """Is the candidate's error reliably lower than the incumbent's?

    Both are compared on the forecasts they share. Forecasts made on
    neighbouring days cover nearly the same 10 days, so the daily differences
    are averaged into blocks of 10 forecast days and the test is run on the
    blocks. `p` is the one-sided chance of seeing a gain this large if the two
    were really equal. `gain` is the candidate's share of error removed.
    """
    from scipy import stats

    m = incumbent[KEYS + ["abs_log_err"]].merge(
        candidate[KEYS + ["abs_log_err"]], on=KEYS, suffixes=("_inc", "_cand"))
    daily = (m["abs_log_err_inc"] - m["abs_log_err_cand"]).groupby(m["asof_date"]).mean().sort_index()
    n = len(daily) // C.BLOCK
    out = {"days": int(len(daily)), "blocks": int(n), "gain": float("nan"), "p": float("nan")}
    if len(m):
        out["gain"] = float(daily.mean() / m["abs_log_err_inc"].mean())
    if n >= 2:
        blocks = daily.iloc[: n * C.BLOCK].values.reshape(n, C.BLOCK).mean(axis=1)
        sd = blocks.std(ddof=1)
        t = blocks.mean() / (sd / np.sqrt(n)) if sd > 0 else 0.0
        out["p"] = float(stats.t.sf(t, n - 1))
    return out


LEVELS = ["Low", "Normal", "High"]


def risk_level(ratio: float) -> str:
    """Low, Normal or High from expected move size divided by the usual size."""
    if pd.isna(ratio):
        return "n/a"
    return "Low" if ratio < C.RISK_LOW else "High" if ratio > C.RISK_HIGH else "Normal"


def level_evidence(history: pd.DataFrame) -> pd.DataFrame:
    """What the 10 days after each risk level looked like, per market.

    `history` needs asset, log_vol, usual_vol, realised_move, realised_low.
    `deep` is the fall that was exceeded in 1 fortnight out of 10, measured at
    the lowest close of the 10 days. For a yield, where a move either way
    matters, it is the size of move exceeded 1 time in 10. `higher` is how
    often the market ended the 10 days above where it started.
    """
    h = history.dropna(subset=["log_vol", "usual_vol", "realised_move", "realised_low"]).copy()
    h["level"] = (np.exp(h["log_vol"]) / h["usual_vol"]).map(risk_level)
    lines = []
    for (asset, level), g in h.groupby(["asset", "level"]):
        if C.ASSETS[asset]["kind"] == "return":
            deep = g["realised_low"].quantile(0.10)
        else:
            deep = g["realised_move"].abs().quantile(0.90)
        lines.append({"asset": asset, "level": level, "days": len(g), "deep": deep,
                      "typical": g["realised_move"].abs().median(),
                      "higher": (g["realised_move"] > 0).mean()})
    return pd.DataFrame(lines, columns=["asset", "level", "days", "deep", "typical", "higher"])
