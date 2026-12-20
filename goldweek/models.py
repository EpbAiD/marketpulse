"""Forecast methods for the remaining move from a checkpoint to the Friday close.

Every method returns, for each week, a median and four nested ranges for
y = ln(Friday close / price at the checkpoint). A forecast for week t uses
only weeks before t: the fit, the scaling and the calibration all stop at t-1.

Calibration is conformal. A range is widened or narrowed by the size of the
method's own past misses, measured on forecasts that were themselves made
walk-forward, so the stated coverage is checked against real history and not
assumed from a bell curve.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from .weeks import SLOTS, design

LEVELS = (0.5, 0.7, 0.8, 0.9)
QS = (0.05, 0.10, 0.15, 0.25, 0.50, 0.75, 0.85, 0.90, 0.95)
PAIR = {0.5: (3, 5), 0.7: (2, 6), 0.8: (1, 7), 0.9: (0, 8)}   # columns of QS
T0 = 104      # first weeks: fitting only
BURN = 104    # next weeks: calibration only; scoring starts at T0 + BURN
REFIT = 13    # weeks between refits of the fitted models
NEAR_WINDOW = 104   # weeks of history used to calibrate a forecast made in the final day (see backtest.near_close_test)

BASELINES = ["last_price", "hist_mean", "hist_median", "momentum", "vol_20d", "atr_14d", "path_match"]
# Ordered from simplest to most complex; ties go to the earlier name.
CANDIDATES = ["har", "har_5min", "har_recent5y", "har_decay", "har_regime", "har_trend_ts", "har_trend_ols",
              "har_ridge_centre", "lin_quantile", "path_match_har", "path_match_dtw",
              "gbm_no_trajectory", "gbm_quantile", "gbm_recency", "gbm_raw_returns"]
# Methods that use the options market's volatility figure (see implied.py). It exists only from
# late 2009, so these are tested on the weeks they cover (backtest.implied_test), not in the main run.
IMPLIED = ["gvz", "atr_gvz", "har_gvz"]
# Second round (backtest.round2_test): scheduled events, stock-market volatility, and a model
# trained on the size of the remaining move. Named before the run; simplest first.
ROUND2 = ["atr_events", "har_events", "har_vix", "har_events_vix", "gbm_size"]
EVENTS = ["ev_jobs", "ev_cpi", "ev_fed"]
# Fourth round (after.test): the same events once they have happened. Named before the run; simplest first.
AFTER = ["atr_after", "atr_events_after", "har_after", "har_events_after"]
PAST = ["past_jobs", "past_cpi", "past_fed"]
MIN_SEEN = 20     # an added input is used at a row only once it has been non-zero in this many earlier rows
SIZE_INPUTS = ["rv_week", "rv_1d", "rv_5d", "rv_60d", "atr14", "wvol26", "wvol52"]
BANDS = (0.005, 0.01, 0.02, 0.03)     # fixed distances either side of the price, as shares of it
DESCRIBE = {
    "atr_after": "Session range, adjusted for the scheduled events already released this week",
    "atr_events_after": "Session range, adjusted for scheduled events both still to come and already released",
    "har_after": "Hourly volatility forecast with the events already released this week as added inputs",
    "har_events_after": "Hourly volatility forecast with events both still to come and already released",
    "atr_events": "Session range, adjusted for the scheduled events still to come",
    "har_events": "Hourly volatility forecast with the scheduled events still to come as added inputs",
    "har_vix": "Hourly volatility forecast with stock-market implied volatility as an added input",
    "har_events_vix": "Hourly volatility forecast with scheduled events and stock-market implied volatility",
    "gbm_size": "Boosted model trained on the size of the remaining move: volatility, events, stock-market volatility",
    "atr_recent5y": "Session range; calibrated on the latest 5 years only",
    "atr_recent2y": "Session range; calibrated on the latest 2 years only",
    "gvz": "Latest price; range scaled by options-implied volatility",
    "atr_gvz": "Latest price; range scaled by the average of the session range and implied volatility",
    "har_gvz": "Hourly volatility forecast with implied volatility as an added input",
    "gvz_sameday": "As gvz, using the cutoff day's own implied-volatility close (comparison only)",
    "last_price": "Close equals the latest price; range from all past remaining moves (raw log returns)",
    "hist_mean": "Latest price plus the historical average remaining move",
    "hist_median": "Latest price plus the historical median remaining move",
    "momentum": "Latest price plus a fitted share of the week-to-date move",
    "vol_20d": "Latest price; range scaled by trailing 20-session hourly volatility",
    "atr_14d": "Latest price; range scaled by the 14-session average true range",
    "path_match": "Outcomes of the 60 past weeks whose normalised hourly path is closest",
    "path_match_har": "Path matching, outcomes scaled by the hourly-data volatility forecast",
    "har": "Latest price; range scaled by a volatility forecast built from hourly data",
    "har_5min": "Latest price; range scaled by a volatility forecast built from 5-minute moves",
    "har_recent5y": "Hourly volatility forecast; calibrated on the latest 5 years only",
    "har_decay": "Hourly volatility forecast; calibration weights halve every 5 years",
    "har_regime": "Hourly volatility forecast; calibrated on past weeks in the same volatility third",
    "har_trend_ts": "Hourly volatility forecast; centred on a robust 2-year trend",
    "har_trend_ols": "Hourly volatility forecast; centred on a 1-year straight-line trend",
    "har_ridge_centre": "Hourly volatility forecast; centred by a ridge regression on the week's trajectory",
    "lin_quantile": "Penalised linear quantile regression on trajectory features",
    "gbm_quantile": "Gradient-boosted quantile regression on trajectory features",
    "gbm_recency": "Gradient-boosted quantiles, recent weeks weighted more",
    "gbm_raw_returns": "Gradient-boosted quantiles on raw returns, no volatility normalisation",
    "gbm_no_trajectory": "Gradient-boosted quantiles on volatility and calendar inputs only",
    "path_match_dtw": "Path matching with dynamic time warping, same scaling",
}


# ---------------------------------------------------------------- calibration

def _bounds(past: np.ndarray, alpha: float, w: np.ndarray | None = None) -> tuple[float, float]:
    """Lower and upper conformal quantiles of past standardised misses."""
    n = len(past)
    if w is None:
        s = np.sort(past)
        k_lo = int(np.floor((n + 1) * alpha / 2))
        k_hi = int(np.ceil((n + 1) * (1 - alpha / 2)))
        return (s[k_lo - 1] if k_lo >= 1 else -np.inf, s[k_hi - 1] if k_hi <= n else np.inf)
    order = np.argsort(past)
    s, cw = past[order], np.cumsum(w[order]) / w.sum()
    lo = s[max(int(np.searchsorted(cw, alpha / 2, side="right")) - 1, 0)]
    hi = s[min(int(np.searchsorted(cw, 1 - alpha / 2, side="left")), n - 1)]
    return lo, hi


def _empty(n: int):
    return np.full(n, np.nan), np.full((n, len(LEVELS), 2), np.nan)


def residual_ranges(y, centre, scale, *, window=None, halflife=None, group=None):
    """Ranges = centre + scale * quantiles of past (y - centre) / scale."""
    n = len(y)
    med, rng = _empty(n)
    e = (y - centre) / scale
    for t in range(T0 + BURN, n):
        a = max(0, t - window) if window else 0
        past = e[a:t]
        w = None
        if group is not None:
            same = past[group[a:t] == group[t]]
            if len(same) >= 100:
                past = same
        if halflife:
            w = 0.5 ** ((t - 1 - np.arange(a, t)) / halflife)
        med[t] = centre[t] + scale[t] * (np.median(past) if w is None else _bounds(past, 1.0, w)[0])
        for j, L in enumerate(LEVELS):
            lo, hi = _bounds(past, 1 - L, w)
            rng[t, j] = centre[t] + scale[t] * lo, centre[t] + scale[t] * hi
    return med, rng


def lagged_ranges(y, scale, known):
    """Ranges around the latest price for an outcome that arrives late.

    Same as residual_ranges with a zero centre, except that row t is
    calibrated on the first known[t] rows only: the rows whose outcome had
    already been observed when forecast t was made. A forecast of next week's
    close cannot use last week's forecast of this week's close, because that
    close has not happened yet.
    """
    n = len(y)
    med, rng = _empty(n)
    e = y / scale
    for t in range(n):
        m = int(known[t])
        if m < T0 + BURN:
            continue
        past = e[:m]
        med[t] = scale[t] * np.median(past)
        for j, L in enumerate(LEVELS):
            lo, hi = _bounds(past, 1 - L)
            rng[t, j] = scale[t] * lo, scale[t] * hi
    return med, rng


def band_probability(y, scale, known, bands=BANDS, window=None) -> np.ndarray:
    """Probability that the close ends within each fixed band around the checkpoint price.

    Row t gets the share of the first known[t] past moves, each rescaled to
    this row's volatility, that stayed inside the band. Same information as
    the ranges, read the other way: the width is fixed and the probability
    is the output. With `window`, only the latest `window` past moves are used.
    """
    n = len(y)
    out = np.full((n, len(bands)), np.nan)
    e = y / scale
    for t in range(n):
        m = int(known[t])
        if m < T0 + BURN:
            continue
        move = scale[t] * e[(max(0, m - window) if window else 0):m]
        for j, b in enumerate(bands):
            out[t, j] = np.mean((move >= np.log(1 - b)) & (move <= np.log(1 + b)))
    return out


def cqr_ranges(z, scale, Q):
    """Conformalised quantile regression: fitted quantiles Q, widened by past misses."""
    n = len(z)
    med, rng = _empty(n)
    Q = np.sort(Q, axis=1)
    med[:] = Q[:, 4] * scale
    for j, L in enumerate(LEVELS):
        i_lo, i_hi = PAIR[L]
        miss = np.maximum(Q[:, i_lo] - z, z - Q[:, i_hi])
        for t in range(T0 + BURN, n):
            past = np.sort(miss[T0:t])
            k = int(np.ceil((len(past) + 1) * L))
            adj = past[k - 1] if k <= len(past) else np.inf
            rng[t, j] = (Q[t, i_lo] - adj) * scale[t], (Q[t, i_hi] + adj) * scale[t]
    med[:T0 + BURN] = np.nan
    return med, rng


def _nest(med, rng):
    """Make wider levels contain narrower ones and every range contain the median."""
    lo, hi = rng[:, :, 0].copy(), rng[:, :, 1].copy()
    lo[:, 0] = np.minimum(lo[:, 0], med)
    hi[:, 0] = np.maximum(hi[:, 0], med)
    lo = np.minimum.accumulate(lo, axis=1)
    hi = np.maximum.accumulate(hi, axis=1)
    return med, np.stack([lo, hi], axis=2)


# ------------------------------------------------------------ building blocks

def nominal_hours(H: int) -> float:
    return H - H // 24          # quoted hours left: one break hour per day


def plain_scale(t: pd.DataFrame, H: int, name: str, sess=0.0) -> np.ndarray:
    """Size of the move to a weekly close, for the methods that need no fitting.

    The time to run is the H hours left in this week plus `sess` sessions of
    the following week (zero for this week's own close).
    """
    days = H / 24 + sess
    if name == "last_price":
        return np.ones(len(t))
    if name == "vol_20d":
        return t["rv_20d"].to_numpy() * np.sqrt(nominal_hours(H) + 23 * sess)
    if name == "atr_14d":
        return t["atr14"].to_numpy() * np.sqrt(days)
    if name in ("gvz", "gvz_sameday"):
        col = "gvz" if name == "gvz" else "gvz_same"
        return t[col].to_numpy() / 100 * np.sqrt(days / 252)
    if name == "atr_gvz":
        return np.sqrt(plain_scale(t, H, "atr_14d", sess) * plain_scale(t, H, "gvz", sess))
    raise KeyError(f"{name} is a fitted method and has no plain scale")


def next_scale(t: pd.DataFrame, H: int, name: str) -> np.ndarray:
    """Size of the move from a checkpoint to the following week's close (five sessions, or four in a holiday week)."""
    return plain_scale(t, H, name, t["sess2"].to_numpy(dtype=float))


def _seen(X: np.ndarray, i: int, fixed: int, min_seen: int) -> np.ndarray:
    """Columns usable at row i: the first `fixed` always, a later one once it has been non-zero in `min_seen` earlier rows."""
    use = np.ones(X.shape[1], dtype=bool)
    if min_seen:
        use[fixed:] = (X[:i, fixed:] != 0).sum(axis=0) >= min_seen
    return use


def har_scale(t: pd.DataFrame, H: int, fine: bool = False, extra: np.ndarray | None = None,
              min_seen: int = 0) -> np.ndarray:
    """Walk-forward forecast of the remaining move's size.

    Regress the log of the realised volatility of the hours after the
    checkpoint (known for past weeks from hourly bars) on log volatilities
    measured before it. Row t is predicted from a fit on rows before t.
    With `fine`, both sides are measured from 5-minute moves instead.
    With `min_seen`, an added input is left out until it has been non-zero
    in that many earlier rows, so that a rare event is not fitted on a handful of weeks.
    """
    p = "rv5" if fine else "rv"
    X = np.column_stack([
        np.ones(len(t)),
        *[np.log(np.clip(t[c].to_numpy(), 1e-7, None))
          for c in (f"{p}_week", f"{p}_1d", f"{p}_5d", f"{p}_20d", f"{p}_60d", "atr14")],
        t["first_friday"].to_numpy(), t["yearend"].to_numpy(),
        *([] if extra is None else [extra]),
    ])
    target = 0.5 * np.log(np.clip(t[f"{p}_rem"].to_numpy(), 1e-10, None))
    s = t["rv_20d"].to_numpy() * np.sqrt(nominal_hours(H))
    fixed = 9
    for i in range(60, len(t)):
        use = _seen(X, i, fixed, min_seen)
        beta = np.linalg.lstsq(X[:i][:, use], target[:i], rcond=None)[0]
        s[i] = np.exp(X[i, use] @ beta)
    return s


def _size_target(t: pd.DataFrame) -> np.ndarray:
    """Log of the realised size of the move after the checkpoint (known for finished weeks)."""
    return 0.5 * np.log(np.clip(t["rv_rem"].to_numpy(dtype=float), 1e-10, None))


def event_scale(t: pd.DataFrame, H: int, cols: list[str] = EVENTS, min_seen: int = 0) -> np.ndarray:
    """Session range adjusted for scheduled events, fitted walk-forward.

    Regress the log size of the remaining move on the log session range and
    on how many jobs reports, inflation reports and Fed decisions fall
    between the checkpoint and the close (or, with other `cols`, have already
    been released this week). Row t is predicted from rows before t.
    """
    X = np.column_stack([np.ones(len(t)), np.log(np.clip(t["atr14"].to_numpy(dtype=float), 1e-7, None)),
                         t[cols].to_numpy(dtype=float)])
    target = _size_target(t)
    s = t["rv_20d"].to_numpy() * np.sqrt(nominal_hours(H))
    for i in range(60, len(t)):
        use = _seen(X, i, 2, min_seen)
        beta = np.linalg.lstsq(X[:i][:, use], target[:i], rcond=None)[0]
        s[i] = np.exp(X[i, use] @ beta)
    return s


def size_model_scale(t: pd.DataFrame, H: int) -> np.ndarray:
    """A boosted model for the size of the remaining move, refitted every REFIT weeks on earlier weeks.

    It predicts how the remaining move's size will compare with the trailing
    20-session volatility, from other volatility measures taken as ratios to
    that one, the scheduled events still to come, the calendar flags and
    stock-market implied volatility. Working in ratios keeps the model usable
    at volatility levels it has not seen.
    """
    import lightgbm as lgb
    base = np.clip(t["rv_20d"].to_numpy(dtype=float), 1e-7, None)
    ref = base * np.sqrt(nominal_hours(H))
    hourly = {"atr14": np.sqrt(24.0), "wvol26": np.sqrt(115.0), "wvol52": np.sqrt(115.0)}
    cols = [np.log(np.clip(t[c].to_numpy(dtype=float), 1e-7, None) / hourly.get(c, 1.0) / base) for c in SIZE_INPUTS]
    cols += [np.log(base)]
    cols += [t[c].to_numpy(dtype=float) for c in ("first_friday", "yearend", *EVENTS)]
    cols += [np.log(t["vix"].to_numpy(dtype=float))]
    X = np.column_stack(cols)
    target = _size_target(t) - np.log(ref)
    s = ref.copy()
    for a in range(T0, len(t), REFIT):
        m = lgb.LGBMRegressor(n_estimators=200, learning_rate=0.03, num_leaves=4, min_child_samples=30,
                              subsample=0.8, subsample_freq=1, colsample_bytree=0.7, reg_lambda=5.0,
                              verbose=-1, n_jobs=1, random_state=0)
        m.fit(X[:a], target[:a])
        rows = slice(a, min(a + REFIT, len(t)))
        s[rows] = ref[rows] * np.exp(m.predict(X[rows]))
    return s


def _expanding(y, fn):
    out = np.zeros(len(y))
    for i in range(1, len(y)):
        out[i] = fn(y[:i])
    return out


def _momentum_centre(y, x):
    out = np.zeros(len(y))
    for i in range(30, len(y)):
        b, a = np.polyfit(x[:i], y[:i], 1)
        out[i] = a + b * x[i]
    return out


def _ridge_centre(z, X):
    from sklearn.linear_model import RidgeCV
    out = np.zeros(len(z))
    for a in range(T0, len(z), REFIT):
        mu, sd = X[:a].mean(0), X[:a].std(0) + 1e-9
        m = RidgeCV(alphas=np.logspace(0, 4, 9)).fit((X[:a] - mu) / sd, z[:a])
        rows = slice(a, min(a + REFIT, len(z)))
        out[rows] = m.predict((X[rows] - mu) / sd)
    return out


def _lin_quantiles(z, X):
    from sklearn.linear_model import QuantileRegressor
    Q = np.full((len(z), len(QS)), np.nan)
    for a in range(T0, len(z), REFIT * 2):
        mu, sd = X[:a].mean(0), X[:a].std(0) + 1e-9
        rows = slice(a, min(a + REFIT * 2, len(z)))
        for k, q in enumerate(QS):
            m = QuantileRegressor(quantile=q, alpha=0.01, solver="highs").fit((X[:a] - mu) / sd, z[:a])
            Q[rows, k] = m.predict((X[rows] - mu) / sd)
    return Q


def _gbm_quantiles(z, X, halflife=None):
    import lightgbm as lgb
    Q = np.full((len(z), len(QS)), np.nan)
    for a in range(T0, len(z), REFIT):
        w = 0.5 ** ((a - 1 - np.arange(a)) / halflife) if halflife else None
        rows = slice(a, min(a + REFIT, len(z)))
        for k, q in enumerate(QS):
            m = lgb.LGBMRegressor(objective="quantile", alpha=q, n_estimators=150, learning_rate=0.03,
                                  num_leaves=4, min_child_samples=40, subsample=0.8, subsample_freq=1,
                                  colsample_bytree=0.5, reg_lambda=5.0, verbose=-1, n_jobs=1,
                                  random_state=0)
            m.fit(X[:a], z[:a], sample_weight=w)
            Q[rows, k] = m.predict(X[rows])
    return Q


def _dtw(q: np.ndarray, C: np.ndarray, band: int = 2) -> np.ndarray:
    """Dynamic-time-warping distance from path q to every row of C."""
    L, n = len(q), len(C)
    D = np.full((n, L + 1, L + 1), np.inf)
    D[:, 0, 0] = 0.0
    for i in range(1, L + 1):
        for j in range(max(1, i - band), min(L, i + band) + 1):
            cost = (q[i - 1] - C[:, j - 1]) ** 2
            D[:, i, j] = cost + np.minimum(np.minimum(D[:, i - 1, j], D[:, i, j - 1]), D[:, i - 1, j - 1])
    return np.sqrt(D[:, L, L])


def _match_quantiles(z, norm_paths, c, *, k=60, dtw=False):
    """For each week, quantiles of the outcomes of its k closest earlier weeks."""
    P = norm_paths[:, :c]
    if dtw:
        P = P[:, ::-1][:, ::4][:, ::-1]      # every 4th hour, ending at the checkpoint
    Q = np.full((len(z), len(QS)), np.nan)
    for t in range(T0, len(z)):
        d = _dtw(P[t], P[:t]) if dtw else np.sqrt(((P[:t] - P[t]) ** 2).mean(axis=1))
        near = np.argsort(d)[:k]
        Q[t] = np.quantile(z[near], QS)
    return Q


# -------------------------------------------------------------------- methods

def run(t: pd.DataFrame, paths: np.ndarray, H: int, names: list[str]) -> dict:
    """Walk-forward forecasts for the named methods.

    `t` must hold eligible finished weeks in time order, optionally followed
    by one unfinished week (y is NaN) which gets a forecast like any other.
    Returns {name: (median, ranges)} in log-return units, plus "_scale".
    """
    warnings.filterwarnings("ignore")
    y = t["y"].to_numpy()
    n = len(y)
    one, zero = np.ones(n), np.zeros(n)
    s_har = har_scale(t, H)
    z = y / s_har
    frac = H / SLOTS
    out = {"_scale": s_har}
    Xn = Xr = None
    need = set(names)

    def feats(normalised, cols=None):
        X = design(t, normalised=normalised)
        return (X[cols] if cols else X).to_numpy()

    for name in names:
        if name == "last_price":
            res = residual_ranges(y, zero, one)
        elif name == "hist_mean":
            res = residual_ranges(y, _expanding(y, np.mean), one)
        elif name == "hist_median":
            res = residual_ranges(y, _expanding(y, np.median), one)
        elif name == "momentum":
            res = residual_ranges(y, _momentum_centre(y, t["ret_prev"].to_numpy()), one)
        elif name in ("vol_20d", "atr_14d", "gvz", "gvz_sameday", "atr_gvz"):
            res = residual_ranges(y, zero, plain_scale(t, H, name))
        elif name == "atr_recent5y":
            res = residual_ranges(y, zero, plain_scale(t, H, "atr_14d"), window=260)
        elif name == "atr_recent2y":
            res = residual_ranges(y, zero, plain_scale(t, H, "atr_14d"), window=104)
        elif name == "atr_events":
            res = residual_ranges(y, zero, event_scale(t, H))
        elif name == "har_events":
            res = residual_ranges(y, zero, har_scale(t, H, extra=t[EVENTS].to_numpy(dtype=float)))
        elif name == "atr_after":
            res = residual_ranges(y, zero, event_scale(t, H, PAST, MIN_SEEN))
        elif name == "atr_events_after":
            res = residual_ranges(y, zero, event_scale(t, H, EVENTS + PAST, MIN_SEEN))
        elif name == "har_after":
            res = residual_ranges(y, zero, har_scale(t, H, extra=t[PAST].to_numpy(dtype=float), min_seen=MIN_SEEN))
        elif name == "har_events_after":
            res = residual_ranges(y, zero, har_scale(t, H, extra=t[EVENTS + PAST].to_numpy(dtype=float), min_seen=MIN_SEEN))
        elif name == "har_vix":
            res = residual_ranges(y, zero, har_scale(t, H, extra=np.log(t["vix"].to_numpy(dtype=float))))
        elif name == "har_events_vix":
            both = np.column_stack([t[EVENTS].to_numpy(dtype=float), np.log(t["vix"].to_numpy(dtype=float))])
            res = residual_ranges(y, zero, har_scale(t, H, extra=both))
        elif name == "gbm_size":
            res = residual_ranges(y, zero, size_model_scale(t, H))
        elif name == "har_gvz":
            res = residual_ranges(y, zero, har_scale(t, H, extra=np.log(t["gvz"].to_numpy())))
        elif name == "har":
            res = residual_ranges(y, zero, s_har)
        elif name == "har_5min":
            res = residual_ranges(y, zero, har_scale(t, H, fine=True))
        elif name == "har_recent5y":
            res = residual_ranges(y, zero, s_har, window=260)
        elif name == "har_decay":
            res = residual_ranges(y, zero, s_har, halflife=260)
        elif name == "har_regime":
            rank = np.array([0.5] + [np.mean(s_har[:i] <= s_har[i]) for i in range(1, n)])
            res = residual_ranges(y, zero, s_har, group=np.digitize(rank, [1 / 3, 2 / 3]))
        elif name == "har_trend_ts":
            res = residual_ranges(y, t["drift_ts104"].to_numpy() * frac, s_har)
        elif name == "har_trend_ols":
            res = residual_ranges(y, t["slope52"].to_numpy() * frac, s_har)
        elif name == "har_ridge_centre":
            Xn = feats(True) if Xn is None else Xn
            res = residual_ranges(y, _ridge_centre(z, Xn) * s_har, s_har)
        elif name == "lin_quantile":
            Xn = feats(True) if Xn is None else Xn
            res = cqr_ranges(z, s_har, _lin_quantiles(z, Xn))
        elif name == "gbm_quantile":
            Xn = feats(True) if Xn is None else Xn
            res = cqr_ranges(z, s_har, _gbm_quantiles(z, Xn))
        elif name == "gbm_recency":
            Xn = feats(True) if Xn is None else Xn
            res = cqr_ranges(z, s_har, _gbm_quantiles(z, Xn, halflife=260))
        elif name == "gbm_raw_returns":
            Xr = feats(False) if Xr is None else Xr
            res = cqr_ranges(y, one, _gbm_quantiles(y, Xr))
        elif name == "gbm_no_trajectory":
            keep = [c for c in design(t, normalised=True).columns
                    if c.startswith("ln_") or c in ("vol_5_60", "vol_wk_20", "first_friday", "yearend")]
            res = cqr_ranges(z, s_har, _gbm_quantiles(z, feats(True, keep)))
        elif name in ("path_match", "path_match_har", "path_match_dtw"):
            norm = paths / t["wscale"].to_numpy()[:, None]
            sc = t["rv_20d"].to_numpy() * np.sqrt(nominal_hours(H)) if name == "path_match" else s_har
            Q = _match_quantiles(y / sc, norm, SLOTS - H, dtw=name.endswith("dtw"))
            res = cqr_ranges(y / sc, sc, Q)
        else:
            raise KeyError(name)
        out[name] = _nest(*res)
    return out
