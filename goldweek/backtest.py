"""Walk-forward test of every method at the four standard checkpoints.

Run:  python -m goldweek.backtest
      python -m goldweek.backtest --implied-only  only the implied-volatility test
      python -m goldweek.backtest --next-only     only the next-week, Thursday-close and fixed-band tests

For each week, each method forecasts from weeks before it only (see
models.py). Scoring starts after 208 eligible weeks (104 to fit, 104 to
calibrate). The scored span is cut in two at SPLIT: the method is chosen on
the earlier part by a fixed rule, and the later part is reported untouched.
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binom

from . import data, events, fine, implied, models, weeks
from .models import BASELINES, CANDIDATES, LEVELS

OUT = Path(__file__).resolve().parents[1] / "outputs" / "goldweek"
SPLIT = pd.Timestamp("2018-01-01")
MIN_GAIN = 0.02          # a candidate must beat the best baseline by this share of its score
MIN_YEARS = 0.60         # and in at least this share of calendar years
TIE = 0.01               # candidates this close to the best count as tied; simplest wins


def prepare(bars: weeks.Bars, H: int, now=None):
    """Eligible finished weeks, plus the unfinished week if its checkpoint has passed."""
    t, paths = weeks.checkpoint_table(bars, H, now)
    keep = (t["eligible"] | (~t["finished"] & (t["known_share"] >= 0.8))).to_numpy()
    return t[keep], paths[keep]


def forecasts(bars: weeks.Bars, H: int, names: list[str], now=None) -> pd.DataFrame:
    """One row per week and method: the forecast, and the outcome once known."""
    t, paths = prepare(bars, H, now)
    return frame(t, paths, H, names)


def frame(t: pd.DataFrame, paths: np.ndarray, H: int, names: list[str]) -> pd.DataFrame:
    res = models.run(t, paths, H, names)
    rv = t["rv_20d"].to_numpy()
    vol_high = np.array([False] + [rv[i] > np.median(rv[:i]) for i in range(1, len(t))])
    frames = []
    for name in names:
        med, rng = res[name]
        d = pd.DataFrame({
            "week": t.index, "H": H, "method": name, "cut_utc": t["cut_utc"].to_numpy(),
            "price": t["price"].to_numpy(), "prev_close": t["prev_close"].to_numpy(),
            "close": t["close"].to_numpy(), "y": t["y"].to_numpy(), "scale": res["_scale"], "med": med,
            "vol_high": vol_high, "bull": (t["slope52"] > 0).to_numpy(),
            "correction": (t["dd52"] <= -0.10).to_numpy(), "week_ret": t["week_ret"].to_numpy(),
        })
        for j, L in enumerate(LEVELS):
            d[f"lo{int(L * 100)}"] = rng[:, j, 0]
            d[f"hi{int(L * 100)}"] = rng[:, j, 1]
        frames.append(d)
    return pd.concat(frames, ignore_index=True)


def score(f: pd.DataFrame) -> pd.DataFrame:
    """Per-forecast scores for finished weeks. Widths and scores are in percent of price."""
    s = f[f["med"].notna() & f["y"].notna()].copy()
    y = s["y"].to_numpy()
    wis = 0.5 * np.abs(y - s["med"].to_numpy())
    for L in LEVELS:
        k, a = int(L * 100), 1 - L
        lo, hi = s[f"lo{k}"].to_numpy(), s[f"hi{k}"].to_numpy()
        s[f"hit{k}"] = (y >= lo) & (y <= hi)
        s[f"width{k}"] = (np.exp(hi) - np.exp(lo)) * 100
        isc = (hi - lo) + (2 / a) * np.clip(lo - y, 0, None) + (2 / a) * np.clip(y - hi, 0, None)
        s[f"is{k}"] = isc * 100
        wis = wis + (a / 2) * isc
    s["wis"] = wis / (len(LEVELS) + 0.5) * 100
    s["abs_err"] = np.abs(y - s["med"].to_numpy()) * 100
    s["period"] = np.where(s["week"] < SPLIT, "selection", "holdout")
    return s


def table(s: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Coverage, width and scores for each group."""
    rows = []
    for key, g in s.groupby(by, sort=False):
        key = key if isinstance(key, tuple) else (key,)
        r = dict(zip(by, key))
        r["weeks"] = len(g)
        r["wis"] = g["wis"].mean()
        r["abs_err"] = g["abs_err"].mean()
        for L in LEVELS:
            k = int(L * 100)
            r[f"cover{k}"] = g[f"hit{k}"].mean() * 100
            r[f"width{k}"] = g[f"width{k}"].mean()
            r[f"medwidth{k}"] = g[f"width{k}"].median()
            r[f"is{k}"] = g[f"is{k}"].mean()
            r[f"p_under{k}"] = float(binom.cdf(int(g[f"hit{k}"].sum()), len(g), L))
        rows.append(r)
    return pd.DataFrame(rows)


