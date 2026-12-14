"""Writes SCORECARD.md: today's ranges, the record so far, and model status."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from . import scoring

LABEL = {
    "naive": "Naive (same as the last 10 days)",
    "average": "Average (same as the last five years)",
    "simple": "Simple linear model",
    "nhits": "NHITS (neural)",
    "nbeatsx": "NBEATSx (neural)",
    "patchtst": "PatchTST (neural)",
    "blend": "Blend (simple + neural)",
}


UPDATED = "Updated after the US close of "


def covered_through(text: str) -> str | None:
    """The session date a written report says it covers, or None if it cannot be read."""
    import re

    found = re.search(re.escape(UPDATED) + r"(\d{4}-\d{2}-\d{2})", text)
    return found.group(1) if found else None


def _move(asset: str, x: float) -> str:
    if pd.isna(x):
        return "n/a"
    if C.ASSETS[asset]["kind"] == "return":
        return f"{x * 100:+.1f}%"
    return f"{x:+.2f} pts"


def _size(asset: str, x: float) -> str:
    if C.ASSETS[asset]["kind"] == "return":
        return f"{x * 100:.2f}%"
    return f"{x:.3f} pts"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    return out + ["| " + " | ".join(r) + " |" for r in rows]


def _record_table(scored: pd.DataFrame) -> list[str]:
    t = scoring.summarise(scored)
    rows = []
    for _, r in t.iterrows():
        inside = "n/a" if r["ranges"] == 0 else f"{r['inside_pct']:.0f}%"
        rows.append([LABEL[r["entrant"]], f"{int(r['days'])}", f"{r['typical_miss_pct']:.0f}%",
                     f"{r['vs_naive']:.2f}", inside])
    return _table(["Method", "Days scored", "Typical miss", "Error vs naive", "Inside the 80% range"], rows)


def _evidence_cell(asset: str, x: float) -> str:
    if pd.isna(x):
        return "n/a"
    if C.ASSETS[asset]["kind"] == "return":
        return f"{x * 100:.1f}%"
    return f"±{abs(x):.2f} pts"


def build(state: dict, asof: str, shown: str | None, today_rows: pd.DataFrame, naive_today: dict,
          live_scored: pd.DataFrame,
          backtest: pd.DataFrame, decisions: pd.DataFrame, recorded_days: int, missed: list[str],
          stale: dict, evidence: pd.DataFrame, evidence_since: str) -> str:
    pub = state["published"]["entrant"]
    L = [
        "# Market risk report",
        "",
        f"{UPDATED}{asof}. Rules: [scorecard/PROTOCOL.md](../../scorecard/PROTOCOL.md).",
        "",
        "For anyone who wants to avoid large losses. This page says how risky eight markets look over the "
        "next 10 trading days and shows how often it has been right. It does not say whether prices will "
        "rise or fall, and nothing here is advice to buy or sell.",
        "",
        "## Risk right now",
        "",
    ]
    if shown is None:
        L += ["No forecast has been recorded yet.", ""]
    elif shown != asof:
        L += [f"No forecast was saved for {asof}. The figures below were made at the close of {shown} "
              "and count 10 trading days from then.", ""]
    rows = []
    mine = today_rows[(today_rows["entrant"] == pub) & (today_rows["role"] != "challenger")].set_index("asset")
    for asset, meta in C.ASSETS.items():
        if asset not in mine.index:
            continue
        r = mine.loc[asset]
        ratio = np.exp(r["log_vol"]) / r["usual_vol"]
        level = scoring.risk_level(ratio)
        rows.append([meta["name"], f"**{level}**" if level == "High" else level,
                     "n/a" if pd.isna(ratio) else f"{ratio:.1f}x usual",
                     f"{_move(asset, r['range_lo'])} to {_move(asset, r['range_hi'])}"])
    if rows:
        L += _table(["Market", "Risk level", "Size of moves expected",
                     "Likely range for the next 10 trading days"], rows)
    L += ["",
          f"- **Low, Normal, High** compares the size of moves expected with what has been usual for that "
          f"market over the last five years. High is above {C.RISK_HIGH} times usual, Low is below "
          f"{C.RISK_LOW} times.",
          "- **High means larger moves in both directions.** It does not mean prices will fall, so it is "
          "not a signal to sell.",
          "- **The range** should contain the actual move 8 times in 10. A range that reaches further on one "
          "side reflects how the last few years went, not a view on direction.",
          "- When a market is High, falls of the size shown in the next table have been common. If a fall "
          "like that would hurt you, be careful with new money there and avoid decisions made in a hurry."]
    late = [C.ASSETS[a]["name"] for a, n in stale.items() if n]
    if late and shown == asof:
        L += ["", "No new price today for: " + ", ".join(late) + ". The previous close was used."]

    if len(evidence):
        wide = evidence.set_index(["asset", "level"])
        days = int(evidence.groupby("asset")["days"].sum().median())
        L += ["", "## What each level has meant", "",
              f"What followed each level since {evidence_since}, judged only on what was known each day "
              f"(about {days:,} days per market). Each figure is the fall that was exceeded in 1 fortnight "
              "out of 10, measured at the lowest close of the 10 days. For the 10-year yield it is the "
              "move in either direction.", ""]
        rows = []
        for asset, meta in C.ASSETS.items():
            def cell(level, col="deep"):
                return wide.loc[(asset, level), col] if (asset, level) in wide.index else np.nan
            higher = cell("High", "higher")
            rows.append([meta["name"]] + [_evidence_cell(asset, cell(lv)) for lv in scoring.LEVELS]
                        + ["n/a" if pd.isna(higher) else f"{higher * 100:.0f}%"])
        L += _table(["Market", "After Low", "After Normal", "After High",
                     "Ended higher after a High reading"], rows)
        L += ["", "Where the Low and High figures are close, the level has not separated calm from rough "
                  "periods well for that market."]

    L += ["", "## Report card", "", "### Live record", ""]
    scored_days = live_scored["asof_date"].nunique() if len(live_scored) else 0
    L += [f"Started {state['started']}. Forecast days recorded: {recorded_days}. Scored so far: {scored_days}. "
          f"Missed: {len(missed)}."]
    if missed:
        L += ["", "Missed days (no forecast was saved, so none is claimed): " + ", ".join(missed[-10:]) + "."]
    L += [""]
    if scored_days:
        L += _record_table(live_scored)
        L += ["", "Typical miss: how far the forecast of the daily move size was from what happened. "
                  "Error vs naive: below 1.00 means better than assuming the next 10 days look like the last 10."]
    else:
        L += ["Nothing has been scored yet. A forecast can only be checked once its 10 trading days are over, "
              "so the first results appear about two weeks after the start date."]

    bt_days = sorted(backtest["asof_date"].unique())
    L += ["", f"Method in use: **{LABEL[pub]}**, since {state['published']['since']}."]
    L += ["", "### Backtest", "",
          f"The same methods run over {pd.Timestamp(bt_days[0]).date()} to {pd.Timestamp(bt_days[-1]).date()}. "
          f"The neural models used here had seen no data after {C.BACKTEST_TRAINED_THROUGH}. "
          "This was computed after the fact, so it counts for less than the live record.", ""]
    L += _record_table(backtest)
    per = []
    ref = backtest[backtest["entrant"] == C.REFERENCE][scoring.KEYS + ["abs_log_err"]].rename(
        columns={"abs_log_err": "ref"})
    b = backtest[backtest["entrant"] == pub].merge(ref, on=scoring.KEYS)
    for asset, meta in C.ASSETS.items():
        g = b[b["asset"] == asset]
        if len(g):
            per.append([meta["name"], f"{g['abs_log_err'].mean() / g['ref'].mean():.2f}", f"{g['inside'].mean() * 100:.0f}%"])
    L += ["", f"By market, for the method in use ({LABEL[pub]}):", ""]
    L += _table(["Market", "Error vs naive", "Inside the 80% range"], per)

    L += ["", "## Models", "",
          "Each neural model has a version in use and a retrained version being tested beside it. "
          f"The tested version takes over only if it is reliably more accurate over at least "
          f"{C.MIN_BLOCKS * C.BLOCK} forecast days. If it has not managed that after "
          f"{C.MAX_BLOCKS * C.BLOCK}, it is dropped and a newer one starts.", ""]
    rows = []
    for arch in C.NEURAL:
        slot = state["slots"][arch]
        ch = slot["challenger"]
        if ch and len(live_scored):
            m = live_scored[live_scored["entrant"] == arch]
            t = scoring.block_test(m[m["role"] == "champion"],
                                   m[(m["role"] == "challenger") & (m["version"] == ch["version"])])
            if t["days"] == 0:
                result = "no scored days yet"
            else:
                result = f"error {-t['gain'] * 100:+.1f}% vs the version in use"
            days = str(t["days"])
        else:
            days, result = "0", "no scored days yet" if ch else "none"
        rows.append([LABEL[arch], slot["champion"]["version"], ch["version"] if ch else "none", days, result])
    L += _table(["Model", "In use (trained through)", "In testing (trained through)", "Days compared", "So far"], rows)
    L += ["", "New designs proposed for the statistical model, and how each is doing, are listed in "
              "[DESIGNS.md](DESIGNS.md)."]

    flags = []
    if scored_days >= C.HEALTH_WINDOW:
        recent_days = sorted(live_scored["asof_date"].unique())[-C.HEALTH_WINDOW:]
        recent = scoring.summarise(live_scored[live_scored["asof_date"].isin(recent_days)]).set_index("entrant")
        for e in C.ENTRANTS:
            if e in recent.index and e not in C.BASELINES and recent.loc[e, "vs_naive"] > 1:
                flags.append(f"{LABEL[e]} has been worse than naive over the last {C.HEALTH_WINDOW} scored days "
                             f"({recent.loc[e, 'vs_naive']:.2f}).")
        if pub in recent.index and recent.loc[pub, "ranges"] > 0:
            inside = recent.loc[pub, "inside_pct"] / 100
            if not C.COVERAGE_BAND[0] <= inside <= C.COVERAGE_BAND[1]:
                flags.append(f"The published range held {inside * 100:.0f}% of the time over the last "
                             f"{C.HEALTH_WINDOW} scored days, against a target of {C.COVERAGE * 100:.0f}%.")
    L += ["", "## Warnings", ""] + ([f"- {f}" for f in flags] if flags else ["None."])

    L += ["", "## Decision log", "", "Every change of model or method, with the evidence it rested on.", ""]
    d = decisions.tail(15).iloc[::-1]
    L += _table(["Date", "Subject", "Decision", "Evidence"],
                [[str(r["date"]), str(r["subject"]), str(r["decision"]), str(r["evidence"])] for _, r in d.iterrows()])
    return "\n".join(L) + "\n"
