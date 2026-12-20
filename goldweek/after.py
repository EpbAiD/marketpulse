"""Fourth round: what happens to the weekly close after an incident.

Two parts.

1. A measurement (`incident_study`). For every scheduled US release (jobs
   report, inflation report, Fed decision) and every sudden large hourly move
   since 2004: the gap from the price at the end of that hour to the week's
   close, set against ordinary hours at the same time of the week, and whether
   the first reaction carried on to the close.

2. A test (`test`). The earlier rounds gave the methods the events still to
   come. Here they are given the events already released this week, under the
   same rule as before: four gold-only methods (models.AFTER) and the
   many-market size model with the same inputs (`pool_size_after`).

Run:  python -m goldweek.after
"""
from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd

from . import backtest, data, events, implied, models, pooled, weeks
from .models import LEVELS, T0

OUT = backtest.OUT
HS = list(weeks.CHECKPOINTS.values())
REFS = ["last_price", "atr_14d", "har"]
POOLED = ["pool_size", "pool_size_after"]
PAIRS = {"atr_after": "atr_14d", "atr_events_after": "atr_14d", "har_after": "har",
         "har_events_after": "har", "pool_size_after": "pool_size"}
DESCRIBE = {"pool_size_after": "Size model trained on all markets, with the events already released this week as added inputs"}
SHOCK = 3.0            # an hour is a sudden large move when it is this many times the usual hourly move
USUAL_HOURS = 480      # trading hours (about 20 sessions) that set the usual hourly move
FIRST = "2004-01-01"
HALF = "2015-01-01"
NAMES = {"jobs": "US jobs report", "cpi": "US inflation report", "fed": "Fed decision",
         "shock": "Sudden large move, no scheduled release"}


# ------------------------------------------------------------- the measurement

def incident_hours(hourly: pd.DataFrame, ev: pd.DataFrame) -> pd.DataFrame:
    """One row per completed hour: its own move, the usual move before it, and the gap from its end to the week's close.

    `usual` uses only hours before the row. `gap` and `left` look ahead to the
    week's close on purpose: they are the outcome being measured.
    """
    b = hourly[hourly["complete"]].copy() if "complete" in hourly else hourly.copy()
    ny = b.index.tz_convert(weeks.NY)
    b["wd"], b["hr"] = ny.weekday, ny.hour
    b["wk"] = (ny + pd.Timedelta(hours=7)).tz_localize(None).to_period("W-SUN").astype(str)
    b["r"] = np.log(b["close"] / b["open"])
    b["week_close"] = b.groupby("wk")["close"].transform("last")
    b["left"] = b.groupby("wk").cumcount(ascending=False)
    b["gap"] = np.log(b["week_close"] / b["close"])
    step = np.log(b["close"] / b["close"].shift(1))
    b["usual"] = np.sqrt((step ** 2).rolling(USUAL_HOURS).mean()).shift(1)
    b["z"] = b["gap"] / (b["usual"] * np.sqrt(b["left"].clip(lower=1)))
    b["kind"] = ""
    hour = ev["when"].dt.floor("h")
    for k in events.KINDS:
        b.loc[b.index.isin(hour[ev["kind"] == k]), "kind"] = k
    b["shock"] = b["r"].abs() > SHOCK * b["usual"]
    # Keep weeks that ran to their close: last hour on Friday afternoon, or Thursday afternoon when Friday is shut.
    last = b.groupby("wk").tail(1)
    friday = last.index.tz_convert(weeks.NY).tz_localize(None).normalize() + pd.to_timedelta(4 - last["wd"].to_numpy(), unit="D")
    whole = (last["hr"].to_numpy() >= 13) & ((last["wd"].to_numpy() == 4) |
                                             ((last["wd"].to_numpy() == 3) & np.array([weeks.friday_shut(f) for f in friday])))
    return b[b["wk"].isin(last["wk"][whole])]


def _wq(x: np.ndarray, w: np.ndarray, q: float) -> float:
    o = np.argsort(x)
    c = np.cumsum(w[o]) / w.sum()
    return float(x[o][min(np.searchsorted(c, q), len(x) - 1)])