def select(s: pd.DataFrame, baselines: list[str] = BASELINES, candidates: list[str] = CANDIDATES) -> dict:
    """Choose one method on the selection period by a rule fixed before looking.

    Score = weighted interval score, divided by the last-price baseline's at
    the same checkpoint, averaged over the four checkpoints. A method is
    admissible only if no coverage level, pooled over checkpoints, is
    significantly below its target (one-sided binomial test, 5%). The best
    admissible candidate replaces the best admissible baseline only if it is
    at least MIN_GAIN better and better in MIN_YEARS of calendar years.
    """
    dev = s[s["period"] == "selection"]
    wis = dev.groupby(["method", "H"])["wis"].mean().unstack()
    rel = (wis / wis.loc["last_price"]).mean(axis=1)
    pooled = table(dev, ["method"]).set_index("method")
    ok = (pooled[[f"p_under{int(L * 100)}" for L in LEVELS]] >= 0.05).all(axis=1)

    def best(names, tie=0.0):
        adm = [n for n in names if n in rel.index and ok[n]]
        if not adm:
            return None
        top = min(rel[n] for n in adm)
        return next(n for n in adm if rel[n] <= top * (1 + tie))

    base, cand = best(baselines), best(candidates, TIE)
    out = {"rule": {"min_gain": MIN_GAIN, "min_years": MIN_YEARS, "tie": TIE, "split": str(SPLIT.date())},
           "score_vs_last_price": {k: round(float(v), 4) for k, v in rel.sort_values().items()},
           "coverage_admissible": {k: bool(v) for k, v in ok.items()},
           "best_baseline": base, "best_candidate": cand}
    chosen = base
    if base and cand:
        gain = 1 - rel[cand] / rel[base]
        yr = dev.assign(year=dev["week"].dt.year).groupby(["method", "year", "H"])["wis"].mean().unstack()
        ratio = (yr.loc[cand] / yr.loc[base]).mean(axis=1)
        share = float((ratio < 1).mean())
        out.update(gain_vs_best_baseline=round(float(gain), 4), years_better=round(share, 3),
                   years_tested=int(len(ratio)))
        if gain >= MIN_GAIN and share >= MIN_YEARS:
            chosen = cand
    elif cand:
        chosen = cand
    out["chosen"] = chosen
    return out


# ------------------------------------------------- the following week's close

NEXT_CHECKPOINTS = {"Mon": 96, "Tue": 72, "Wed": 48, "Thu": 24, "Fri": 0}


def prepare_next(bars: weeks.Bars, H: int, now=None, shut: bool = False) -> pd.DataFrame:
    """Rows for a forecast of the following week's close, made H hours before this week's close.

    Past rows: weeks that ran to a normal Friday close and whose following
    week closed properly (on Thursday when its Friday was a holiday). The
    present week's row follows them if its outcome is still to come. With
    `shut`, the present week ends on Thursday, so its row is read 24 hours
    earlier on the Friday-based clock.
    """
    t, _ = weeks.checkpoint_table(bars, H, now)
    past = t[t["full_week"] & (t["known_share"] >= 0.8) & t["ok2"]]
    src = weeks.checkpoint_table(bars, H + 24, now)[0] if shut else t
    last = src.iloc[[-1]]
    r = last.iloc[0]
    live = (last.index[0] == pd.Timestamp(bars.weeks[-1]) and r["known_share"] >= 0.8
            and not r["ok2"] and pd.isna(r["y2"]))
    return pd.concat([past, last]) if live else past


def known_next(t: pd.DataFrame) -> np.ndarray:
    """For each row, how many earlier next-week outcomes had been observed when it was made."""
    c2 = pd.DatetimeIndex(t["close2_utc"])
    seen = np.asarray(c2.notna())
    assert not seen[np.argmin(seen):].any() or seen.all(), "rows awaiting an outcome must come last"
    c2 = c2[seen]
    return np.array([min(i, int(c2.searchsorted(cut, side="right")))
                     for i, cut in enumerate(pd.DatetimeIndex(t["cut_utc"]))])


