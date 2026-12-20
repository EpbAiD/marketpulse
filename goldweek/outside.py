"""Two methods borrowed from outside finance, tested on gold under the same rule.

Run:  python -m goldweek.outside              fit, forecast and score both
      python -m goldweek.outside --no-model   aftershocks only (skip the pretrained model)

1. Aftershocks, from seismology (`aftershock`, `atr_aftershock`, `har_aftershock`).
   An hour whose move is several times the usual hourly move is treated as a
   shock. Each shock raises the chance of further shocks for a while, and
   that raised chance fades with time, as aftershocks do after an earthquake.
   Three numbers describe it: the background rate of shocks, how many
   further shocks one shock causes, and the shape of the fade (fast at
   first, then a long tail, as for earthquakes). They are fitted on the hours
   before each forecast year and never on later ones. At a checkpoint the
   model gives the number of shocks to expect before the close, from the
   shocks already seen. `aftershock` builds the size of the remaining move
   from that alone: calm-hour variance for the hours left, plus the expected
   shocks times their usual size. The other two add the expected shock rate
   as one more input to methods already tested.

2. A pretrained general model (`pretrained`, `pretrained_width`).
   Chronos-Bolt (small) is an open model trained by its makers on a large
   collection of series from other fields and on made-up series. It is used
   as published, with no training on gold: it reads the last 512 points of
   gold's price before the checkpoint and returns quantiles for the price at
   the close. `pretrained` uses those quantiles whole (centre and width);
   `pretrained_width` keeps the latest price as the centre and takes only the
   width. Its weights date from November 2024, so weeks after that are
   certainly unseen by it; whether gold prices were among its training series
   for earlier weeks was not checked.

For every method the ranges are then calibrated on gold's own past misses,
exactly as for the methods already in the report.

The pretrained model needs its library and weights on disk, kept out of git:
  pip install --no-deps --target data/goldweek/pretrained/lib chronos-forecasting==1.4.1
The weights (about 180 MB) are fetched on first use into data/goldweek/pretrained/hf.
"""
from __future__ import annotations

import json
import os
import sys
import time

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.signal import lfilter
from scipy.stats import norm

from . import backtest, data, models, weeks
from .models import LEVELS, QS

OUT = backtest.OUT
HS = list(weeks.CHECKPOINTS.values())
REFS = ["last_price", "atr_14d", "har"]
AFTERSHOCK = ["aftershock", "atr_aftershock", "har_aftershock"]
PRETRAINED = ["pretrained", "pretrained_width"]
DESCRIBE = {
    "aftershock": "Calm-hour variance plus the shocks expected before the close, from a model of shocks and aftershocks",
    "atr_aftershock": "Session range adjusted by the expected shock rate",
    "har_aftershock": "Hourly volatility forecast with the expected shock rate as an added input",
    "pretrained": "Quantiles from a general pretrained model (Chronos-Bolt small), used as published",
    "pretrained_width": "Latest price as the centre, width from the pretrained model",
}

SHOCK = 3.0               # an hour is a shock when its move is this many times the usual hourly move
VOL_HALFLIFE = 460        # hours, about 20 sessions
FIRST_FIT = 26            # weeks of history before the first fit
REFIT_WEEKS = 52
NEUTRAL_RATE = 0.01       # shock rate assumed before the first fit
FADES = np.array([2.0, 8.0, 32.0, 128.0, 512.0])   # half-lives, in trading hours, that make up the fade

STORE = data.RAW.parent / "pretrained"
MODEL = "amazon/chronos-bolt-small"
CONTEXT = 512
STEPS = 23                # points forecast; the spacing is chosen so the last one is the close
MODEL_LEVELS = np.arange(1, 10) / 10


# ------------------------------------------------------------------ aftershocks

def hourly_state(bars: weeks.Bars) -> dict:
    """Per hour: is it a shock, and the running measures a forecast made after that hour may use.

    The first hour of a week spans the weekend and is left out throughout.
    An hour is judged against the usual hourly move measured before it.
    """
    r2 = bars.r * bars.r
    r2[bars.start] = np.nan
    var_all = pd.Series(r2).ewm(halflife=VOL_HALFLIFE, min_periods=200, ignore_na=True).mean().to_numpy()
    before = np.append(np.nan, var_all[:-1])
    u2 = r2 / before
    shock = np.nan_to_num(u2, nan=0.0, posinf=0.0) > SHOCK ** 2
    calm = pd.Series(np.where(shock, np.nan, r2)).ewm(halflife=VOL_HALFLIFE, min_periods=200,
                                                      ignore_na=True).mean().to_numpy()
    count = np.cumsum(shock)
    jump2 = np.where(count >= 20, np.cumsum(np.where(shock, u2, 0.0)) / np.maximum(count, 1), np.nan)
    return {"shock": shock.astype(float), "var_all": var_all, "calm": calm, "jump2": jump2}