def _incident_row(ev: pd.DataFrame, plain: pd.DataFrame) -> dict:
    """Incident hours next to ordinary hours, the ordinary ones weighted to the same mix of weekday and hour."""
    cell_e, cell_c = ev.groupby(["wd", "hr"]).size(), plain.groupby(["wd", "hr"]).size()
    w = np.array([cell_e.get(c, 0) / cell_c.get(c, 1) for c in zip(plain["wd"], plain["hr"])], dtype=float)
    keep = w > 0
    cz, cg, w = plain["z"].to_numpy()[keep], plain["gap"].abs().to_numpy()[keep] * 100, w[keep]
    g, r, z = ev["gap"].to_numpy(), ev["r"].to_numpy(), ev["z"].to_numpy()
    ok = (g != 0) & (r != 0)
    spread, usual = float(np.sqrt(np.mean(z ** 2))), float(np.sqrt(np.sum(w * cz ** 2) / w.sum()))
    return {"cases": int(len(ev)), "weeks": int(ev["wk"].nunique()), "hours_left_median": float(np.median(ev["left"])),
            "reaction_median_pct": round(float(np.median(np.abs(r))) * 100, 2),
            "gap_median_pct": round(float(np.median(np.abs(g))) * 100, 2),
            "gap_70_pct": round(float(np.quantile(np.abs(g), 0.7)) * 100, 2),
            "gap_90_pct": round(float(np.quantile(np.abs(g), 0.9)) * 100, 2),
            "ordinary_gap_median_pct": round(_wq(cg, w, 0.5), 2), "ordinary_gap_90_pct": round(_wq(cg, w, 0.9), 2),
            "wider_than_ordinary_pct": round((spread / usual - 1) * 100, 1),
            "carried_on_pct": round(float(np.mean(np.sign(g[ok]) == np.sign(r[ok]))) * 100, 1),
            "undone_by_close_pct": round(float(np.mean(np.sign(r[ok] + g[ok]) != np.sign(r[ok]))) * 100, 1),
            "ordinary_hours": int(keep.sum())}


def incident_study(hourly: pd.DataFrame | None = None, ev: pd.DataFrame | None = None) -> dict:
    b = incident_hours(data.read_hourly() if hourly is None else hourly, events.read() if ev is None else ev)
    b = b[(b["left"] >= 2) & b["usual"].notna() & (b.index >= FIRST)]
    plain = b[(b["kind"] == "") & ~b["shock"]]
    early = b.index < HALF
    out = {"first": FIRST, "last": str(b.index.max().date()), "shock_threshold": SHOCK, "kinds": {}}
    for k, name in NAMES.items():
        m = (b["shock"] & (b["kind"] == "")) if k == "shock" else (b["kind"] == k)
        out["kinds"][k] = {"name": name, **_incident_row(b[m], plain),
                           "first_half": _incident_row(b[m & early], plain[plain.index < HALF]),
                           "second_half": _incident_row(b[m & ~early], plain[plain.index >= HALF])}
    return out


# -------------------------------------------------------------------- the test