def with_inputs(t: pd.DataFrame, method: str) -> pd.DataFrame:
    """Add the implied-volatility columns when the method needs them, dropping rows that have none."""
    if method not in models.IMPLIED:
        return t
    t = implied.attach(t)
    return t[t["gvz"].notna()]


def in_use() -> str:
    """The method the live forecast uses: the main rule's choice, unless a later test replaced it."""
    sel = json.loads((OUT / "selection.json").read_text())
    return sel.get("in_use", sel["chosen"])


def next_frame(t: pd.DataFrame, H: int, names: list[str]) -> pd.DataFrame:
    """Walk-forward ranges for the following week's close, one row per week and method."""
    known = known_next(t)
    y = t["y2"].to_numpy()
    rv = t["rv_20d"].to_numpy()
    vol_high = np.array([False] + [rv[i] > np.median(rv[:i]) for i in range(1, len(t))])
    frames = []
    for name in names:
        med, rng = models._nest(*models.lagged_ranges(y, models.next_scale(t, H, name), known))
        d = pd.DataFrame({
            "week": t.index, "target": t.index + pd.Timedelta(days=7), "H": H, "method": name,
            "cut_utc": t["cut_utc"].to_numpy(), "price": t["price"].to_numpy(),
            "prev_close": t["prev_close"].to_numpy(), "close": t["close2"].to_numpy(), "y": y, "med": med,
            "sess2": t["sess2"].to_numpy(), "vol_high": vol_high, "week_ret": y,
        })
        for j, L in enumerate(LEVELS):
            d[f"lo{int(L * 100)}"] = rng[:, j, 0]
            d[f"hi{int(L * 100)}"] = rng[:, j, 1]
        frames.append(d)
    return pd.concat(frames, ignore_index=True)


def _cover(g: pd.DataFrame) -> dict:
    out = {"forecasts": int(len(g))}
    for L in LEVELS:
        k = int(L * 100)
        out[f"cover{k}"] = round(float(g[f"hit{k}"].mean() * 100), 1) if len(g) else None
        out[f"inside{k}"] = int(g[f"hit{k}"].sum())
        out[f"width{k}"] = round(float(g[f"width{k}"].mean()), 2) if len(g) else None
    return out


def _thursday_weeks(bars: weeks.Bars) -> list[pd.Timestamp]:
    """Past weeks that ended with Thursday's session in the feed (Friday shut)."""
    out = []
    for w, fr in enumerate(pd.to_datetime(bars.weeks)):
        last = int(bars.slot[bars.end[w] - 1])
        if weeks.friday_shut(fr) and weeks.last_slot_needed(True) <= last < 100:
            out.append(fr)
    return out