def excitation(shock: np.ndarray, half_life: float) -> np.ndarray:
    """After each hour, the sum of earlier shocks, each halved for every `half_life` hours since."""
    return lfilter([1.0], [1.0, -(0.5 ** (1.0 / half_life))], shock)


def kernel(theta: float) -> tuple[np.ndarray, np.ndarray]:
    """How one shock's effect is spread over the fade speeds: per-hour decay factors and their shares.

    Earthquake aftershocks fade fast at first and then with a long tail. That
    shape is built from several fade speeds; `theta` sets how the effect is
    shared between the quick ones and the slow ones.
    """
    w = FADES ** (-theta)
    return 0.5 ** (1.0 / FADES), w / w.sum()


def _unpack(x: np.ndarray) -> tuple[float, float, float]:
    mu = 0.2 / (1 + np.exp(-x[0]))                  # background chance of a shock in an hour, below 20%
    alpha = 0.95 / (1 + np.exp(-x[1]))              # further shocks caused by one shock, below one
    return float(mu), float(alpha), float(np.clip(x[2], -2.0, 3.0))


def _nll(x: np.ndarray, s: np.ndarray) -> float:
    mu, alpha, theta = _unpack(x)
    d, w = kernel(theta)
    push = sum(wk * (1 - dk) * lfilter([1.0], [1.0, -dk], s) for dk, wk in zip(d, w))
    lam = np.clip(mu + alpha * np.append(0.0, push[:-1]), 1e-7, 0.999)
    return float(-np.sum(s * np.log(lam) + (1 - s) * np.log1p(-lam)))


def fit_shocks(s: np.ndarray) -> tuple[float, float, float]:
    """Background rate, how many further shocks one shock causes, and the shape of the fade: by maximum likelihood."""
    rate = min(max(float(s.mean()), 1e-4), 0.1)
    best = None
    for alpha0, theta0 in ((0.3, 0.0), (0.6, 0.7)):
        m0 = rate * (1 - alpha0)
        x0 = np.array([np.log(m0 / (0.2 - m0)), np.log(alpha0 / (0.95 - alpha0)), theta0])
        res = minimize(_nll, x0, args=(s,), method="Nelder-Mead", options={"xatol": 1e-3, "fatol": 1e-3, "maxiter": 400})
        if best is None or res.fun < best.fun:
            best = res
    return _unpack(best.x)


def expected_shocks(A0: np.ndarray, n: int, mu: float, alpha: float, theta: float) -> np.ndarray:
    """Shocks to expect in the next n hours. `A0` holds, per row, the excitation at each fade speed after the latest hour."""
    d, w = kernel(theta)
    A = np.asarray(A0, dtype=float).copy()
    total = np.zeros(len(A))
    for _ in range(n):
        lam = np.clip(mu + alpha * (A * (w * (1 - d))[None, :]).sum(axis=1), 0.0, 1.0)
        total += lam
        A = A * d[None, :] + lam[:, None]
    return total


def cut_index(bars: weeks.Bars, t: pd.DataFrame) -> np.ndarray:
    """Position of the last completed hourly bar before each row's checkpoint."""
    cut = pd.DatetimeIndex(pd.to_datetime(t["cut_utc"], utc=True)).as_unit("ns").asi8
    return np.searchsorted(bars.time.tz_convert("UTC").as_unit("ns").asi8, cut, side="left") - 1


def shock_fits(bars: weeks.Bars, st: dict) -> list[dict]:
    """One fit per year, each on the hours before its first week."""
    fits = []
    for a in range(FIRST_FIT, len(bars.weeks), REFIT_WEEKS):
        mu, alpha, theta = fit_shocks(st["shock"][: bars.start[a]])
        fits.append({"from_week": a, "mu": mu, "alpha": alpha, "theta": theta,
                     "hours": int(bars.start[a]), "shocks": int(st["shock"][: bars.start[a]].sum())})
    return fits


