"""Pooled models: trained on many markets, tuned on gold, tested on gold alone.

Run:  python -m goldweek.pooled            build the rows, fit walk-forward, score (resumes from saved steps)
      python -m goldweek.pooled --rebuild  start again from the price files

Why. Gold alone gives about 1,100 finished weeks. A flexible model cannot
learn much from that few examples, whatever the inputs. The same feed carries
some fifty other liquid markets (markets.py); a week in the euro or in oil is
a different market but the same kind of object, so a model can learn from all
of them how a week's remaining move depends on its state, and then be tuned
to gold. How much model the data can carry decides the size of each model:
the pooled fits are moderate, the gold-only tuning steps are very small.

Three changes of representation are tested, each named before the run.

1. Many markets instead of one (`pool_size`, tuned on gold as `pool_size_tuned`).
   A boosted model for the size of the remaining move.
2. The outcome as a ladder of yes/no questions (`pool_ladder`, `pool_ladder_tuned`).
   One classifier answers "will the move, in units of its usual size, end
   above k?" for a ladder of k. The answers form a whole distribution, so the
   range may be lopsided or heavy-tailed in one week and not in another, and
   its middle may sit away from the latest price if the data support that.
3. The week's path as a signature (`pool_ladder_sig`, `pool_size_sig`). The
   signature is a fixed-length summary of a path that keeps the order in
   which moves happened. Here the path has three channels: time, the
   market's own price, and the dollar against the major currencies, so it
   can record which of the two moved first.
4. The market's state next to every other market's (`pool_size_world`). At
   the same checkpoint of the same week, how unsettled the other markets are
   compared with their own usual: an input that exists only because many
   markets are on hand.

No look-ahead. A forecast for a gold week is made by a model fitted only on
weeks, in every market, that ended before that gold week began. The ranges
are then calibrated on gold's own past misses, as for every other method.
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from scipy.stats import norm

from . import backtest, events, implied, markets, models, weeks
from .models import LEVELS, QS, T0

OUT = backtest.OUT
ROWS = markets.DIR / "pooled_rows.parquet"
STEPS = markets.DIR / "pooled_steps"
GOLD = "XAUUSD"
HS = list(weeks.CHECKPOINTS.values())
REFS = ["last_price", "atr_14d", "har"]
SIZES = ["pool_size", "pool_size_tuned", "pool_size_sig", "pool_size_world"]
CANDIDATES = SIZES + ["pool_ladder", "pool_ladder_tuned", "pool_ladder_sig"]
WORLD = {"world_rv_1d": "ln_rv_1d", "world_rv_5d": "ln_rv_5d", "world_rv_week": "ln_rv_week", "world_move": "absmove_w"}
WORLD_MIN = 20            # other markets needed at a checkpoint before their average is used
LADDERS = ["pool_ladder", "pool_ladder_tuned", "pool_ladder_sig"]
DESCRIBE = {
    "pool_size": "Boosted model for the size of the move, trained on all markets",
    "pool_size_tuned": "The same, then tuned on gold's own weeks",
    "pool_size_sig": "Size model trained on all markets, with the path signature (own price and the dollar) as added inputs",
    "pool_size_world": "Size model trained on all markets, with the state of the other markets that week as added inputs",
    "pool_ladder": "Ladder of yes/no questions (a whole distribution), trained on all markets",
    "pool_ladder_tuned": "The same, then tuned on gold's own weeks",
    "pool_ladder_sig": "Ladder trained on all markets, with the path signature (own price and the dollar) as added inputs",
}
REFIT_WEEKS = 52
GRID = np.array([-3.0, -2.0, -1.5, -1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0, 1.5, 2.0, 3.0])
PER_ROW = 4               # ladder steps drawn for each training row at each fit
N_JOBS = max(1, (os.cpu_count() or 2) - 1)
META = ["sym", "week", "H", "y", "ref", "z", "size"]
HOURLY = {"atr14": np.sqrt(24.0), "wvol26": np.sqrt(115.0), "wvol52": np.sqrt(115.0)}


# ------------------------------------------------------------------ signature

def signature3(path: np.ndarray) -> np.ndarray:
    """Signature of each path up to the third level.

    `path` has shape (rows, points, channels) and starts from zero. The
    result lists, for each row, the total move in every channel, then every
    ordered pair of channels, then every ordered triple: sums over the path
    that depend on the order in which the channels moved.
    """
    n, _, d = path.shape
    inc = np.diff(np.concatenate([np.zeros((n, 1, d)), path], axis=1), axis=1)
    s1, s2, s3 = np.zeros((n, d)), np.zeros((n, d, d)), np.zeros((n, d, d, d))
    for k in range(inc.shape[1]):
        a = inc[:, k, :]
        aa = a[:, :, None] * a[:, None, :]
        s3 += (s2[:, :, :, None] * a[:, None, None, :] + s1[:, :, None, None] * aa[:, None, :, :] / 2
               + aa[:, :, :, None] * a[:, None, None, :] / 6)
        s2 += s1[:, :, None] * a[:, None, :] + aa / 2
        s1 += a
    return np.concatenate([s1, s2.reshape(n, -1), s3.reshape(n, -1)], axis=1)


SIG = [f"sig_{i}" for i in range(3 + 9 + 27)]


# ----------------------------------------------------------------------- rows

def dollar_factor() -> pd.DataFrame | None:
    """Hourly bars of a synthetic market: the dollar against the major currencies, each pair in units of its own volatility."""
    parts = []
    for sym, sign in markets.DOLLAR.items():
        f = markets.DIR / f"{sym}.parquet"
        if not f.exists():
            continue
        r = np.log(pd.read_parquet(f, columns=["close"])["close"]).diff()
        vol = r.rolling(460, min_periods=200).std().shift(1)
        parts.append((sign * r / vol).rename(sym))
    if len(parts) < 3:
        return None
    R = pd.concat(parts, axis=1)
    f = R.mean(axis=1, skipna=True)[R.notna().sum(axis=1) >= 3].dropna()
    price = np.exp((f * 0.001).cumsum())
    prev = price.shift(1).fillna(price.iloc[0])
    return pd.DataFrame({"open": prev, "high": np.maximum(prev, price), "low": np.minimum(prev, price),
                         "close": price, "spread_close": 0.0, "complete": True})


def _factor_file(H: int):
    return markets.DIR / f"dollar_factor_{H}.npz"


def build_factor() -> bool:
    f = dollar_factor()
    if f is None:
        return False
    bars = weeks.Bars(f)
    for H in HS:
        t, paths = weeks.checkpoint_table(bars, H)
        np.savez(_factor_file(H), weeks=t.index.values.astype("datetime64[ns]").astype("int64"),
                 paths=paths / t["wscale"].to_numpy()[:, None])
    return True


def _rows(job) -> pd.DataFrame | None:
    """Inputs and outcomes for one market at one checkpoint, one row per finished week."""
    sym, H = job
    try:
        if sym == GOLD:
            t, paths = backtest.prepare(backtest.load_bars(), H)
        else:
            t, paths = weeks.checkpoint_table(markets.bars(sym), H)
            keep = t["eligible"].to_numpy()
            t, paths = t[keep], paths[keep]
        if len(t) < 60:
            return None
        D = weeks.design(t, normalised=True)
        base = np.clip(t["rv_20d"].to_numpy(dtype=float), 1e-7, None)
        for col in ("rv_1d", "rv_5d", "rv_60d", "rv_week", "atr14", "wvol26", "wvol52"):
            D["ln_" + col] = np.log(np.clip(t[col].to_numpy(dtype=float), 1e-7, None) / HOURLY.get(col, 1.0) / base)
        t2 = events.attach(implied.attach_vix(t))
        for col in models.EVENTS:
            D[col] = t2[col].to_numpy(dtype=float)
        D["ln_vix"] = np.log(t2["vix"].to_numpy(dtype=float))
        D["days_left"] = H / 24

        c = weeks.SLOTS - H
        own = np.nan_to_num(paths[:, :c] / t["wscale"].to_numpy()[:, None])
        fac = np.zeros_like(own)
        if _factor_file(H).exists():
            z = np.load(_factor_file(H))
            pos = pd.Index(z["weeks"].astype("datetime64[ns]")).get_indexer(t.index.values.astype("datetime64[ns]"))
            got = pos >= 0
            fac[got] = np.nan_to_num(z["paths"][pos[got], :c])
        clock = np.broadcast_to(np.arange(1, c + 1) / weeks.SLOTS, own.shape)
        sig = signature3(np.stack([clock, own, fac], axis=2))
        D = pd.concat([D, pd.DataFrame(sig, index=D.index, columns=SIG)], axis=1)

        D = D.replace([np.inf, -np.inf], np.nan).astype("float32")
        ref = base * np.sqrt(models.nominal_hours(H))
        y = t["y"].to_numpy(dtype=float)
        D["sym"], D["week"], D["H"] = sym, t.index.values, H
        D["y"], D["ref"], D["z"] = y, ref, y / ref
        D["size"] = np.clip(0.5 * np.log(np.clip(t["rv_rem"].to_numpy(dtype=float), 1e-12, None)) - np.log(ref), -3, 3)
        return D.reset_index(drop=True)
    except Exception as e:                                   # a market with odd hours or too little history
        print(f"{sym} H={H}: left out ({type(e).__name__}: {e})", flush=True)
        return None


def build_rows() -> pd.DataFrame:
    build_factor()
    syms = [GOLD] + markets.available()
    jobs = [(s, H) for s in syms for H in HS]
    with ProcessPoolExecutor(min(8, N_JOBS)) as pool:
        parts = [p for p in pool.map(_rows, jobs) if p is not None]
    rows = pd.concat(parts, ignore_index=True)
    rows.to_parquet(ROWS, index=False)
    return rows


# --------------------------------------------------------------------- models

def _features(rows: pd.DataFrame, sig: bool = False, world: bool = False) -> list[str]:
    return [c for c in rows.columns if c not in META and (sig or not c.startswith("sig_"))
            and (world or not c.startswith("world_"))]


def add_world(rows: pd.DataFrame) -> pd.DataFrame:
    """For each row, the average state of the other markets at the same checkpoint of the same week.

    Gold is left out of the average, and so is the row's own market. With
    fewer than WORLD_MIN other markets the value is left empty.
    """
    other = rows["sym"] != GOLD
    key = [rows["week"], rows["H"]]
    n = other.astype(float).groupby(key).transform("sum")
    for name, col in WORLD.items():
        v = rows[col].astype(float)
        total = v.where(other, 0.0).fillna(0.0).groupby(key).transform("sum")
        own = np.where(other, v.fillna(0.0), 0.0)
        k = n - other.astype(float)
        rows[name] = np.where(k >= WORLD_MIN, (total - own) / np.maximum(k, 1), np.nan).astype("float32")
    return rows


def _stack(X: np.ndarray, z: np.ndarray, rng: np.random.Generator, per_row: int | None):
    """Turn each row into yes/no questions: is the standardised move above this step of the ladder?"""
    n = len(X)
    if per_row is None:                                       # every step, for small sets
        idx, thr = np.repeat(np.arange(n), len(GRID)), np.tile(GRID, n)
    else:
        idx = np.repeat(np.arange(n), per_row)
        thr = GRID[rng.integers(0, len(GRID), size=n * per_row)]
    return np.column_stack([X[idx], thr.astype(np.float32)]), (z[idx] > thr).astype(np.int8)


def ladder_quantiles(P: np.ndarray) -> np.ndarray:
    """From the probability of ending above each step of GRID to the QS quantiles, by straight lines between steps."""
    F = 1 - np.minimum.accumulate(P, axis=1)
    F = F + 1e-9 * np.arange(F.shape[1])
    return np.array([np.interp(QS, F[i], GRID) for i in range(len(F))])


def _ladder_predict(m, X: np.ndarray) -> np.ndarray:
    Xs, _ = _stack(X, np.zeros(len(X)), None, None)
    return ladder_quantiles(m.predict_proba(Xs)[:, 1].reshape(len(X), len(GRID)))


def _fit_step(rows: pd.DataFrame, cut, nxt, seed: int) -> tuple[pd.DataFrame, dict]:
    """Fit on every market's weeks before `cut`; forecast gold's weeks from `cut` up to `nxt`."""
    import lightgbm as lgb
    train = rows[(rows["week"] < cut) & rows["z"].notna()]
    gold_train = train[train["sym"] == GOLD]
    test = rows[(rows["sym"] == GOLD) & (rows["week"] >= cut) & (rows["week"] < nxt)]
    out = test[["week", "H", "ref"]].copy()
    info = {}
    rng = np.random.default_rng(seed)
    big = dict(num_leaves=15, subsample=0.8, subsample_freq=1, colsample_bytree=0.7, reg_lambda=5.0,
               verbose=-1, n_jobs=N_JOBS, random_state=0)
    small = dict(n_estimators=40, learning_rate=0.02, num_leaves=4, subsample=0.8, subsample_freq=1,
                 colsample_bytree=0.7, reg_lambda=5.0, verbose=-1, n_jobs=N_JOBS, random_state=0)

    plain = _features(rows, sig=False)
    m = lgb.LGBMRegressor(n_estimators=300, learning_rate=0.05, min_child_samples=200, **big)
    m.fit(train[plain].to_numpy(), train["size"].to_numpy())
    out["pool_size"] = m.predict(test[plain].to_numpy())
    m2 = lgb.LGBMRegressor(min_child_samples=40, **small)
    m2.fit(gold_train[plain].to_numpy(), gold_train["size"].to_numpy(), init_model=m)
    out["pool_size_tuned"] = m2.predict(test[plain].to_numpy())
    gain = m.booster_.feature_importance(importance_type="gain")
    info["pool_size"] = dict(sorted(zip(plain, (gain / gain.sum()).round(4).tolist()), key=lambda kv: -kv[1])[:15])
    for name, cols in (("pool_size_sig", _features(rows, sig=True)), ("pool_size_world", _features(rows, world=True))):
        mm = lgb.LGBMRegressor(n_estimators=300, learning_rate=0.05, min_child_samples=200, **big)
        mm.fit(train[cols].to_numpy(), train["size"].to_numpy())
        out[name] = mm.predict(test[cols].to_numpy())
        gain = mm.booster_.feature_importance(importance_type="gain")
        info[name] = dict(sorted(zip(cols, (gain / gain.sum()).round(4).tolist()), key=lambda kv: -kv[1])[:15])

    for name, use_sig in (("pool_ladder", False), ("pool_ladder_sig", True)):
        cols = _features(rows, sig=use_sig)
        mono = [0] * len(cols) + [-1]
        Xs, ys = _stack(train[cols].to_numpy(), train["z"].to_numpy(), rng, PER_ROW)
        clf = lgb.LGBMClassifier(n_estimators=250, learning_rate=0.06, min_child_samples=300,
                                 monotone_constraints=mono, **big)
        clf.fit(Xs, ys)
        Q = _ladder_predict(clf, test[cols].to_numpy())
        for j in range(len(QS)):
            out[f"{name}_q{j}"] = Q[:, j]
        gain = clf.booster_.feature_importance(importance_type="gain")
        info[name] = dict(sorted(zip(cols + ["ladder_step"], (gain / gain.sum()).round(4).tolist()),
                                 key=lambda kv: -kv[1])[:15])
        if not use_sig:
            Xg, yg = _stack(gold_train[cols].to_numpy(), gold_train["z"].to_numpy(), rng, None)
            clf2 = lgb.LGBMClassifier(min_child_samples=100, monotone_constraints=mono, **small)
            clf2.fit(Xg, yg, init_model=clf)
            Q = _ladder_predict(clf2, test[cols].to_numpy())
            for j in range(len(QS)):
                out[f"pool_ladder_tuned_q{j}"] = Q[:, j]
    info["train_rows"], info["gold_rows"] = int(len(train)), int(len(gold_train))
    return out, info


def walk_forward(rows: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Refit once a year on everything that had ended, and forecast gold's next year of weeks."""
    STEPS.mkdir(parents=True, exist_ok=True)
    gw = np.sort(rows.loc[rows["sym"] == GOLD, "week"].unique())
    preds, last = [], {}
    starts = list(range(T0, len(gw), REFIT_WEEKS))
    for k, a in enumerate(starts):
        f = STEPS / f"step_{a:04d}.parquet"
        nxt = gw[a + REFIT_WEEKS] if a + REFIT_WEEKS < len(gw) else gw[-1] + np.timedelta64(7, "D")
        final = a == starts[-1]
        if f.exists() and not final:
            old = pd.read_parquet(f)
            if set(SIZES) <= set(old.columns):
                preds.append(old)
                continue
        t0 = time.time()
        p, info = _fit_step(rows, gw[a], nxt, seed=a)
        p.to_parquet(f, index=False)
        (STEPS / f"step_{a:04d}.json").write_text(json.dumps(info))
        preds.append(p)
        print(f"fit {k + 1} of {len(starts)}: weeks before {pd.Timestamp(gw[a]).date()}, {info['train_rows']:,} rows, "
              f"{time.time() - t0:.0f}s", flush=True)
    info = json.loads((STEPS / f"step_{starts[-1]:04d}.json").read_text())
    return pd.concat(preds, ignore_index=True), info


