"""Which model is in use, which is being tested, and when one replaces another.

Each neural model has a champion (its forecast of record) and, at any time,
one challenger: the same model retrained on newer data, forecasting beside the
champion without being used. A challenger takes over only after it has beaten
the champion on forecasts made after it was trained. One that has not done so
by the deadline is dropped and a fresh one starts. Nothing is replaced because
of its age or because a calendar says so.

The same test decides which method supplies the published range.
"""
from __future__ import annotations

import json
import shutil

import numpy as np
import pandas as pd

from . import config as C
from . import entrants, linear, scoring

H = C.HORIZON


def paths():
    out = C.OUT_DIR
    return {
        "state": out / "state.json",
        "backtest": out / "backtest.parquet",
        "forecasts": out / "forecasts.csv",
        "scores": out / "scores.csv",
        "decisions": out / "decisions.csv",
        "evidence": out / "level_evidence.csv",
        "report": out / "SCORECARD.md",
        "models": out / "models",
    }


def model_dir(arch: str, version: str):
    return paths()["models"] / arch / version


def load_state() -> dict | None:
    p = paths()["state"]
    return json.loads(p.read_text()) if p.exists() else None


def save_state(state: dict) -> None:
    paths()["state"].write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def log_decision(date: str, subject: str, decision: str, evidence: str) -> None:
    p = paths()["decisions"]
    row = pd.DataFrame([{"date": date, "subject": subject, "decision": decision, "evidence": evidence}])
    row.to_csv(p, mode="a", header=not p.exists(), index=False)


def _calendar(inputs: pd.DataFrame) -> pd.DataFrame:
    return inputs.loc[inputs["unique_id"] == C.CALENDAR_ASSET, ["ds", "date"]]


def base_forecasts(inputs: pd.DataFrame, positions) -> pd.DataFrame:
    """naive, average and simple for every asset at the given positions.

    The simple model uses the design the record started with, unless a later
    design has been adopted after live testing (see designs.py).
    """
    positions = list(positions)
    adopted = linear.adopted()
    frame = linear.features(inputs) if adopted else inputs
    rows = []
    for asset, f in frame.groupby("unique_id"):
        f = f.sort_values("ds")
        simple = linear.forecasts(f, positions, adopted["spec"]) if adopted else entrants.simple(f, positions)
        for name, series in (("naive", entrants.naive(f)), ("average", entrants.average(f)),
                             ("simple", simple)):
            s = series.reindex(positions).dropna()
            rows.append(pd.DataFrame({"asset": asset, "ds": s.index, "entrant": name, "log_vol": s.values}))
    return pd.concat(rows, ignore_index=True)


def with_adopted_history(history: pd.DataFrame, inputs: pd.DataFrame, outcomes: pd.DataFrame) -> pd.DataFrame:
    """Replace the simple model's past forecasts with the adopted design's own.

    A range is scaled by how a method's past forecasts turned out. After a
    design is adopted, that history has to be the new design's, worked out
    day by day from the start of the data, not its predecessor's.
    """
    own = base_forecasts(inputs, sorted(inputs["ds"].unique()))
    own = own[own["entrant"] == "simple"].merge(
        outcomes[["asset", "ds", "realised_move"]], on=["asset", "ds"], how="left").assign(role="model")
    return pd.concat([history[history["entrant"] != "simple"], own[list(history.columns)]], ignore_index=True)


def add_blend(rows: pd.DataFrame) -> pd.DataFrame:
    """Append the blend, built from simple and the neural forecasts of record."""
    wide = rows.pivot_table(index=["asset", "ds"], columns="entrant", values="log_vol")
    need = ["simple"] + C.NEURAL
    if any(c not in wide.columns for c in need):
        return rows
    wide = wide.dropna(subset=need)
    b = entrants.blend(wide["simple"], [wide[a] for a in C.NEURAL])
    return pd.concat([rows, b.rename("log_vol").reset_index().assign(entrant="blend")], ignore_index=True)


def _role(entrant: str) -> str:
    return "baseline" if entrant in C.BASELINES else "champion" if entrant in C.NEURAL else "model"


# --------------------------------------------------------------------------
# First run
# --------------------------------------------------------------------------
def bootstrap(inputs: pd.DataFrame, outcomes: pd.DataFrame, today: str) -> dict:
    """Train the first champions on old data and score them on everything since.

    The champions see nothing after BACKTEST_TRAINED_THROUGH, so every
    forecast in the backtest is for a day the models had not seen. That
    history sets the first ranges and picks the method published on day one.
    """
    cal = _calendar(inputs)
    cut_date = C.BACKTEST_TRAINED_THROUGH
    cut = int(cal.loc[cal["date"] <= cut_date, "ds"].max())
    last = int(cal["ds"].max())
    positions = range(cut + 1, last - H + 1)
    version = pd.Timestamp(cal.loc[cal["ds"] == cut, "date"].iloc[0]).strftime("%Y-%m-%d")

    rows = [base_forecasts(inputs, positions)]
    slots = {}
    for arch in C.NEURAL:
        print(f"  training {arch} on data through {version}", flush=True)
        nf = entrants.train(arch, inputs, cut)
        entrants.save(nf, model_dir(arch, version))
        rows.append(entrants.predict(nf, inputs, positions).assign(entrant=arch))
        slots[arch] = {"champion": {"version": version, "since": today}, "challenger": None}
    bt = add_blend(pd.concat(rows, ignore_index=True))

    bt = bt.merge(outcomes, on=["asset", "ds"], how="inner")
    bt = scoring.add_ranges(bt, bt)
    bt = bt.merge(cal.rename(columns={"date": "asof_date"}), on="ds")
    bt["abs_log_err"] = (bt["log_vol"] - bt["realised_log_vol"]).abs()
    ok = bt["range_lo"].notna()
    bt["inside"] = np.where(ok, ((bt["realised_move"] >= bt["range_lo"]) &
                                 (bt["realised_move"] <= bt["range_hi"])).astype(float), np.nan)
    bt["role"] = bt["entrant"].map(_role)
    bt["version"] = np.where(bt["entrant"].isin(C.NEURAL), version, "")
    bt.to_parquet(paths()["backtest"], index=False)

    table = scoring.summarise(bt).set_index("entrant")
    best = table["vs_naive"].idxmin()
    state = {
        "protocol_version": C.PROTOCOL_VERSION,
        "started": today,
        "published": {"entrant": best, "since": today, "blocks_checked": 0},
        "slots": slots,
    }
    log_decision(today, "published", f"start with {best}",
                 f"lowest error in the backtest ({table.loc[best, 'vs_naive']:.3f} of naive's, "
                 f"{int(table.loc[best, 'days'])} days)")
    for arch in C.NEURAL:
        log_decision(today, arch, f"champion {version}",
                     f"first version; backtest error {table.loc[arch, 'vs_naive']:.3f} of naive's")
    save_state(state)
    return state