def aftershock_inputs(bars: weeks.Bars, st: dict, fits: list[dict], t: pd.DataFrame, H: int) -> pd.DataFrame:
    """For each row: shocks expected before the close and the size of the move the shock model implies."""
    i = cut_index(bars, t)
    n = int(round(models.nominal_hours(H)))
    wk = np.searchsorted(bars.weeks, t.index.values.astype("datetime64[D]"))
    expect = np.full(len(t), NEUTRAL_RATE * n)
    A = np.column_stack([excitation(st["shock"], h) for h in FADES])
    for k, f in enumerate(fits):
        upto = fits[k + 1]["from_week"] if k + 1 < len(fits) else len(bars.weeks) + 1
        rows = (wk >= f["from_week"]) & (wk < upto)
        if rows.any():
            expect[rows] = expected_shocks(A[i[rows]], n, f["mu"], f["alpha"], f["theta"])
    var_all, calm, jump2 = st["var_all"][i], st["calm"][i], st["jump2"][i]
    pure = np.sqrt(n * np.where(np.isfinite(calm), calm, var_all)
                   + expect * np.where(np.isfinite(jump2), jump2, 1.5 * SHOCK ** 2) * var_all)
    plain = t["rv_20d"].to_numpy(dtype=float) * np.sqrt(n)
    return pd.DataFrame({"expect": expect, "rate": np.log(expect / n),
                         "pure": np.where(np.isfinite(pure) & (pure > 0), pure, plain)}, index=t.index)


def rate_scale(t: pd.DataFrame, H: int, rate: np.ndarray) -> np.ndarray:
    """Session range adjusted by the expected shock rate, fitted walk-forward (row t from rows before t)."""
    X = np.column_stack([np.ones(len(t)), np.log(np.clip(t["atr14"].to_numpy(dtype=float), 1e-7, None)), rate])
    target = models._size_target(t)
    s = t["rv_20d"].to_numpy(dtype=float) * np.sqrt(models.nominal_hours(H))
    for i in range(60, len(t)):
        beta = np.linalg.lstsq(X[:i], target[:i], rcond=None)[0]
        s[i] = np.exp(X[i] @ beta)
    return s


# ------------------------------------------------------------- pretrained model

def _pipeline():
    """The pretrained model, or None when its library is not on disk."""
    lib = STORE / "lib"
    if not (lib / "chronos").exists():
        return None
    os.environ.setdefault("HF_HOME", str(STORE / "hf"))
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    if str(lib) not in sys.path:
        sys.path.insert(0, str(lib))
    import warnings
    warnings.filterwarnings("ignore")
    from chronos import BaseChronosPipeline
    return BaseChronosPipeline.from_pretrained(MODEL)


def contexts(bars: weeks.Bars, t: pd.DataFrame, H: int) -> np.ndarray:
    """The last CONTEXT prices before each checkpoint, spaced so that STEPS further points reach the close.

    Values are 100 x log(price / price at the checkpoint); points before the start of the history are empty.
    """
    i = cut_index(bars, t)
    step = max(1, int(round(models.nominal_hours(H) / STEPS)))
    pos = i[:, None] - step * np.arange(CONTEXT - 1, -1, -1)[None, :]
    lp = np.log(bars.close)
    x = np.where(pos >= 0, lp[np.clip(pos, 0, None)], np.nan)
    return 100.0 * (x - x[:, -1:])


def to_quantiles(R: np.ndarray) -> np.ndarray:
    """From the model's nine quantiles (10% to 90%) to the QS grid; the two outer ones are extended past the ends."""
    z = norm.ppf
    out = np.empty((len(R), len(QS)))
    for j, q in enumerate(QS):
        if q < MODEL_LEVELS[0]:
            out[:, j] = R[:, 0] - (R[:, 1] - R[:, 0]) * (z(0.1) - z(q)) / (z(0.2) - z(0.1))
        elif q > MODEL_LEVELS[-1]:
            out[:, j] = R[:, -1] + (R[:, -1] - R[:, -2]) * (z(q) - z(0.9)) / (z(0.9) - z(0.8))
        else:
            k = min(int(np.searchsorted(MODEL_LEVELS, q, side="right")) - 1, len(MODEL_LEVELS) - 2)
            w = (q - MODEL_LEVELS[k]) / (MODEL_LEVELS[k + 1] - MODEL_LEVELS[k])
            out[:, j] = R[:, k] * (1 - w) + R[:, k + 1] * w
    return out