# -------------------------------------------------------------------- scoring

def gold_frames(pred: pd.DataFrame) -> pd.DataFrame:
    """Ranges for gold from the pooled forecasts, calibrated on gold's own past misses, next to the reference methods."""
    bars = backtest.load_bars()
    fallback = norm.ppf(QS)
    frames = []
    for H in HS:
        t, paths = backtest.prepare(bars, H)
        ref_f = backtest.frame(t, paths, H, REFS)
        lohi = [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
        common = ref_f[ref_f["method"] == "last_price"].drop(columns=["method", "med"] + lohi).reset_index(drop=True)
        p = pred[pred["H"] == H].set_index("week").reindex(t.index)
        y = t["y"].to_numpy(dtype=float)
        ref = np.clip(t["rv_20d"].to_numpy(dtype=float), 1e-7, None) * np.sqrt(models.nominal_hours(H))
        zero = np.zeros(len(t))
        res = {}
        for name in SIZES:
            res[name] = models.residual_ranges(y, zero, ref * np.exp(p[name].fillna(0.0).to_numpy()))
        for name in LADDERS:
            Q = p[[f"{name}_q{j}" for j in range(len(QS))]].to_numpy(dtype=float)
            Q = np.where(np.isnan(Q), fallback[None, :], Q)
            res[name] = models.cqr_ranges(y / ref, ref, Q)
        for name, r in res.items():
            med, rng = models._nest(*r)
            d = common.copy()
            d["method"], d["med"] = name, med
            for j, L in enumerate(LEVELS):
                d[f"lo{int(L * 100)}"], d[f"hi{int(L * 100)}"] = rng[:, j, 0], rng[:, j, 1]
            frames.append(d)
        frames.append(ref_f)
    return pd.concat(frames, ignore_index=True)


def test(rebuild: bool = False) -> dict:
    if rebuild or not ROWS.exists():
        if rebuild and STEPS.exists():
            for f in STEPS.glob("step_*"):
                f.unlink()
        rows = build_rows()
    else:
        rows = pd.read_parquet(ROWS)
    rows["week"] = pd.to_datetime(rows["week"])
    rows = add_world(rows)
    pred, info = walk_forward(rows)
    f = gold_frames(pred)
    s = backtest.score(f)
    base = json.loads((OUT / "selection.json").read_text())["chosen"]
    rule = backtest.select(s, baselines=[base], candidates=CANDIDATES)
    keep = ["week", "H", "method", "price", "close", "y", "med", "period", "wis"] + \
           [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
    s[keep].to_parquet(OUT / "pooled_forecasts.parquet", index=False)

    by_sym = rows.groupby("sym")["week"].agg(["size", "min", "max"])
    out = {"compared_with": base, "candidates": CANDIDATES, "rule": rule,
           "markets": int(rows["sym"].nunique()), "rows": int(len(rows)),
           "gold_rows": int((rows["sym"] == GOLD).sum()),
           "rows_by_market": {k: int(v) for k, v in by_sym["size"].sort_values(ascending=False).items()},
           "first_week": str(rows["week"].min().date()), "last_week": str(rows["week"].max().date()),
           "refit_weeks": REFIT_WEEKS, "ladder_steps": GRID.tolist(),
           "scored": {"first": str(s["week"].min().date()), "last": str(s["week"].max().date()),
                      "forecasts": int((s["method"] == base).sum())},
           "methods": {}, "detail": {}, "direction": {}, "largest_inputs_last_fit": {k: v for k, v in info.items() if k in CANDIDATES}}
    for per in ("selection", "holdout"):
        d = s[s["period"] == per]
        wis = d.groupby(["method", "H"])["wis"].mean().unstack()
        rel = (wis / wis.loc["last_price"]).mean(axis=1)
        yr = d.assign(year=d["week"].dt.year).groupby(["method", "year", "H"])["wis"].mean().unstack()
        for m, g in d.groupby("method"):
            out["methods"].setdefault(m, {})[per] = dict(score_vs_last_price=round(float(rel[m]), 4), **backtest._cover(g))
        for m in ["har"] + CANDIDATES:
            ahead = (yr.loc[m] / yr.loc[base]).mean(axis=1) < 1
            out["detail"].setdefault(m, {})[per] = {"gain": round(float(1 - rel[m] / rel[base]), 4),
                                                    "years_ahead": int(ahead.sum()), "years": int(len(ahead))}
    # Direction: does the middle of the ladder's distribution point the way the close then went?
    up = float((s.loc[s["method"] == base, "y"] > 0).mean())
    out["direction"]["closed_higher_share"] = round(up * 100, 1)
    for m in LADDERS:
        g = s[(s["method"] == m) & (s["med"].abs() > 1e-9)]
        right = np.sign(g["med"]) == np.sign(g["y"])
        out["direction"][m] = {"forecasts": int(len(g)), "pointed_right_pct": round(float(right.mean()) * 100, 1),
                               "pointed_up_pct": round(float((g["med"] > 0).mean()) * 100, 1),
                               "centre_error_pct": round(float(g["abs_err"].mean()), 3),
                               "latest_price_error_pct": round(float(g["y"].abs().mean()) * 100, 3)}
    (OUT / "pooled_test.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    t0 = time.time()
    res = test(rebuild="--rebuild" in sys.argv)
    show = {k: res[k] for k in ("markets", "rows", "gold_rows", "scored", "detail", "direction")}
    show["rule"] = {k: v for k, v in res["rule"].items() if k not in ("score_vs_last_price", "coverage_admissible", "rule")}
    print(json.dumps(show, indent=1))
    print(f"{time.time() - t0:.0f}s")
