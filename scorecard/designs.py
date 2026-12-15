"""New designs for the statistical model: proposed, tested in the open, adopted only on evidence.

    python -m scorecard.designs daily            # forecast with the designs in testing and review them
    python -m scorecard.designs brief FILE       # write the question for the AI model, if a place is free
    python -m scorecard.designs register FILE    # check the model's answer and start testing it

A design reaches the published figures only by beating the design in use on
forecasts saved in advance, under the same test that governs every other
replacement (PROTOCOL.md). Whoever proposes a design, an AI model or the fixed
list below, only chooses settings from linear.MENU. Nothing here can stop the
daily forecasts: this module keeps its own files and runs as its own step.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import config as C
from . import data, lifecycle, linear, run_daily, scoring

H = C.HORIZON
SLOTS = 2                         # designs in testing at any one time
RECORD = "design_forecasts.csv"   # append-only, like the main record
REPORT = "DESIGNS.md"
RECORD_COLS = ["asof_date", "made_at_utc", "design", "asset", "log_vol"]
MAX_ANSWER_BYTES = 20_000
MAX_ANSWERS = 3                   # proposals taken from the model in one weekly session

# Used when the AI model is unavailable or its answer cannot be used: the
# first design here that has not been tried yet. Each is DEFAULT with the
# listed settings changed.
FIXED_LIST = [
    ({"windows": [1, 5, 10, 22, 66, 132]}, "Adds a half-year view of move sizes."),
    ({"vix_change": True}, "Adds how fast the VIX has been moving."),
    ({"market": True}, "Adds how unsettled the other markets are."),
    ({"ridge": 0.01}, "Holds the weights back slightly."),
    ({"windows": [1, 5, 10, 22, 66, 132, 252]}, "Adds half-year and one-year views of move sizes."),
    ({"train_days": 2520}, "Fits on the last ten years only."),
    ({"windows": [5, 10, 22, 66]}, "Drops the single-day move, the noisiest input."),
    ({"market": True, "vix_change": True}, "Adds both the other markets and the speed of the VIX."),
    ({"windows": [1, 5, 10, 22, 66, 132], "ridge": 0.1}, "Half-year view with the weights held back."),
    ({"train_days": 1260}, "Fits on the last five years only."),
    ({"windows": [1, 5, 22, 66, 252]}, "Swaps the 10-day input for a one-year view."),
    ({"vix": False}, "Tests whether the VIX is needed at all."),
]



# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------
def _path(name: str) -> Path:
    return C.OUT_DIR / name


def load() -> dict:
    p = _path(linear.STATE_FILE)
    return json.loads(p.read_text()) if p.exists() else {"adopted": None, "designs": [], "sessions": []}


def save(state: dict) -> None:
    C.OUT_DIR.mkdir(parents=True, exist_ok=True)
    _path(linear.STATE_FILE).write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def in_use(state: dict) -> dict:
    return linear.validate(state["adopted"]["spec"]) if state.get("adopted") else dict(linear.DEFAULT)


def testing(state: dict) -> list[dict]:
    return [d for d in state["designs"] if d["status"] == "testing"]


def tried(state: dict) -> set[str]:
    return {linear.key(linear.DEFAULT)} | {linear.key(d["spec"]) for d in state["designs"]}


def clean_text(text, limit: int = 160) -> str:
    """Free text from a model, reduced to plain characters before it is stored or shown."""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 .,;:%()'/-]", "", str(text))).strip()[:limit]


def ensure_started(state: dict, today: str) -> None:
    """Note, once, that the record now runs under the protocol version that added design testing."""
    if state.get("started"):
        return
    C.OUT_DIR.mkdir(parents=True, exist_ok=True)
    state["started"] = today
    lifecycle.log_decision(
        today, "protocol", f"version {C.PROTOCOL_VERSION}",
        "adds weekly proposals of new designs for the statistical model, tested beside it under the existing "
        "replacement test; no earlier rule changed")
    core = lifecycle.load_state()
    if core is not None and core.get("protocol_version") != C.PROTOCOL_VERSION:
        core["protocol_version"] = C.PROTOCOL_VERSION
        lifecycle.save_state(core)
    save(state)


def read_record() -> pd.DataFrame:
    p = _path(RECORD)
    if not p.exists():
        return pd.DataFrame(columns=RECORD_COLS)
    return pd.read_csv(p, dtype={"asof_date": str, "made_at_utc": str, "design": str, "asset": str})


def context(now: datetime | None = None, market=None):
    """Model inputs with the extra columns, outcomes, and the trading calendar."""
    prices, vix, _ = market or data.load_market(now)
    inputs = data.build_inputs(prices, vix)
    cal = inputs.loc[inputs["unique_id"] == C.CALENDAR_ASSET, ["ds", "date"]]
    return linear.features(inputs), data.outcomes(inputs), cal


# --------------------------------------------------------------------------
# Scoring a design on past data
# --------------------------------------------------------------------------
def past_errors(feat: pd.DataFrame, outs: pd.DataFrame, cal: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """A design's forecast errors over the same past period the main report uses."""
    cut = int(cal.loc[cal["date"] <= C.BACKTEST_TRAINED_THROUGH, "ds"].max())
    positions = range(cut + 1, int(cal["ds"].max()) - H + 1)
    rows = []
    for asset, f in feat.groupby("unique_id"):
        s = linear.forecasts(f, positions, spec)
        rows.append(pd.DataFrame({"asset": asset, "ds": s.index, "log_vol": s.values}))
    fc = pd.concat(rows, ignore_index=True).merge(
        outs[["asset", "ds", "realised_log_vol"]], on=["asset", "ds"]).merge(
        feat.rename(columns={"unique_id": "asset"})[["asset", "ds", "y"]], on=["asset", "ds"])
    fc["err"] = (fc["log_vol"] - fc["realised_log_vol"]).abs()
    fc["naive_err"] = (fc["y"] - fc["realised_log_vol"]).abs()
    return fc


