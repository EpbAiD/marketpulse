"""Daily job: score what has finished, review the models, save today's forecasts.

    python -m scorecard.run_daily

Safe to run more than once a day: a day's forecasts are saved once and never
rewritten.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import config as C
from . import data, lifecycle, linear, report, scoring

RECORD_COLS = ["asof_date", "made_at_utc", "asset", "entrant", "role", "version", "log_vol", "vol",
               "range_lo", "range_hi", "usual_vol", "asof_close", "stale_days"]
SCORE_COLS = ["asof_date", "asset", "entrant", "role", "version", "log_vol", "range_lo", "range_hi",
              "usual_vol", "end_date", "realised_log_vol", "realised_move", "realised_low", "abs_log_err",
              "inside"]


def read_forecasts(path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=RECORD_COLS)
    text = {c: str for c in ("asof_date", "made_at_utc", "asset", "entrant", "role", "version")}
    return pd.read_csv(path, dtype=text, keep_default_na=False, na_values={
        c: [""] for c in ("log_vol", "vol", "range_lo", "range_hi", "usual_vol", "asof_close", "stale_days")})


def on_time(asof: str, now: datetime) -> bool:
    """A forecast counts only if it is saved before the next session can open.

    The limit is 13:30 UTC on the next weekday, the earliest a US session
    starts. A run later than that could have seen the new day's prices, so
    its forecast is not recorded and the day is counted as missed.
    """
    nxt = pd.Timestamp(asof) + pd.offsets.BDay(1)
    return now < datetime(nxt.year, nxt.month, nxt.day, 13, 30, tzinfo=timezone.utc)


def level_history(entrant: str, inputs: pd.DataFrame, outs: pd.DataFrame, backtest: pd.DataFrame,
                  live: pd.DataFrame) -> pd.DataFrame:
    """Past forecasts of one method with the usual move size and what followed.

    The baselines and the simple model need no training, so their history
    is rebuilt from the start of the data. A neural method only has the
    forecasts it made after it was trained.
    """
    usual = inputs.rename(columns={"unique_id": "asset"})[["asset", "ds", "usual_vol"]]
    if entrant in C.BASELINES + ["simple"]:
        positions = sorted(inputs.loc[inputs["usual_vol"].notna(), "ds"].unique())
        fc = lifecycle.base_forecasts(inputs, positions)
        fc = fc[fc["entrant"] == entrant]
    else:
        live = scoring.official(live)
        fc = pd.concat([backtest.loc[backtest["entrant"] == entrant, ["asset", "ds", "log_vol"]],
                        live.loc[live["entrant"] == entrant, ["asset", "ds", "log_vol"]]], ignore_index=True)
    return fc[["asset", "ds", "log_vol"]].merge(usual, on=["asset", "ds"]).merge(
        outs[["asset", "ds", "realised_move", "realised_low"]], on=["asset", "ds"])


def with_positions(df: pd.DataFrame, cal: pd.DataFrame) -> pd.DataFrame:
    """Attach today's calendar position to rows keyed by date."""
    lookup = cal.assign(asof_date=cal["date"].dt.strftime("%Y-%m-%d"))[["asof_date", "ds"]]
    out = df.drop(columns=["ds"], errors="ignore").copy()
    out["asof_date"] = pd.to_datetime(out["asof_date"]).dt.strftime("%Y-%m-%d")
    return out.merge(lookup, on="asof_date", how="inner")


def main(now_utc: datetime | None = None, market=None) -> None:
    now = now_utc or datetime.now(timezone.utc)
    C.OUT_DIR.mkdir(parents=True, exist_ok=True)
    p = lifecycle.paths()

    prices, vix, stale = market or data.load_market(now)
    inputs = data.build_inputs(prices, vix)
    outs = data.outcomes(inputs)
    cal = inputs.loc[inputs["unique_id"] == C.CALENDAR_ASSET, ["ds", "date"]]
    asof = cal["date"].max().strftime("%Y-%m-%d")
    print(f"Prices through {asof}; {len(cal)} trading days of inputs.", flush=True)

    state = lifecycle.load_state()
    if state is None:
        print("First run: training the first models and building the backtest.", flush=True)
        state = lifecycle.bootstrap(inputs, outs, asof)

    forecasts = read_forecasts(p["forecasts"])
    live = scoring.score(with_positions(forecasts, cal), outs)
    state = lifecycle.review(state, live, inputs, asof)

    backtest = with_positions(pd.read_parquet(p["backtest"]), cal)
    if asof in set(forecasts["asof_date"]):
        print(f"Forecasts for {asof} are already saved; leaving them as they are.", flush=True)
    elif not on_time(asof, now) and os.environ.get("SCORECARD_ALLOW_LATE") != "true":
        print(f"Too late to record a forecast for {asof}: the next session may have opened. "
              "The day is counted as missed.", flush=True)
    else:
        keep = ["entrant", "asset", "ds", "role", "log_vol", "realised_move"]
        history = pd.concat([backtest[keep], live[keep]], ignore_index=True)
        if linear.adopted():
            history = lifecycle.with_adopted_history(history, inputs, outs)
        rec = lifecycle.todays_forecasts(state, inputs, history)
        latest = inputs[inputs["ds"] == inputs["ds"].max()].set_index("unique_id")
        close = latest["close"]
        rec["usual_vol"] = rec["asset"].map(latest["usual_vol"])
        rec["asof_date"] = asof
        rec["made_at_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        rec["vol"] = np.exp(rec["log_vol"])
        rec["asof_close"] = rec["asset"].map(close)
        rec["stale_days"] = rec["asset"].map(stale)
        rec = rec[RECORD_COLS].round({"log_vol": 5, "vol": 6, "range_lo": 5, "range_hi": 5, "usual_vol": 6,
                                      "asof_close": 4})
        rec.to_csv(p["forecasts"], mode="a", header=not p["forecasts"].exists(), index=False)
        forecasts = read_forecasts(p["forecasts"])
        print(f"Saved {len(rec)} forecasts for {asof}.", flush=True)

    live[SCORE_COLS].sort_values(["asof_date", "asset", "entrant", "role"]).to_csv(p["scores"], index=False)

    started = state["started"]
    days = cal["date"].dt.strftime("%Y-%m-%d")
    recorded = set(forecasts["asof_date"])
    missed = [d for d in days[days >= started] if d not in recorded]
    shown = forecasts["asof_date"].max() if len(forecasts) else None
    today_rows = forecasts[forecasts["asof_date"] == shown]
    naive_today = today_rows[today_rows["entrant"] == "naive"].set_index("asset")["log_vol"].to_dict()
    decisions = pd.read_csv(p["decisions"]) if p["decisions"].exists() else pd.DataFrame(
        columns=["date", "subject", "decision", "evidence"])
    past = level_history(state["published"]["entrant"], inputs, outs, backtest, live)
    since = cal.set_index("ds")["date"].get(past["ds"].min()) if len(past) else None
    since = since.strftime("%Y-%m-%d") if since is not None else ""
    evidence = scoring.level_evidence(past)
    evidence.assign(since=since, method=state["published"]["entrant"]).to_csv(p["evidence"], index=False)
    p["report"].write_text(report.build(
        state, asof, shown, today_rows, naive_today, live, backtest, decisions, len(recorded), missed, stale,
        evidence, since))
    print(f"Report written to {p['report']}.", flush=True)


if __name__ == "__main__":
    main()