def next_test(method: str | None = None) -> dict:
    """Walk-forward test of the next-week ranges, and of weeks that end on a Thursday.

    The method is not chosen again here: the one already in use for this
    week's close is applied to the longer horizon and checked, next to the
    plain last-price range and the 20-session volatility range.
    """
    method = method or in_use()
    bars = load_bars()
    names = list(dict.fromkeys(["last_price", "vol_20d", "atr_14d", method]))
    label = {v: k for k, v in NEXT_CHECKPOINTS.items()}
    tables = {H: weeks.checkpoint_table(bars, H)[0] for H in NEXT_CHECKPOINTS.values()}

    frames = []
    for H, t in tables.items():
        past = t[t["full_week"] & (t["known_share"] >= 0.8) & t["ok2"]]
        frames.append(next_frame(past, H, names))
    f = pd.concat(frames, ignore_index=True)
    f["checkpoint"] = f["H"].map(label)
    s = score(f)
    parts = [table(s, ["method", "checkpoint"]).assign(period="all"),
             table(s, ["method", "checkpoint", "period"]),
             table(s, ["method", "period"]).assign(checkpoint="pooled"),
             table(s, ["method"]).assign(checkpoint="pooled", period="all")]
    summary = pd.concat(parts, ignore_index=True)
    summary.to_csv(OUT / "next_week_summary.csv", index=False)

    led = s[s["method"] == method].copy()
    cols = {"week_forecast": led["target"].dt.date, "made": led["checkpoint"], "data_cutoff_utc": led["cut_utc"],
            "price_at_cutoff": led["price"].round(2)}
    for L in LEVELS:
        k = int(L * 100)
        cols[f"low{k}"] = (led["price"] * np.exp(led[f"lo{k}"])).round(2)
        cols[f"high{k}"] = (led["price"] * np.exp(led[f"hi{k}"])).round(2)
    cols["actual_close"] = led["close"].round(2)
    for L in LEVELS:
        cols[f"inside{int(L * 100)}"] = led[f"hit{int(L * 100)}"]
    pd.DataFrame(cols).sort_values(["week_forecast", "data_cutoff_utc"]).to_csv(OUT / "next_week_ledger.csv", index=False)

    wis = s.groupby(["method", "H"])["wis"].mean().unstack()
    rel = (wis / wis.loc["last_price"]).mean(axis=1)
    hold = s[s["period"] == "holdout"]
    wis_h = hold.groupby(["method", "H"])["wis"].mean().unstack()
    rel_h = (wis_h / wis_h.loc["last_price"]).mean(axis=1)
    mine = s[s["method"] == method]
    thu = _thursday_weeks(bars)
    out = {"method": method,
           "scored": {"first": str(s["week"].min().date()), "last": str(s["week"].max().date())},
           "score_vs_last_price": {"all": {k: round(float(v), 4) for k, v in rel.items()},
                                   "since_2018": {k: round(float(v), 4) for k, v in rel_h.items()}},
           "by_checkpoint": {}, "pooled": {}, "up_share": round(float((mine["y"] > 0).mean() * 100), 1)}
    for cp in NEXT_CHECKPOINTS:
        g = mine[mine["checkpoint"] == cp]
        out["by_checkpoint"][cp] = {"all": _cover(g), "since_2018": _cover(g[g["period"] == "holdout"])}
    for m in names:
        g = s[s["method"] == m]
        out["pooled"][m] = {"all": _cover(g), "since_2018": _cover(g[g["period"] == "holdout"]),
                            "high_volatility": _cover(g[g["vol_high"]]), "low_volatility": _cover(g[~g["vol_high"]])}
    # next-week forecasts whose target week ended on a Thursday
    out["target_week_ends_thursday"] = dict(weeks=int(mine.loc[mine["target"].isin(thu), "target"].nunique()),
                                            **_cover(mine[mine["target"].isin(thu)]))

    # Weeks that themselves end on Thursday. They are too few to calibrate on, so their
    # ranges come from normal weeks at the same number of hours before the close.
    own, nxt = [], []
    for H in (72, 48, 24, 0):
        src = tables[H + 24]
        rows = src[src.index.isin(thu) & (src["known_share"] >= 0.8)]
        base = tables[H]
        if H:
            pool = base[base["eligible"]]
            e = pool["y"].to_numpy() / models.plain_scale(pool, H, method)
        past2 = base[base["full_week"] & (base["known_share"] >= 0.8) & base["ok2"]]
        e2 = past2["y2"].to_numpy() / models.next_scale(past2, H, method)
        c2 = pd.DatetimeIndex(past2["close2_utc"])
        for wk, r in rows.iterrows():
            one = pd.DataFrame([r])
            if H:
                m = int((pool.index < wk).sum())
                if m >= models.T0 + models.BURN:
                    own.append(_hits(r["y"], models.plain_scale(one, H, method)[0], e[:m], wk, H))
            m2 = int(c2.searchsorted(r["cut_utc"], side="right"))
            if r["ok2"] and m2 >= models.T0 + models.BURN:
                nxt.append(_hits(r["y2"], models.next_scale(one, H, method)[0], e2[:m2], wk, H))
    for key, rows in (("week_ends_thursday", own), ("next_week_from_a_thursday_week", nxt)):
        d = pd.DataFrame(rows)
        out[key] = dict(weeks=int(d["week"].nunique()) if len(d) else 0, **(_cover(d) if len(d) else {"forecasts": 0}))
    (OUT / "next_week.json").write_text(json.dumps(out, indent=2))
    return out


def _hits(y: float, scale: float, past: np.ndarray, week, H: int) -> dict:
    row = {"week": week, "H": H}
    for L in LEVELS:
        k = int(L * 100)
        lo, hi = models._bounds(past, 1 - L)
        row[f"hit{k}"] = bool(scale * lo <= y <= scale * hi)
        row[f"width{k}"] = float((np.exp(scale * hi) - np.exp(scale * lo)) * 100)
    return row


# --------------------------------------------------- implied volatility test

IMPLIED_REFS = ["last_price", "vol_20d", "atr_14d", "har"]