def past_ratio(candidate: pd.DataFrame, base: pd.DataFrame) -> float:
    """Candidate's error divided by the base design's, on the forecasts both made."""
    both = candidate.merge(base, on=["asset", "ds"], suffixes=("", "_base"))
    return float(both["err"].mean() / both["err_base"].mean()) if len(both) else float("nan")


# --------------------------------------------------------------------------
# The question for the model
# --------------------------------------------------------------------------
def _past(d: dict) -> str:
    """'0.3% lower' or '0.1% higher': a design's error on past data against the design then in use."""
    gap = round((d["past_ratio"] - 1) * 100, 1)
    return f"{abs(gap):.1f}% {'lower' if gap <= 0 else 'higher'}"


def _result(d: dict) -> str:
    past = f"error {_past(d)} than the design in use on past data"
    return {"testing": f"{past}; now in live testing",
            "rejected": f"{past}; not tested further",
            "retired": f"{past}; dropped after live testing showed no reliable gain",
            "dropped": f"{past}; live testing ended when another design was adopted",
            "adopted": f"{past}; adopted after live testing"}[d["status"]]


def brief(state: dict, base_errors: pd.DataFrame) -> str:
    base = in_use(state)
    by_market = base_errors.groupby("asset")[["err", "naive_err"]].mean()
    overall = base_errors["err"].mean() / base_errors["naive_err"].mean()
    markets = ", ".join(f"{C.ASSETS[a]['name']} {r['err'] / r['naive_err']:.2f}" for a, r in by_market.iterrows())
    past = [f"- {json.dumps(linear.validate(d['spec']), sort_keys=True)} -> {_result(d)}" for d in state["designs"]]
    return "\n".join([
        "TASK",
        "A model forecasts how large daily price moves will be over the next 10 trading days, for 8 markets "
        "(US shares, gold, silver, oil, copper, the US dollar and the 10-year Treasury yield). It is a linear "
        "regression in logs, fitted separately for each market and refitted every day.",
        "",
        "SETTINGS YOU CAN CHOOSE",
        '- "windows": which past periods of move size to use as inputs. Any selection from '
        f"{linear.MENU['windows']} trading days, at least one.",
        '- "vix": true or false. Use the level of the VIX, the expected volatility of US shares.',
        '- "vix_change": true or false. Use the change in the VIX over the last 5 days.',
        '- "market": true or false. Use how unsettled the other seven markets are compared with their own norm.',
        f'- "ridge": one of {linear.MENU["ridge"]}. 0 is ordinary least squares; larger pulls the weights toward zero.',
        '- "train_days": null, 1260 or 2520. null fits on all history; a number fits on only that many recent days.',
        "",
        "IN USE NOW",
        json.dumps(base, sort_keys=True),
        f"Its error on 2022 to 2026 was {overall:.2f} of a naive forecast's (lower is better). By market: {markets}.",
        "",
        "ALREADY TRIED",
        *(past or ["- nothing yet"]),
        "",
        "YOUR JOB",
        "Propose ONE combination of settings that you expect to forecast better. It must differ in at least one "
        "setting from the design under IN USE NOW and from every design under ALREADY TRIED. Reply with one JSON "
        'object that has exactly these keys: "windows", "vix", "vix_change", "market", "ridge", "train_days" and '
        '"reason" (one short sentence saying why). Small changes are easier to judge: prefer changing one or two '
        "settings from the design in use, and use what ALREADY TRIED shows about what did not work.",
    ]) + "\n"