# --------------------------------------------------------------------------
# Daily review
# --------------------------------------------------------------------------
def _evidence(t: dict) -> str:
    p = "n/a" if np.isnan(t["p"]) else f"{t['p']:.3f}"
    return f"{t['days']} forecast days, {t['blocks']} blocks, error {-t['gain'] * 100:+.1f}%, p={p}"


def review(state: dict, live_scored: pd.DataFrame, inputs: pd.DataFrame, today: str) -> dict:
    """Apply the replacement rules, then make sure every model has a challenger."""
    cal = _calendar(inputs)
    last = int(cal["ds"].max())

    for arch in C.NEURAL:
        slot = state["slots"][arch]
        ch = slot["challenger"]
        if ch:
            mine = live_scored[live_scored["entrant"] == arch]
            t = scoring.block_test(mine[mine["role"] == "champion"],
                                   mine[(mine["role"] == "challenger") & (mine["version"] == ch["version"])])
            if t["blocks"] > ch["blocks_checked"]:
                ch["blocks_checked"] = t["blocks"]
                old = slot["champion"]["version"]
                if t["blocks"] >= C.MIN_BLOCKS and t["p"] < C.ALPHA:
                    log_decision(today, arch, f"promote {ch['version']} over {old}", _evidence(t))
                    shutil.rmtree(model_dir(arch, old), ignore_errors=True)
                    slot["champion"] = {"version": ch["version"], "since": today}
                    slot["challenger"] = None
                elif t["blocks"] >= C.MAX_BLOCKS:
                    log_decision(today, arch, f"retire challenger {ch['version']}, keep {old}", _evidence(t))
                    shutil.rmtree(model_dir(arch, ch["version"]), ignore_errors=True)
                    slot["challenger"] = None
        if slot["challenger"] is None and today != slot["champion"]["version"]:
            print(f"  training a new {arch} challenger on data through {today}", flush=True)
            entrants.save(entrants.train(arch, inputs, last), model_dir(arch, today))
            slot["challenger"] = {"version": today, "born": today, "blocks_checked": 0}
            log_decision(today, arch, f"start testing {today}",
                         f"retrained on data through {today}; runs beside {slot['champion']['version']}")

    pub = state["published"]
    off = scoring.official(live_scored)
    incumbent = off[off["entrant"] == pub["entrant"]]
    tests = {e: scoring.block_test(incumbent, off[off["entrant"] == e])
             for e in C.ENTRANTS if e != pub["entrant"]}
    blocks = max((t["blocks"] for t in tests.values()), default=0)
    if blocks > pub["blocks_checked"]:
        pub["blocks_checked"] = blocks
        winners = {e: t for e, t in tests.items() if t["blocks"] >= C.MIN_BLOCKS and t["p"] < C.ALPHA}
        if winners:
            best = min(winners, key=lambda e: winners[e]["p"])
            log_decision(today, "published", f"switch from {pub['entrant']} to {best}", _evidence(winners[best]))
            state["published"] = {"entrant": best, "since": today, "blocks_checked": blocks}
    save_state(state)
    return state


# --------------------------------------------------------------------------
# Today's forecasts
# --------------------------------------------------------------------------
def todays_forecasts(state: dict, inputs: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Every entrant's forecast from the latest close, with ranges for the forecasts of record.

    `history` is each method's past forecasts with outcomes (backtest plus the
    live record); it sets how wide the ranges are.
    """
    last = int(inputs["ds"].max())
    rows = [base_forecasts(inputs, [last]).assign(version="")]
    adopted = linear.adopted()
    if adopted:
        rows[0].loc[rows[0]["entrant"] == "simple", "version"] = adopted["id"]
    testing = []
    for arch in C.NEURAL:
        slot = state["slots"][arch]
        v = slot["champion"]["version"]
        rows.append(entrants.predict(entrants.load(model_dir(arch, v)), inputs, [last]).assign(entrant=arch, version=v))
        ch = slot["challenger"]
        if ch:
            p = entrants.predict(entrants.load(model_dir(arch, ch["version"])), inputs, [last])
            testing.append(p.assign(entrant=arch, version=ch["version"], role="challenger"))
    rec = add_blend(pd.concat(rows, ignore_index=True))
    rec["version"] = rec["version"].fillna("")
    rec["role"] = rec["entrant"].map(_role)
    rec = scoring.add_ranges(rec, scoring.official(history))
    if testing:
        rec = pd.concat([rec] + testing, ignore_index=True)
    return rec