def pretrained_forecasts(bars: weeks.Bars, tables: dict) -> pd.DataFrame | None:
    """Quantiles of the log move to the close from the pretrained model, one row per week and checkpoint (saved)."""
    f = STORE / "gold_quantiles.parquet"
    have = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns=["week", "H"])
    need = []
    for H, t in tables.items():
        done = set(have.loc[have["H"] == H, "week"]) if len(have) else set()
        rows = np.array([w not in done for w in t.index])
        if rows.any():
            need.append((H, t[rows]))
    if not need:
        return have
    pipe = _pipeline()
    if pipe is None:
        return have if len(have) else None
    import torch
    parts = [have] if len(have) else []
    for H, t in need:
        X = contexts(bars, t, H)
        got = []
        for a in range(0, len(X), 128):
            q, _ = pipe.predict_quantiles(torch.tensor(X[a:a + 128], dtype=torch.float32), prediction_length=STEPS,
                                          quantile_levels=MODEL_LEVELS.tolist())
            got.append(q[:, -1, :].numpy())
        R = np.concatenate(got) / 100.0
        d = pd.DataFrame(R, columns=[f"m{int(p * 100)}" for p in MODEL_LEVELS])
        d.insert(0, "H", H)
        d.insert(0, "week", t.index.values)
        parts.append(d)
    out = pd.concat(parts, ignore_index=True)
    STORE.mkdir(parents=True, exist_ok=True)
    out.to_parquet(f, index=False)
    return out


# ---------------------------------------------------------------------- scoring

def _add(common: pd.DataFrame, name: str, r) -> pd.DataFrame:
    med, rng = models._nest(*r)
    d = common.copy()
    d["method"], d["med"] = name, med
    for j, L in enumerate(LEVELS):
        d[f"lo{int(L * 100)}"], d[f"hi{int(L * 100)}"] = rng[:, j, 0], rng[:, j, 1]
    return d