def _implied_one(H: int) -> pd.DataFrame:
    bars = load_bars()
    t, paths = prepare(bars, H)
    full = frame(t, paths, H, IMPLIED_REFS)                      # as deployed: calibrated on all history
    ti = implied.attach(t)
    keep = (ti["gvz"].notna() & ti["gvz_same"].notna()).to_numpy()
    sub = frame(ti[keep], paths[keep], H, models.IMPLIED + ["gvz_sameday"])
    return pd.concat([full, sub], ignore_index=True)


def implied_test() -> dict | None:
    """Does the options market's volatility figure give better ranges than the method in use?

    The figure exists from September 2009, so its methods are first scored
    208 weeks later. Every method is compared on those same weeks. The rule
    is the main one: the best implied-volatility method replaces the method
    in use only if its score on the weeks before SPLIT is at least MIN_GAIN
    lower and it is ahead in MIN_YEARS of calendar years. Weeks from SPLIT on
    are reported and play no part in the decision.
    """
    gvz = implied.read()
    if gvz is None:
        return None
    sel_main = json.loads((OUT / "selection.json").read_text())
    base = sel_main["chosen"]
    hs = list(weeks.CHECKPOINTS.values())
    with ProcessPoolExecutor(len(hs)) as pool:
        s = score(pd.concat(list(pool.map(_implied_one, hs)), ignore_index=True))
    have = s.loc[s.method == "gvz", ["week", "H"]]
    s = s.merge(have, on=["week", "H"])                         # the same weeks for every method
    rule = select(s, baselines=[base], candidates=models.IMPLIED)
    out = {"data": {"source": "Cboe GVZ daily history", "first": str(gvz.index[0].date()), "last": str(gvz.index[-1].date())},
           "scored": {"first": str(s["week"].min().date()), "last": str(s["week"].max().date()),
                      "forecasts": int((s.method == "gvz").sum()),
                      "before_split": int(((s.method == "gvz") & (s.period == "selection")).sum())},
           "compared_with": base, "rule": rule, "methods": {}}
    for per in ("selection", "holdout"):
        d = s[s.period == per]
        wis = d.groupby(["method", "H"])["wis"].mean().unstack()
        rel = (wis / wis.loc["last_price"]).mean(axis=1)
        for m, g in d.groupby("method"):
            out["methods"].setdefault(m, {})[per] = dict(score_vs_last_price=round(float(rel[m]), 4), **_cover(g))
    out["in_use"] = rule["chosen"]
    (OUT / "implied_test.json").write_text(json.dumps(out, indent=2))
    sel_main["in_use"] = rule["chosen"]
    (OUT / "selection.json").write_text(json.dumps(sel_main, indent=2))
    return out


# ------------------------------------------------------------- second round

ROUND2_REFS = ["last_price", "atr_14d", "har"]
NEAR_HOURS = (1, 2, 3, 6, 12)
NEAR_METHODS = ["last_price", "atr_14d", "atr_recent5y", "atr_recent2y"]


def _round2_one(H: int) -> pd.DataFrame:
    bars = load_bars()
    t, paths = prepare(bars, H)
    t = events.attach(implied.attach_vix(t))
    return frame(t, paths, H, ROUND2_REFS + models.ROUND2)


def _event_effects(H: int) -> dict:
    """How much larger the remaining move has been per scheduled event, from one fit on all finished weeks."""
    t, _ = prepare(load_bars(), H)
    t = events.attach(t[t["rv_rem"].notna()])
    X = np.column_stack([np.ones(len(t)), np.log(np.clip(t["atr14"].to_numpy(dtype=float), 1e-7, None)),
                         t[models.EVENTS].to_numpy(dtype=float)])
    beta = np.linalg.lstsq(X, models._size_target(t), rcond=None)[0]
    out = {k: round(float(np.exp(b) - 1) * 100, 1) for k, b in zip(events.KINDS, beta[2:])}
    out["weeks_with"] = {k: int((t[c] > 0).sum()) for k, c in zip(events.KINDS, models.EVENTS)}
    out["weeks"] = int(len(t))
    return out


