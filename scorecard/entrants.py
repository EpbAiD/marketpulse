"""The forecasting methods that compete on the scorecard.

Every method answers the same question for one asset on one day: what will
the typical daily move be over the next 10 trading days? All answers are in
logs. Each uses only what was known at that day's close.
"""
from __future__ import annotations

import logging
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C

H = C.HORIZON
SIMPLE_X = ["rv1", "rv5", "y", "rv22", "rv66", "vix"]


# --------------------------------------------------------------------------
# Baselines and the simple model
# --------------------------------------------------------------------------
def naive(f: pd.DataFrame) -> pd.Series:
    """The next 10 days will be like the last 10."""
    return pd.Series(f["y"].values, index=f["ds"].values)


def average(f: pd.DataFrame) -> pd.Series:
    """The next 10 days will be like the average of the last five years."""
    mean = f["y"].rolling(C.AVERAGE_WINDOW, min_periods=C.SIMPLE_MIN_TRAIN).mean()
    return pd.Series(mean.values, index=f["ds"].values)


def simple(f: pd.DataFrame, positions) -> pd.Series:
    """Linear model on recent move sizes and the VIX, refitted for every day.

    For a forecast made on day t the fit uses only rows whose 10-day outcome
    had finished by t.
    """
    f = f.sort_values("ds")
    ds = f["ds"].values
    X = np.column_stack([np.ones(len(f)), f[SIMPLE_X].values])
    y = f["y"].values
    out = {}
    for t in positions:
        i = int(np.searchsorted(ds, t))
        if i >= len(ds) or ds[i] != t:
            continue
        n = i - H + 1                      # rows 0..i-H have outcomes y[H..i]
        if n < C.SIMPLE_MIN_TRAIN:
            continue
        beta, *_ = np.linalg.lstsq(X[:n], y[H:H + n], rcond=None)
        out[t] = float(X[i] @ beta)
    return pd.Series(out, dtype=float)


# --------------------------------------------------------------------------
# Neural models
# --------------------------------------------------------------------------
def _quiet():
    warnings.filterwarnings("ignore")
    for name in ("pytorch_lightning", "lightning_fabric", "lightning", "neuralforecast"):
        logging.getLogger(name).setLevel(logging.ERROR)


def make_model(arch: str, overrides: dict | None = None):
    from neuralforecast.losses.pytorch import MAE
    from neuralforecast.models import NBEATSx, NHITS, PatchTST

    common = dict(
        h=H, loss=MAE(), max_steps=900, early_stop_patience_steps=6, val_check_steps=50,
        scaler_type="standard", random_seed=1, accelerator="cpu",
        enable_progress_bar=False, enable_model_summary=False, logger=False,
        enable_checkpointing=False,
    )
    # Three layers of 128 units keep each saved model near 1 MB. The library
    # default (512) gave files ten times larger and no better forecasts here.
    compact = [[128, 128]] * 3
    specs = {
        "nhits": (NHITS, dict(input_size=60, hist_exog_list=C.EXOG, mlp_units=compact)),
        "nbeatsx": (NBEATSx, dict(input_size=70, hist_exog_list=C.EXOG, mlp_units=compact)),
        "patchtst": (PatchTST, dict(input_size=60)),
    }
    cls, own = specs[arch]
    return cls(**{**common, **own, **(overrides or {})})


def train(arch: str, inputs: pd.DataFrame, through_ds: int, overrides: dict | None = None):
    """Fit one model on all assets together, using days up to `through_ds`.

    The most recent VAL_SIZE of those days decide when training stops, so
    they shape the model less than the days before them.
    """
    from neuralforecast import NeuralForecast

    _quiet()
    df = inputs.loc[inputs["ds"] <= through_ds, ["unique_id", "ds", "y"] + C.EXOG]
    nf = NeuralForecast(models=[make_model(arch, overrides)], freq=1)
    nf.fit(df.reset_index(drop=True), val_size=C.VAL_SIZE)
    return nf


def save(nf, path: Path) -> None:
    nf.save(str(path), overwrite=True, save_dataset=False)


_TRUSTED_MODULES = ("lightning_fabric.", "pytorch_lightning.", "neuralforecast.", "torch.", "collections.")


def load(path: Path):
    """Load a saved model without switching off torch's safe loading.

    torch refuses any class in a checkpoint that is not on its allow-list.
    The settings stored with a model name a few library classes, so those are
    allowed one by one, and only when they come from the libraries below.
    """
    import importlib
    import re

    import torch
    from neuralforecast import NeuralForecast

    _quiet()
    allowed = []
    for _ in range(25):
        try:
            with torch.serialization.safe_globals(allowed):
                return NeuralForecast.load(str(path))
        except Exception as exc:
            named = re.search(r"GLOBAL ([\w.]+) was not an allowed", str(exc))
            if not named or not named.group(1).startswith(_TRUSTED_MODULES):
                raise
            module, name = named.group(1).rsplit(".", 1)
            allowed.append(getattr(importlib.import_module(module), name))
    raise RuntimeError(f"could not load the model in {path}")


def predict(nf, inputs: pd.DataFrame, positions) -> pd.DataFrame:
    """Forecasts from a fitted model for every asset at each day in `positions`.

    Each (asset, day) is handed to the model as its own short series ending
    on that day, so the model cannot see anything later, and one call covers
    one day or a thousand.
    """
    _quiet()
    L = C.PREDICT_WINDOW
    cols = ["y"] + C.EXOG
    positions = np.asarray(sorted(positions), dtype=int)
    parts = []
    for asset, f in inputs.groupby("unique_id"):
        f = f.sort_values("ds")
        ds0 = int(f["ds"].iloc[0])
        if (np.diff(f["ds"].values) != 1).any():
            raise ValueError(f"{asset}: calendar positions are not consecutive")
        ok = positions[(positions - ds0 >= L - 1) & (positions - ds0 < len(f))]
        if not len(ok):
            continue
        idx = (ok - ds0)[:, None] - (L - 1) + np.arange(L)[None, :]
        block = pd.DataFrame(f[cols].values[idx].reshape(-1, len(cols)), columns=cols)
        block["ds"] = (ok[:, None] - (L - 1) + np.arange(L)[None, :]).ravel()
        block["unique_id"] = np.repeat([f"{asset}|{t}" for t in ok], L)
        parts.append(block)
    if not parts:
        return pd.DataFrame(columns=["asset", "ds", "log_vol"])
    out = nf.predict(df=pd.concat(parts, ignore_index=True))
    if "unique_id" not in out.columns:
        out = out.reset_index()
    value = [c for c in out.columns if c not in ("unique_id", "ds")][0]
    last = out.sort_values("ds").groupby("unique_id", as_index=False).tail(1)
    split = last["unique_id"].str.split("|", expand=True)
    return pd.DataFrame({
        "asset": split[0].values,
        "ds": split[1].astype(int).values,
        "log_vol": last[value].astype(float).values,
    })


def blend(simple_log_vol: pd.Series, neural_log_vols: list[pd.Series]) -> pd.Series:
    """Half the simple model, half the average of the neural models."""
    return 0.5 * simple_log_vol + 0.5 * sum(neural_log_vols) / len(neural_log_vols)