def frames(with_model: bool = True) -> tuple[pd.DataFrame, dict]:
    bars = backtest.load_bars()
    st = hourly_state(bars)
    fits = shock_fits(bars, st)
    tables = {H: backtest.prepare(bars, H) for H in HS}
    pre = pretrained_forecasts(bars, {H: tp[0] for H, tp in tables.items()}) if with_model else None
    lohi = [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
    out, effect = [], {}
    for H, (t, paths) in tables.items():
        ref_f = backtest.frame(t, paths, H, REFS)
        common = ref_f[ref_f["method"] == "last_price"].drop(columns=["method", "med"] + lohi).reset_index(drop=True)
        y = t["y"].to_numpy(dtype=float)
        zero = np.zeros(len(t))
        a = aftershock_inputs(bars, st, fits, t, H)
        rate = a["rate"].to_numpy()
        out.append(_add(common, "aftershock", models.residual_ranges(y, zero, a["pure"].to_numpy())))
        out.append(_add(common, "atr_aftershock", models.residual_ranges(y, zero, rate_scale(t, H, rate))))
        out.append(_add(common, "har_aftershock", models.residual_ranges(y, zero, models.har_scale(t, H, extra=rate))))
        # How much larger the remaining move was when the expected shock rate was in its top fifth.
        size = models._size_target(t) - np.log(np.clip(t["atr14"].to_numpy(dtype=float), 1e-7, None))
        ok = np.isfinite(size) & np.isfinite(rate)
        top = rate >= np.quantile(rate[ok], 0.8)
        effect[str(H)] = {"top_fifth_vs_rest_pct": round(float(np.exp(size[ok & top].mean() - size[ok & ~top].mean()) - 1) * 100, 1),
                          "expected_shocks_median": round(float(np.median(a["expect"])), 2),
                          "expected_shocks_top_tenth": round(float(np.quantile(a["expect"], 0.9)), 2)}
        if pre is not None:
            p = pre[pre["H"] == H].set_index("week").reindex(t.index)
            R = p[[f"m{int(q * 100)}" for q in MODEL_LEVELS]].to_numpy(dtype=float)
            ref = np.clip(t["rv_20d"].to_numpy(dtype=float), 1e-7, None) * np.sqrt(models.nominal_hours(H))
            R = np.where(np.isnan(R), (norm.ppf(MODEL_LEVELS)[None, :] * ref[:, None]), R)
            out.append(_add(common, "pretrained", models.cqr_ranges(y / ref, ref, to_quantiles(R) / ref[:, None])))
            width = np.clip((R[:, -1] - R[:, 0]) / (2 * norm.ppf(0.9)), 1e-7, None)
            out.append(_add(common, "pretrained_width", models.residual_ranges(y, zero, width)))
        out.append(ref_f)
    last = fits[-1]
    d, w = kernel(last["theta"])
    info = {"fits": len(fits), "shock_threshold": SHOCK,
            "last_fit": {"hours": last["hours"], "shocks": last["shocks"],
                         "shock_share_of_hours_pct": round(last["shocks"] / last["hours"] * 100, 2),
                         "caused_by_earlier_shocks_pct": round(last["alpha"] * 100, 1),
                         "effect_left_after_a_day_pct": round(float((w * d ** 23).sum()) * 100, 1),
                         "effect_left_after_a_week_pct": round(float((w * d ** 115).sum()) * 100, 1)},
            "effect_on_size": effect, "pretrained_run": pre is not None}
    return pd.concat(out, ignore_index=True), info


def test(with_model: bool = True) -> dict:
    f, info = frames(with_model)
    s = backtest.score(f)
    cands = AFTERSHOCK + (PRETRAINED if info["pretrained_run"] else [])
    base = json.loads((OUT / "selection.json").read_text())["chosen"]
    rule = backtest.select(s, baselines=[base], candidates=cands)
    keep = ["week", "H", "method", "price", "close", "y", "med", "period", "wis"] + \
           [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
    s[keep].to_parquet(OUT / "outside_forecasts.parquet", index=False)

    out = {"compared_with": base, "candidates": cands, "rule": rule, "aftershocks": info,
           "pretrained_model": MODEL if info["pretrained_run"] else None,
           "scored": {"first": str(s["week"].min().date()), "last": str(s["week"].max().date()),
                      "forecasts": int((s["method"] == base).sum())},
           "methods": {}, "detail": {}, "large_moves": {}, "since_model_release": {}}
    for per in ("selection", "holdout"):
        d = s[s["period"] == per]
        wis = d.groupby(["method", "H"])["wis"].mean().unstack()
        rel = (wis / wis.loc["last_price"]).mean(axis=1)
        yr = d.assign(year=d["week"].dt.year).groupby(["method", "year", "H"])["wis"].mean().unstack()
        for m, g in d.groupby("method"):
            out["methods"].setdefault(m, {})[per] = dict(score_vs_last_price=round(float(rel[m]), 4), **backtest._cover(g))
        for m in ["har"] + cands:
            ahead = (yr.loc[m] / yr.loc[base]).mean(axis=1) < 1
            out["detail"].setdefault(m, {})[per] = {"gain": round(float(1 - rel[m] / rel[base]), 4),
                                                    "years_ahead": int(ahead.sum()), "years": int(len(ahead))}
    # The tenth of forecasts, at each checkpoint, after which gold moved most: where every range misses most.
    b = s[s["method"] == base].set_index(["week", "H"])
    rough = b["y"].abs().groupby(level="H").rank(pct=True) >= 0.9
    for m in [base, "har"] + cands:
        g = s[s["method"] == m].set_index(["week", "H"]).loc[rough[rough].index]
        out["large_moves"][m] = {"forecasts": int(len(g)), "cover90": round(float(g["hit90"].mean()) * 100, 1),
                                 "score_vs_in_use": round(float(g["wis"].mean() / b.loc[g.index, "wis"].mean()), 3)}
    if info["pretrained_run"]:                      # weeks the pretrained model cannot have seen
        d = s[s["week"] >= "2024-12-01"]
        wis = d.groupby(["method", "H"])["wis"].mean().unstack()
        rel = (wis / wis.loc[base]).mean(axis=1)
        out["since_model_release"] = {"forecasts": int((d["method"] == base).sum()),
                                      **{m: round(float(rel[m]), 4) for m in ["har"] + cands}}
    (OUT / "outside_test.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    t0 = time.time()
    res = test(with_model="--no-model" not in sys.argv)
    show = {k: res[k] for k in ("scored", "aftershocks", "detail", "large_moves", "since_model_release")}
    show["rule"] = {k: v for k, v in res["rule"].items() if k not in ("score_vs_last_price", "coverage_admissible", "rule")}
    print(json.dumps(show, indent=1))
    print(f"{time.time() - t0:.0f}s")
