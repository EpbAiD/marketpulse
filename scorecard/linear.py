"""The statistical model with its settings written out, so other designs can be tested against it.

A design is a set of choices from a fixed menu (MENU). DEFAULT is the design
the record started with; with it, `forecasts` returns exactly what
entrants.simple returns. Nothing here knows who proposed a design.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import config as C

H = C.HORIZON

# Every setting a design may choose, and the values allowed for it.
MENU = {
    "windows": [1, 5, 10, 22, 66, 132, 252],   # past periods of move size used as inputs, in trading days
    "vix": [True, False],                       # the level of the VIX
    "vix_change": [True, False],                # the change in the VIX over the last 5 days
    "market": [True, False],                    # how unsettled the other markets are, against their own norm
    "ridge": [0.0, 0.01, 0.1, 1.0],             # how strongly the weights are pulled toward zero
    "train_days": [None, 1260, 2520],           # fit on all history, or only the last 5 or 10 years
}
DEFAULT = {"windows": [1, 5, 10, 22, 66], "vix": True, "vix_change": False, "market": False,
           "ridge": 0.0, "train_days": None}
_WINDOW_COLUMN = {1: "rv1", 5: "rv5", 10: "y", 22: "rv22", 66: "rv66", 132: "rv132", 252: "rv252"}
STATE_FILE = "designs.json"


def validate(spec) -> dict:
    """A clean copy of a design, or ValueError if anything is off the menu."""
    if not isinstance(spec, dict):
        raise ValueError("a design must be a set of named settings")
    unknown = set(spec) - set(MENU)
    if unknown:
        raise ValueError(f"settings not on the menu: {sorted(unknown)}")
    clean = dict(DEFAULT)
    clean.update(spec)
    windows = clean["windows"]
    if (not isinstance(windows, list) or not windows or any(isinstance(w, bool) or not isinstance(w, int) for w in windows)
            or any(w not in MENU["windows"] for w in windows) or len(set(windows)) != len(windows)):
        raise ValueError("windows must be a list of different values from the menu")
    clean["windows"] = sorted(windows)
    for name in ("vix", "vix_change", "market"):
        if not isinstance(clean[name], bool):
            raise ValueError(f"{name} must be true or false")
    ridge = clean["ridge"]
    if isinstance(ridge, bool) or not isinstance(ridge, (int, float)) or float(ridge) not in MENU["ridge"]:
        raise ValueError("ridge must be one of the values on the menu")
    clean["ridge"] = float(ridge)
    days = clean["train_days"]
    if days is not None and (isinstance(days, bool) or not isinstance(days, int) or days not in MENU["train_days"]):
        raise ValueError("train_days must be one of the values on the menu")
    return clean


def key(spec: dict) -> str:
    """One spelling per design, for telling whether two are the same."""
    return json.dumps(validate(spec), sort_keys=True)


def describe(spec: dict) -> str:
    spec = validate(spec)
    parts = ["move sizes over the last " + ", ".join(str(w) for w in spec["windows"]) + " days"]
    if spec["vix"]:
        parts.append("the VIX")
    if spec["vix_change"]:
        parts.append("the 5-day change in the VIX")
    if spec["market"]:
        parts.append("how unsettled the other markets are")
    text = "Uses " + "; ".join(parts) + "."
    if spec["ridge"]:
        text += f" Weights held back (strength {spec['ridge']:g})."
    if spec["train_days"]:
        text += f" Fitted on the last {spec['train_days'] // 252} years only."
    return text


def columns(spec: dict) -> list[str]:
    cols = [_WINDOW_COLUMN[w] for w in spec["windows"]]
    for name, col in (("vix", "vix"), ("vix_change", "vix5"), ("market", "mkt")):
        if spec[name]:
            cols.append(col)
    return cols


def features(inputs: pd.DataFrame) -> pd.DataFrame:
    """The model inputs plus the extra columns some designs use.

    Every added column on a given day is built from that day and earlier
    days only. The longer windows are empty until enough history exists.
    """
    frames = []
    for _, f in inputs.groupby("unique_id", sort=False):
        f = f.sort_values("ds").copy()
        squared = np.exp(2 * f["rv1"])
        for n in (132, 252):
            f[f"rv{n}"] = 0.5 * np.log(squared.rolling(n).mean())
        f["vix5"] = f["vix"] - f["vix"].shift(5)
        f["_gap"] = f["rv22"] - f["rv22"].rolling(C.RISK_WINDOW, min_periods=250).mean()
        frames.append(f)
    full = pd.concat(frames, ignore_index=True)
    wide = full.pivot(index="ds", columns="unique_id", values="_gap")
    others = (wide.sum(axis=1, skipna=False).values[:, None] - wide.values) / max(wide.shape[1] - 1, 1)
    mkt = pd.DataFrame(others, index=wide.index, columns=wide.columns).reset_index().melt(
        id_vars="ds", var_name="unique_id", value_name="mkt")
    return full.drop(columns="_gap").merge(mkt, on=["unique_id", "ds"], how="left")


def forecasts(f: pd.DataFrame, positions, spec: dict) -> pd.Series:
    """One asset's forecasts from a design, at each calendar position asked for.

    For a forecast made on day t the fit uses only rows whose 10-day outcome
    had finished by t, the same rule as entrants.simple.
    """
    f = f.sort_values("ds")
    ds = f["ds"].values
    X = f[columns(spec)].values.astype(float)
    y = f["y"].values
    usable = ~np.isnan(X).any(axis=1)
    out = {}
    for t in positions:
        i = int(np.searchsorted(ds, t))
        if i >= len(ds) or ds[i] != t or not usable[i]:
            continue
        n = i - H + 1                          # rows 0..n-1 have outcomes y[H..H+n-1]
        if n <= 0:
            continue
        rows = np.flatnonzero(usable[:n])
        if spec["train_days"]:
            rows = rows[rows >= n - spec["train_days"]]
        if len(rows) < C.SIMPLE_MIN_TRAIN:
            continue
        A, b = X[rows], y[rows + H]
        if spec["ridge"] == 0:
            beta, *_ = np.linalg.lstsq(np.column_stack([np.ones(len(rows)), A]), b, rcond=None)
            out[t] = float(np.concatenate([[1.0], X[i]]) @ beta)
        else:
            centre, spread = A.mean(axis=0), A.std(axis=0)
            spread[spread == 0] = 1.0
            Z = (A - centre) / spread
            w = np.linalg.solve(Z.T @ Z + spec["ridge"] * len(rows) * np.eye(Z.shape[1]), Z.T @ (b - b.mean()))
            out[t] = float(b.mean() + ((X[i] - centre) / spread) @ w)
    return pd.Series(out, dtype=float)


def adopted() -> dict | None:
    """The design adopted in place of DEFAULT, as {"id", "spec", "since"}, or None.

    Read by the daily job on every run, so any problem with the file means
    "nothing adopted" and the job carries on with the default design.
    """
    path = C.OUT_DIR / STATE_FILE
    if not path.exists():
        return None
    try:
        found = json.loads(path.read_text()).get("adopted")
        return {"id": str(found["id"]), "spec": validate(found["spec"]), "since": str(found["since"])} if found else None
    except Exception as exc:
        print(f"WARNING: {path} could not be used ({type(exc).__name__}); forecasting with the first design.", flush=True)
        return None
