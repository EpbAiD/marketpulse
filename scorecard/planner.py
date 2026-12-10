"""How much to hold for a loss limit a person chooses, and what that rule did in the past.

The rule: hold as much as keeps today's bad two-week fall inside the limit,
and keep the rest in cash. "Bad" is the lower end of the 80% range, the fall
expected to be exceeded in about 1 two-week period out of 10.

This module only describes the rule and its history. It is not part of the
scored record, and a failure here must never stop the daily forecasts.

    python -m scorecard.planner
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from . import data, lifecycle, scoring

LIMITS = [0.02, 0.03, 0.05]
# Each plan: the split of the invested part. Returns are measured on funds a
# person can buy, with dividends; the risk signal comes from the index or future.
PLANS = {
    "shares": {"GSPC": 1.0},
    "shares_gold": {"GSPC": 0.75, "GOLD": 0.25},
}
FUNDS = {"GSPC": "SPY", "GOLD": "GLD"}
CASH_TICKER = "^IRX"             # 3-month US Treasury bill yield
REVIEW_DAYS = 10                 # the holding is reviewed once every two weeks
COST = 0.0005                    # 0.05% of every amount bought or sold
METHOD = "simple"                # the method whose ranges drive the history
START_VALUE = 10000


def share_to_hold(limit: float, split: dict, bad_moves: dict) -> float:
    """Fraction of the money to keep invested, between 0 and 1.

    The bad case for a mix assumes every part has its bad two weeks at the
    same time, which errs on the side of holding less.
    """
    bad = sum(w * abs(bad_moves[a]) for a, w in split.items())
    if not np.isfinite(bad) or bad <= 0:
        return 0.0
    return float(min(1.0, limit / bad))


def simulate(bad: pd.DataFrame, returns: pd.DataFrame, cash: pd.Series, split: dict,
             limit: float | None = None, fixed: float | None = None) -> tuple[pd.Series, float]:
    """Daily returns of following the rule, and the average fraction invested.

    `bad` holds each day's bad two-week move per asset, known at that close.
    The holding chosen on a review day earns the following days' returns, so
    nothing decided today uses tomorrow's prices. `fixed` holds a constant
    fraction instead (for comparison); with neither, the money is fully invested.
    """
    assets = list(split)
    w = pd.Series(0.0, index=assets)
    days, out, held = bad.index, [], []
    for i, day in enumerate(days[:-1]):
        cost = 0.0
        if i % REVIEW_DAYS == 0:
            frac = fixed if fixed is not None else 1.0 if limit is None else share_to_hold(limit, split, bad.loc[day])
            target = pd.Series({a: frac * split[a] for a in assets})
            cost = float((target - w).abs().sum()) * COST
            w = target
        nxt = days[i + 1]
        r = returns.loc[nxt, assets].fillna(0.0)
        gross = float((w * r).sum() + (1 - w.sum()) * cash.loc[nxt])
        out.append((1 - cost) * (1 + gross) - 1)       # the cost comes off the whole pot
        held.append(float(w.sum()))
        w = w * (1 + r) / (1 + gross)
    return pd.Series(out, index=days[1:]), float(np.mean(held))


def describe(r: pd.Series, limit: float | None = None) -> dict:
    value = (1 + r).cumprod()
    years = len(r) / 252
    two_weeks = (value.shift(-C.HORIZON) / value - 1).dropna()
    return {
        "growth_per_year": value.iloc[-1] ** (1 / years) - 1,
        "end_value": START_VALUE * value.iloc[-1],
        "worst_fall": (value / value.cummax() - 1).min(),
        "worst_two_weeks": two_weeks.min(),
        "beyond_limit": float((two_weeks < -limit).mean()) if limit else np.nan,
    }


def bad_moves(inputs: pd.DataFrame, outcomes: pd.DataFrame) -> pd.DataFrame:
    """Each day's lower range end for the planned assets, built only from the past."""
    assets = sorted({a for split in PLANS.values() for a in split})
    sub = inputs[inputs["unique_id"].isin(assets)]
    fc = lifecycle.base_forecasts(sub, sorted(sub["ds"].unique()))
    fc = fc[fc["entrant"] == METHOD].merge(outcomes[["asset", "ds", "realised_move"]], on=["asset", "ds"], how="left")
    fc = scoring.add_ranges(fc, fc)
    cal = inputs.loc[inputs["unique_id"] == C.CALENDAR_ASSET, ["ds", "date"]]
    return fc.merge(cal, on="ds").pivot(index="date", columns="asset", values="range_lo").dropna()


def evidence(bad: pd.DataFrame, returns: pd.DataFrame, cash: pd.Series) -> pd.DataFrame:
    rows = []

    def add(plan, choice, limit, r, held):
        rows.append({"plan": plan, "choice": choice, "limit": limit, "invested": held, **describe(r, limit),
                     "start": bad.index[0].strftime("%Y-%m-%d"), "end": bad.index[-1].strftime("%Y-%m-%d")})

    for plan, split in PLANS.items():
        add(plan, "cash", np.nan, *simulate(bad, returns, cash, split, fixed=0.0))
        for limit in LIMITS:
            r, held = simulate(bad, returns, cash, split, limit=limit)
            add(plan, "limit", limit, r, held)
            add(plan, "same_amount_fixed", limit, *simulate(bad, returns, cash, split, fixed=held))
        add(plan, "full", np.nan, *simulate(bad, returns, cash, split))
    return pd.DataFrame(rows)


def main() -> None:
    prices, vix, _ = data.load_market()
    inputs = data.build_inputs(prices, vix)
    bad = bad_moves(inputs, data.outcomes(inputs))
    funds = {a: data._download(t, adjusted=True) for a, t in FUNDS.items()}
    returns = pd.DataFrame({a: s.pct_change(fill_method=None) for a, s in funds.items()}).reindex(bad.index)
    cash = (data._download(CASH_TICKER).reindex(bad.index, method="ffill") / 100 / 252).fillna(0.0)
    table = evidence(bad, returns, cash)
    C.OUT_DIR.mkdir(parents=True, exist_ok=True)
    table.round(5).to_csv(C.OUT_DIR / "limit_evidence.csv", index=False)
    print(table[["plan", "choice", "limit", "invested", "growth_per_year", "end_value", "worst_fall"]].round(3).to_string())


if __name__ == "__main__":
    main()