# --------------------------------------------------------------------------
# Taking a proposal in
# --------------------------------------------------------------------------
def _from_model(answer, state: dict) -> tuple[dict | None, str, str]:
    """(design, reason, what went wrong) from a model's answer."""
    if not isinstance(answer, dict):
        return None, "", "no usable answer"
    reason = clean_text(answer.get("reason", ""))
    try:
        spec = linear.validate({k: v for k, v in answer.items() if k in linear.MENU})
    except ValueError as exc:
        return None, reason, f"answer off the menu ({exc})"
    if linear.key(spec) in tried(state):
        return None, reason, "answer repeats a design already tried"
    return spec, reason, ""


def _from_list(state: dict) -> tuple[dict | None, str]:
    for changes, reason in FIXED_LIST:
        spec = linear.validate({**linear.DEFAULT, **changes})
        if linear.key(spec) not in tried(state):
            return spec, reason
    return None, ""


def register(state: dict, answer, model: str, feat: pd.DataFrame, outs: pd.DataFrame, cal: pd.DataFrame,
             today: str, fallback: bool = True) -> dict | None:
    """Turn one proposal into a design in testing, or a logged rejection.

    With `fallback`, an answer that cannot be used is replaced by the next
    design from the fixed list; without it, the answer is only noted.
    """
    ensure_started(state, today)
    if len(testing(state)) >= SLOTS:
        print("Both testing places are taken; nothing to do.", file=sys.stderr)
        return None
    spec, reason, problem = _from_model(answer, state)
    proposer = f"AI model ({clean_text(model, 40)})" if spec else "fixed list"
    session = {"date": today, "model": clean_text(model, 40), "outcome": problem or "answer used"}
    if spec is None and fallback:
        spec, reason = _from_list(state)
        session["outcome"] += "; next design from the fixed list used" if spec else "; fixed list exhausted"
    state.setdefault("sessions", []).append(session)
    if spec is None:
        save(state)
        return None

    base = in_use(state)
    ratio = past_ratio(past_errors(feat, outs, cal, spec), past_errors(feat, outs, cal, base))
    ok = ratio <= 1.0
    entry = {
        "id": f"d{len(state['designs']) + 1:03d}", "proposed": today, "proposer": proposer, "reason": reason,
        "spec": spec, "past_ratio": round(ratio, 4), "status": "testing" if ok else "rejected", "blocks_checked": 0,
        "result": "",
    }
    state["designs"].append(entry)
    save(state)
    lifecycle.log_decision(
        today, "design", f"{'start testing' if ok else 'reject'} {entry['id']}",
        f"proposed by {proposer}; on past data its error was {_past(entry)} than the design in use; "
        f"{linear.describe(spec)}")
    return entry