def round2_test() -> dict | None:
    """Second round: scheduled events, stock-market volatility, and a model trained on the size of the move.

    Same rule as the main run, on every scored week: the best candidate
    replaces the method in use only if its score before SPLIT is at least
    MIN_GAIN lower and it is ahead in MIN_YEARS of calendar years. This
    function reports the outcome; it does not switch the live method.
    """
    if events.read() is None or implied.read_vix() is None:
        return None
    base = json.loads((OUT / "selection.json").read_text())["chosen"]
    hs = list(weeks.CHECKPOINTS.values())
    label = {v: k for k, v in weeks.CHECKPOINTS.items()}
    with ProcessPoolExecutor(len(hs)) as pool:
        s = score(pd.concat(list(pool.map(_round2_one, hs)), ignore_index=True))
    rule = select(s, baselines=[base], candidates=models.ROUND2)
    keep = ["week", "H", "method", "price", "close", "y", "med", "period", "wis"] + [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
    s[keep].to_parquet(OUT / "round2_forecasts.parquet", index=False)
    detail = {}
    for per in ("selection", "holdout"):
        d = s[s.period == per]
        wis = d.groupby(["method", "H"])["wis"].mean().unstack()
        rel = (wis / wis.loc["last_price"]).mean(axis=1)
        yr = d.assign(year=d["week"].dt.year).groupby(["method", "year", "H"])["wis"].mean().unstack()
        for m in ["har"] + models.ROUND2:
            ahead = (yr.loc[m] / yr.loc[base]).mean(axis=1) < 1
            detail.setdefault(m, {})[per] = {"gain": round(float(1 - rel[m] / rel[base]), 4),
                                             "years_ahead": int(ahead.sum()), "years": int(len(ahead))}
    ev = events.read()
    out = {"compared_with": base, "candidates": models.ROUND2, "rule": rule,
           "calendar": {k: {"dates": int((ev.kind == k).sum()), "first": str(ev.loc[ev.kind == k, "when"].min().date()),
                            "last": str(ev.loc[ev.kind == k, "when"].max().date())} for k in events.KINDS},
           "scored": {"first": str(s["week"].min().date()), "last": str(s["week"].max().date()),
                      "forecasts": int((s.method == base).sum()),
                      "before_split": int(((s.method == base) & (s.period == "selection")).sum())},
           "methods": {}, "candidates_detail": detail, "vs_method_in_use_by_checkpoint": {},
           "event_effects_pct": {label[h]: _event_effects(h) for h in hs}}
    for per in ("selection", "holdout"):
        d = s[s.period == per]
        wis = d.groupby(["method", "H"])["wis"].mean().unstack()
        rel = wis / wis.loc["last_price"]
        for m, g in d.groupby("method"):
            out["methods"].setdefault(m, {})[per] = dict(score_vs_last_price=round(float(rel.loc[m].mean()), 4), **_cover(g))
            out["vs_method_in_use_by_checkpoint"].setdefault(m, {})[per] = {
                label[h]: round(float(wis.loc[m, h] / wis.loc[base, h]), 4) for h in hs}
    (OUT / "round2_test.json").write_text(json.dumps(out, indent=2))
    return out


def _near_one(H: int) -> pd.DataFrame:
    t, paths = prepare(load_bars(), H)
    return frame(t, paths, H, NEAR_METHODS)


def near_close_test() -> dict:
    """The last hours before the close: are the ranges too narrow, and does calibrating on recent years repair it?"""
    with ProcessPoolExecutor(len(NEAR_HOURS)) as pool:
        s = score(pd.concat(list(pool.map(_near_one, NEAR_HOURS)), ignore_index=True))
    out = {"hours_before_close": list(NEAR_HOURS), "rows": []}
    for (H, m, per), g in s[s.method != "last_price"].groupby(["H", "method", "period"]):
        out["rows"].append({"hours": int(H), "method": m, "period": per, "score": round(float(g["wis"].mean()), 4),
                            "median_move_pct": round(float(g["y"].abs().median() * 100), 3), **_cover(g)})
    (OUT / "near_close_test.json").write_text(json.dumps(out, indent=2))
    return out


# ------------------------------------------------------ fixed-band probability

def band_frame(t: pd.DataFrame, H: int, method: str, next_week: bool, window: int | None = None) -> pd.DataFrame:
    """Walk-forward probability of closing within each fixed band, and whether it happened."""
    if next_week:
        y, scale, known = t["y2"].to_numpy(), models.next_scale(t, H, method), known_next(t)
    else:
        y, scale, known = t["y"].to_numpy(), models.plain_scale(t, H, method), np.arange(len(t))
    p = models.band_probability(y, scale, known, window=window)
    parts = []
    for j, b in enumerate(models.BANDS):
        inside = (y >= np.log(1 - b)) & (y <= np.log(1 + b))
        parts.append(pd.DataFrame({"week": t.index, "H": H, "next_week": next_week, "band": b, "p": p[:, j],
                                   "hit": np.where(np.isfinite(y), inside, np.nan)}))
    return pd.concat(parts, ignore_index=True)


def band_test(method: str | None = None) -> dict:
    """Are the fixed-band probabilities right? Compare what was stated with what happened."""
    method = method or in_use()
    bars = load_bars()
    parts = []
    for cp, H in NEXT_CHECKPOINTS.items():
        t = weeks.checkpoint_table(bars, H)[0]
        if H:
            own = with_inputs(t[t["eligible"]], method)
            parts.append(band_frame(own, H, method, False).assign(checkpoint=cp))
        nxt = with_inputs(t[t["full_week"] & (t["known_share"] >= 0.8) & t["ok2"]], method)
        parts.append(band_frame(nxt, H, method, True).assign(checkpoint=cp))
    f = pd.concat(parts, ignore_index=True).dropna(subset=["p", "hit"])
    f["hit"] = f["hit"].astype(bool)
    f.to_parquet(OUT / "band_forecasts.parquet", index=False)

    def line(g):
        return {"forecasts": int(len(g)), "stated": round(float(g["p"].mean() * 100), 1),
                "happened": round(float(g["hit"].mean() * 100), 1)}

    out = {"method": method, "bands": list(models.BANDS),
           "scored": {"first": str(f["week"].min().date()), "last": str(f["week"].max().date())},
           "all": line(f), "since_2018": line(f[f["week"] >= SPLIT]), "by_stated_probability": [], "by_band": []}
    edges = np.arange(0, 1.01, 0.1)
    which = np.clip(np.digitize(f["p"], edges) - 1, 0, 9)
    for k in range(10):
        g = f[which == k]
        if len(g):
            out["by_stated_probability"].append(dict(bracket=f"{int(edges[k] * 100)}-{int(edges[k + 1] * 100)}%", **line(g),
                                                     since_2018=line(g[g["week"] >= SPLIT]) if (g["week"] >= SPLIT).any() else None))
    for (nw, b), g in f.groupby(["next_week", "band"]):
        out["by_band"].append(dict(close="next week" if nw else "this week", band_pct=round(b * 100, 2), **line(g)))
    (OUT / "band_test.json").write_text(json.dumps(out, indent=2))
    return out


def load_bars(hourly: pd.DataFrame | None = None) -> weeks.Bars:
    """Completed hourly bars, with the 5-minute measure attached when it has been built."""
    hourly = data.read_hourly() if hourly is None else hourly
    rv5 = pd.read_parquet(fine.FILE)["rv5"] if fine.FILE.exists() else None
    return weeks.Bars(hourly[hourly["complete"]], rv5)


def fine_end(bars: weeks.Bars):
    """Last hour covered by the 5-minute series, or None."""
    if bars.rv5 is None or not np.isfinite(bars.rv5).any():
        return None
    return bars.time[np.flatnonzero(np.isfinite(bars.rv5))[-1]]


def _one(H: int) -> pd.DataFrame:
    bars = load_bars()
    end = fine_end(bars)
    whole = end is not None and end > bars.time[-1] - pd.Timedelta(days=14)
    # The 5-minute candidate competes only if its data runs to the present.
    names = [n for n in BASELINES + CANDIDATES if n != "har_5min" or whole]
    return forecasts(bars, H, names)


def _fine_one(H: int) -> pd.DataFrame:
    bars = load_bars()
    t, paths = prepare(bars, H)
    keep = (t.index <= fine_end(bars).tz_localize(None) - pd.Timedelta(days=7)).tolist()
    return frame(t[keep], paths[keep], H, ["last_price", "atr_14d", "har", "har_5min"])


def fine_test() -> dict | None:
    """Side test on the years the 5-minute series covers: does finer data help?"""
    bars = load_bars()
    end = fine_end(bars)
    if end is None:
        return None
    hs = list(weeks.CHECKPOINTS.values())
    with ProcessPoolExecutor(len(hs)) as pool:
        s = score(pd.concat(list(pool.map(_fine_one, hs)), ignore_index=True))
    wis = s.groupby(["method", "H"])["wis"].mean().unstack()
    rel = (wis / wis.loc["last_price"]).mean(axis=1)
    cov = s.groupby("method")[["hit50", "hit70", "hit80", "hit90"]].mean() * 100
    out = {"five_minute_data": {"first": str(bars.time[np.flatnonzero(np.isfinite(bars.rv5))[0]].date()),
                                "last": str(end.date())},
           "scored": {"first": str(s["week"].min().date()), "last": str(s["week"].max().date()),
                      "forecasts": int((s.method == "har").sum())},
           "score_vs_last_price": {k: round(float(v), 4) for k, v in rel.items()},
           "coverage": {m: {c[3:]: round(float(v), 1) for c, v in cov.loc[m].items()} for m in cov.index}}
    (OUT / "fine_test.json").write_text(json.dumps(out, indent=2))
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    hs = list(weeks.CHECKPOINTS.values())
    with ProcessPoolExecutor(len(hs)) as pool:
        f = pd.concat(list(pool.map(_one, hs)), ignore_index=True)
    label = {v: k for k, v in weeks.CHECKPOINTS.items()}
    f["checkpoint"] = f["H"].map(label)
    f.to_parquet(OUT / "backtest_all_methods.parquet", index=False)

    s = score(f)
    sel = select(s)
    sel["scored_weeks"] = {"first": str(s["week"].min().date()), "last": str(s["week"].max().date()),
                           "per_checkpoint": {label[h]: int((s[(s.H == h) & (s.method == "last_price")]).shape[0]) for h in hs}}
    (OUT / "selection.json").write_text(json.dumps(sel, indent=2))

    parts = [table(s, ["method", "checkpoint"]).assign(period="all", regime="all"),
             table(s, ["method", "checkpoint", "period"]).assign(regime="all"),
             table(s, ["method", "period"]).assign(checkpoint="pooled", regime="all"),
             table(s, ["method"]).assign(checkpoint="pooled", period="all", regime="all")]
    big = s["week_ret"].abs() >= s.loc[s.method == "last_price", "week_ret"].abs().quantile(0.9)
    regimes = {"high volatility": s["vol_high"], "low volatility": ~s["vol_high"], "rising trend": s["bull"],
               "falling trend": ~s["bull"], "correction (10%+ below 1y high)": s["correction"],
               "largest 10% of weekly moves": big}
    for name, mask in regimes.items():
        parts.append(table(s[mask], ["method", "checkpoint"]).assign(period="all", regime=name))
        parts.append(table(s[mask], ["method"]).assign(checkpoint="pooled", period="all", regime=name))
    summary = pd.concat(parts, ignore_index=True)
    summary.to_csv(OUT / "backtest_summary.csv", index=False)

    led = s[s["method"] == sel["chosen"]].copy()
    cols = {"week": led["week"].dt.date, "checkpoint": led["checkpoint"], "data_cutoff_utc": led["cut_utc"],
            "price_at_cutoff": led["price"].round(2)}
    for L in LEVELS:
        k = int(L * 100)
        cols[f"low{k}"] = (led["price"] * np.exp(led[f"lo{k}"])).round(2)
        cols[f"high{k}"] = (led["price"] * np.exp(led[f"hi{k}"])).round(2)
    cols["actual_close"] = led["close"].round(2)
    for L in LEVELS:
        cols[f"inside{int(L * 100)}"] = led[f"hit{int(L * 100)}"]
    pd.DataFrame(cols).sort_values(["week", "data_cutoff_utc"]).to_csv(OUT / "backtest_ledger.csv", index=False)

    ft = fine_test()
    if ft:
        print("5-minute side test:", json.dumps(ft, indent=2))
    print(json.dumps(sel, indent=2))
    show = summary[(summary.regime == "all") & (summary.checkpoint == "pooled")]
    pd.set_option("display.width", 250)
    print(show[["method", "period", "weeks", "wis", "cover50", "cover70", "cover80", "cover90",
                "width70", "width90"]].round(2).sort_values(["period", "wis"]).to_string(index=False))


if __name__ == "__main__":
    import sys
    if "--fine-only" in sys.argv:
        print(json.dumps(fine_test(), indent=2))
    elif "--implied-only" in sys.argv:
        print(json.dumps(implied_test(), indent=2))
    elif "--round2-only" in sys.argv:
        print(json.dumps(round2_test(), indent=2))
    elif "--near-only" in sys.argv:
        print(json.dumps(near_close_test(), indent=2))
    elif "--next-only" in sys.argv:
        print(json.dumps(next_test(), indent=2))
        print(json.dumps(band_test(), indent=2))
    else:
        main()
        print("implied volatility:", json.dumps(implied_test(), indent=2))
        print("next week:", json.dumps(next_test(), indent=2))
        print("fixed bands:", json.dumps(band_test(), indent=2))
        print("second round:", json.dumps(round2_test(), indent=2))
        print("final hours:", json.dumps(near_close_test(), indent=2))