def _gold_one(H: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    t, paths = backtest.prepare(backtest.load_bars(), H)
    t = events.attach_past(events.attach(t))
    f = backtest.frame(t, paths, H, REFS + models.AFTER)
    flags = t[models.PAST].astype(int).assign(H=H).rename_axis("week").reset_index()
    return f, flags


def _after_effects(H: int) -> dict:
    """How much larger the remaining move has been after each kind of event, from one fit on all finished weeks."""
    t, _ = backtest.prepare(backtest.load_bars(), H)
    t = events.attach_past(t[t["rv_rem"].notna()])
    cols = [c for c in models.PAST if (t[c] > 0).sum() >= models.MIN_SEEN]
    X = np.column_stack([np.ones(len(t)), np.log(np.clip(t["atr14"].to_numpy(dtype=float), 1e-7, None)),
                         *[(t[c] > 0).to_numpy(dtype=float) for c in cols]])
    beta = np.linalg.lstsq(X, models._size_target(t), rcond=None)[0]
    return {c.replace("past_", ""): {"larger_pct": round(float(np.exp(b) - 1) * 100, 1), "weeks": int((t[c] > 0).sum())}
            for c, b in zip(cols, beta[2:])}


def pooled_after() -> pd.DataFrame | None:
    """The many-market size model with and without the released-events inputs, refitted once a year on earlier weeks."""
    import lightgbm as lgb
    if not pooled.ROWS.exists():
        return None
    rows = pd.read_parquet(pooled.ROWS)
    rows["week"] = pd.to_datetime(rows["week"])
    plain = pooled._features(rows, sig=False)
    key = rows[["week", "H"]].drop_duplicates().reset_index(drop=True)
    close = pd.DatetimeIndex([weeks.week_close_utc(w) for w in key["week"]])
    c = events.counts(close - pd.Timedelta(days=6), close - pd.to_timedelta(key["H"].to_numpy(), unit="h"))
    rows = rows.merge(key.assign(**{col: c[:, j].astype("float32") for j, col in enumerate(models.PAST)}), on=["week", "H"])
    gw = np.sort(rows.loc[rows["sym"] == pooled.GOLD, "week"].unique())
    big = dict(n_estimators=300, learning_rate=0.05, min_child_samples=200, num_leaves=15, subsample=0.8, subsample_freq=1,
               colsample_bytree=0.7, reg_lambda=5.0, verbose=-1, n_jobs=pooled.N_JOBS, random_state=0)
    preds = []
    for a in range(T0, len(gw), pooled.REFIT_WEEKS):
        nxt = gw[a + pooled.REFIT_WEEKS] if a + pooled.REFIT_WEEKS < len(gw) else gw[-1] + np.timedelta64(7, "D")
        train = rows[(rows["week"] < gw[a]) & rows["z"].notna()]
        test_rows = rows[(rows["sym"] == pooled.GOLD) & (rows["week"] >= gw[a]) & (rows["week"] < nxt)]
        p = test_rows[["week", "H"]].copy()
        for name, cols in (("pool_size", plain), ("pool_size_after", plain + models.PAST)):
            m = lgb.LGBMRegressor(**big)
            m.fit(train[cols].to_numpy(), train["size"].to_numpy())
            p[name] = m.predict(test_rows[cols].to_numpy())
        preds.append(p)
    return pd.concat(preds, ignore_index=True)


def frames() -> tuple[pd.DataFrame, pd.DataFrame, bool]:
    parts = [_gold_one(H) for H in HS]
    out, flags = [p[0] for p in parts], pd.concat([p[1] for p in parts], ignore_index=True)
    pred = pooled_after()
    if pred is not None:
        bars = backtest.load_bars()
        lohi = [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
        for H, (f, _) in zip(HS, parts):
            t, _ = backtest.prepare(bars, H)
            common = f[f["method"] == "last_price"].drop(columns=["method", "med"] + lohi).reset_index(drop=True)
            p = pred[pred["H"] == H].set_index("week").reindex(t.index)
            ref = np.clip(t["rv_20d"].to_numpy(dtype=float), 1e-7, None) * np.sqrt(models.nominal_hours(H))
            y, zero = t["y"].to_numpy(dtype=float), np.zeros(len(t))
            for name in POOLED:
                med, rng = models._nest(*models.residual_ranges(y, zero, ref * np.exp(p[name].fillna(0.0).to_numpy())))
                d = common.copy()
                d["method"], d["med"] = name, med
                for j, L in enumerate(LEVELS):
                    d[f"lo{int(L * 100)}"], d[f"hi{int(L * 100)}"] = rng[:, j, 0], rng[:, j, 1]
                out.append(d)
    return pd.concat(out, ignore_index=True), flags, pred is not None


def _group(g: pd.DataFrame, base: pd.DataFrame) -> dict:
    b = base.reindex(g.index)
    return {"forecasts": int(len(g)), "cover70": round(float(g["hit70"].mean()) * 100, 1),
            "cover90": round(float(g["hit90"].mean()) * 100, 1), "width70": round(float(g["width70"].mean()), 2),
            "score_vs_in_use": round(float(g["wis"].mean() / b["wis"].mean()), 3)}


def test() -> dict:
    f, flags, has_pool = frames()
    s = backtest.score(f).merge(flags, on=["week", "H"], how="left")
    cands = models.AFTER + (["pool_size_after"] if has_pool else [])
    base = json.loads((OUT / "selection.json").read_text())["chosen"]
    rule = backtest.select(s, baselines=[base], candidates=cands)
    keep = ["week", "H", "method", "price", "close", "y", "med", "period", "wis"] + \
           [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
    new = s[s["method"].isin(cands)]
    new[keep].to_parquet(OUT / "after_forecasts.parquet", index=False)

    label = {v: k for k, v in weeks.CHECKPOINTS.items()}
    out = {"compared_with": base, "candidates": cands, "rule": rule, "min_seen": models.MIN_SEEN,
           "scored": {"first": str(s["week"].min().date()), "last": str(s["week"].max().date()),
                      "forecasts": int((s["method"] == base).sum())},
           "incidents": incident_study(), "size_after_event_pct": {label[h]: _after_effects(h) for h in HS},
           "methods": {}, "detail": {}, "added_by_the_new_inputs": {}, "after_event": {}}
    for per in ("selection", "holdout"):
        d = s[s["period"] == per]
        wis = d.groupby(["method", "H"])["wis"].mean().unstack()
        rel = (wis / wis.loc["last_price"]).mean(axis=1)
        yr = d.assign(year=d["week"].dt.year).groupby(["method", "year", "H"])["wis"].mean().unstack()
        for m, g in d.groupby("method"):
            out["methods"].setdefault(m, {})[per] = dict(score_vs_last_price=round(float(rel[m]), 4), **backtest._cover(g))
        for m in ["har"] + cands + (["pool_size"] if has_pool else []):
            ahead = (yr.loc[m] / yr.loc[base]).mean(axis=1) < 1
            out["detail"].setdefault(m, {})[per] = {"gain": round(float(1 - rel[m] / rel[base]), 4),
                                                    "years_ahead": int(ahead.sum()), "years": int(len(ahead))}
        for m in cands:                                   # each new method against the same method without the inputs
            ahead = (yr.loc[m] / yr.loc[PAIRS[m]]).mean(axis=1) < 1
            out["added_by_the_new_inputs"].setdefault(m, {})[per] = {
                "against": PAIRS[m], "gain": round(float(1 - rel[m] / rel[PAIRS[m]]), 4),
                "years_ahead": int(ahead.sum()), "years": int(len(ahead))}
    # Forecasts made after an event of each kind had been released that week, against all the others.
    idx = s.set_index(["week", "H"])
    b = idx[idx["method"] == base]
    for k in events.KINDS:
        passed = b[f"past_{k}"] > 0
        out["after_event"][k] = {"by_checkpoint": {label[h]: int((passed & (b.index.get_level_values("H") == h)).sum()) for h in HS}}
        for m in [base, "har"] + cands + (["pool_size"] if has_pool else []):
            g = idx[idx["method"] == m]
            r = {"after": _group(g[passed.reindex(g.index).to_numpy()], b), "other": _group(g[~passed.reindex(g.index).to_numpy()], b)}
            late = g.index.get_level_values("week") >= backtest.SPLIT
            r["after_since_2018"] = _group(g[passed.reindex(g.index).to_numpy() & late], b)
            out["after_event"][k][m] = r
    (OUT / "after_test.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    t0 = time.time()
    res = test()
    show = {k: res[k] for k in ("scored", "size_after_event_pct", "detail", "added_by_the_new_inputs")}
    show["rule"] = {k: v for k, v in res["rule"].items() if k not in ("score_vs_last_price", "coverage_admissible", "rule")}
    show["after_fed"] = res["after_event"]["fed"]
    show["incidents"] = {k: {a: b for a, b in v.items() if a not in ("first_half", "second_half")}
                         for k, v in res["incidents"]["kinds"].items()}
    print(json.dumps(show, indent=1))
    print(f"{time.time() - t0:.0f}s")