# --------------------------------------------------------------------------
# Daily: forecast with the designs in testing, then review them
# --------------------------------------------------------------------------
def compare(state: dict, record: pd.DataFrame, cal: pd.DataFrame, outs: pd.DataFrame) -> dict:
    """Each design in testing against the design in use, on the forecasts both made.

    The design in use is judged on its forecasts of record in the main file.
    """
    main = run_daily.read_forecasts(lifecycle.paths()["forecasts"])
    live = scoring.score(run_daily.with_positions(main, cal), outs)
    incumbent = live[(live["entrant"] == "simple") & (live["role"] == "model")]
    mine = run_daily.with_positions(record, cal).merge(
        outs[["asset", "ds", "realised_log_vol"]], on=["asset", "ds"])
    mine["abs_log_err"] = (mine["log_vol"] - mine["realised_log_vol"]).abs()
    return {d["id"]: scoring.block_test(incumbent, mine[mine["design"] == d["id"]]) for d in testing(state)}


def daily(now: datetime | None = None, market=None) -> dict:
    now = now or datetime.now(timezone.utc)
    state = load()
    feat, outs, cal = context(now, market)
    asof = cal["date"].max().strftime("%Y-%m-%d")
    last = int(cal["ds"].max())
    ensure_started(state, asof)

    record = read_record()
    late = not run_daily.on_time(asof, now) and os.environ.get("SCORECARD_ALLOW_LATE") != "true"
    made = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    new = []
    for d in testing(state):
        if late or ((record["design"] == d["id"]) & (record["asof_date"] == asof)).any():
            continue
        spec = linear.validate(d["spec"])
        for asset, f in feat.groupby("unique_id"):
            s = linear.forecasts(f, [last], spec)
            if len(s):
                new.append({"asof_date": asof, "made_at_utc": made, "design": d["id"], "asset": asset,
                            "log_vol": round(float(s.iloc[0]), 5)})
    if new:
        p = _path(RECORD)
        pd.DataFrame(new, columns=RECORD_COLS).to_csv(p, mode="a", header=not p.exists(), index=False)
        record = read_record()
        print(f"Saved {len(new)} design forecasts for {asof}.", flush=True)

    changed, progress = False, compare(state, record, cal, outs)
    for d in testing(state):
        t = progress[d["id"]]
        if t["blocks"] <= d["blocks_checked"]:
            continue
        d["blocks_checked"], changed = t["blocks"], True
        evidence = lifecycle._evidence(t)
        if t["blocks"] >= C.MIN_BLOCKS and t["p"] < C.ALPHA:
            previous = state["adopted"]["id"] if state.get("adopted") else "the first design"
            lifecycle.log_decision(asof, "simple", f"adopt design {d['id']} over {previous}", evidence)
            d["status"], d["result"] = "adopted", evidence
            state["adopted"] = {"id": d["id"], "spec": d["spec"], "since": asof}
            for other in testing(state):
                other["status"], other["result"] = "dropped", f"design {d['id']} was adopted on {asof}"
                lifecycle.log_decision(asof, "design", f"stop testing {other['id']}",
                                       f"it was being compared with a design no longer in use ({d['id']} adopted)")
            break
        if t["blocks"] >= C.MAX_BLOCKS:
            lifecycle.log_decision(asof, "design", f"retire {d['id']}", evidence)
            d["status"], d["result"] = "retired", evidence
    if changed:
        save(state)
    _path(REPORT).write_text(report(state, progress, asof))
    return state


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
def report(state: dict, progress: dict, asof: str) -> str:
    using = state.get("adopted")
    lines = [
        "# New designs for the statistical model",
        "",
        f"Updated after the US close of {asof}. Rules: [scorecard/PROTOCOL.md](../../scorecard/PROTOCOL.md).",
        "",
        "Once a week, if a testing place is free, a small open AI model is asked to propose a new set of settings "
        "for the statistical model. It can only choose from a fixed menu. If it is unavailable or its answer "
        "cannot be used, the next design from a fixed list is taken. A proposal that is no better than the design "
        "in use on past data is turned down. One that passes forecasts every day beside the design in use, and "
        "replaces it only if it is reliably more accurate on forecasts saved in advance.",
        "",
        "## In use",
        "",
        (f"Design {using['id']}, adopted {using['since']}. " + linear.describe(using["spec"])) if using
        else "The first design, in use since the record began. " + linear.describe(linear.DEFAULT),
        "",
        "## In testing",
        "",
    ]
    active = testing(state)
    if active:
        lines += ["| Design | Proposed | By | What it does | Error on past data, against the design in use | Days compared | So far |",
                  "|---|---|---|---|---|---|---|"]
        for d in active:
            t = progress.get(d["id"], {"days": 0, "blocks": 0, "gain": float("nan"), "p": float("nan")})
            so_far = "no scored days yet" if not t["days"] else lifecycle._evidence(t)
            lines.append(f"| {d['id']} | {d['proposed']} | {d['proposer']} | {linear.describe(d['spec'])} "
                         f"{d['reason']} | {_past(d)} | {t['days']} | {so_far} |")
    else:
        lines.append("None at the moment.")
    done = [d for d in state["designs"] if d["status"] != "testing"]
    lines += ["", "## Tried before", ""]
    if done:
        lines += ["| Design | Proposed | By | What it does | Error on past data, against the design in use | Outcome |",
                  "|---|---|---|---|---|---|"]
        outcome = {"rejected": "turned down: no better on past data", "retired": "dropped after live testing",
                   "dropped": "testing ended when another design was adopted", "adopted": "adopted"}
        for d in reversed(done):
            detail = f" ({d['result']})" if d.get("result") else ""
            lines.append(f"| {d['id']} | {d['proposed']} | {d['proposer']} | {linear.describe(d['spec'])} | "
                         f"{_past(d)} | {outcome[d['status']]}{detail} |")
    else:
        lines.append("Nothing yet.")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------
def _tell_workflow(name: str, value: str) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a") as f:
            f.write(f"{name}={value}\n")
    print(f"{name}={value}", flush=True)


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    if command == "daily":
        daily()
    elif command == "brief" and len(argv) > 2:
        state = load()
        due = len(testing(state)) < SLOTS
        if due:
            feat, outs, cal = context()
            Path(argv[2]).write_text(brief(state, past_errors(feat, outs, cal, in_use(state))))
            seen = [dict(linear.DEFAULT)] + [linear.validate(d["spec"]) for d in state["designs"]]
            Path(argv[2]).with_name("tried.json").write_text(json.dumps(seen))
        _tell_workflow("due", "true" if due else "false")
    elif command == "register" and len(argv) > 2:
        answers, model = [], ""
        try:
            raw = Path(argv[2]).read_bytes()[:MAX_ANSWER_BYTES]
            proposal = json.loads(raw.decode(errors="replace"))
            answers, model = list(proposal.get("answers") or [])[:MAX_ANSWERS], str(proposal.get("model", ""))
        except Exception as exc:
            print(f"The model's answers could not be read ({type(exc).__name__}).", file=sys.stderr)
        state = load()
        feat, outs, cal = context()
        today = cal["date"].max().strftime("%Y-%m-%d")
        # Each answer is screened in turn until the testing places are full. The
        # fixed list is used once, and only if no answer from the model could be used.
        entries = [register(state, answer, model, feat, outs, cal, today, fallback=False) for answer in answers]
        if not any(entries):
            entries.append(register(state, None, model, feat, outs, cal, today))
        for entry in entries:
            if entry:
                print(f"{entry['id']}: {entry['status']} ({_past(entry)} on past data), proposed by {entry['proposer']}")
        if not any(entries):
            print("No design was registered.")
        state = load()
        _path(REPORT).write_text(report(state, compare(state, read_record(), cal, outs), today))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
