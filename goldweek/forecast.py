"""The current week's forecast and the forecast record.

Each run gives two sets of ranges: for the close of the week in progress and
for the close of the week after it. Once a week has closed, only the second.

Run:  python -m goldweek.forecast             refresh prices and print the forecast
      python -m goldweek.forecast --record    also add it to the record
      python -m goldweek.forecast --now 2026-12-16T22:00Z --no-refresh    replay a past moment

The record (outputs/goldweek/ledger.csv) is only ever appended to. A row is
written once, with the time it was written; the outcome goes to a second file
(ledger_scores.csv) after the week has closed, so a forecast row is never
touched again.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

import numpy as np
import pandas as pd

from . import backtest, data, models, weeks
from .models import LEVELS

OUT = backtest.OUT
LEDGER = OUT / "ledger.csv"
SCORES = OUT / "ledger_scores.csv"
LATEST = OUT / "LATEST.md"
GRAMS_PER_OZ = 31.1034768
KEY = ["week", "data_cutoff_utc"]


def chosen_method() -> str:
    return backtest.in_use()


friday_shut = weeks.friday_shut
close_utc = weeks.week_close_utc      # scheduled close: Thursday 17:00 New York when Friday is shut
NEXT_FILE = OUT / "next_week.json"
BAND_FILE = OUT / "band_test.json"
# Ranges that need only the price and a volatility figure, so they can be made for a week of any length.
ANY_LENGTH = ("last_price", "vol_20d", "atr_14d")


NEAR_HOURS = 24      # closer to the close than this, calibrate on the latest two years


def method_for(method: str, H: int) -> str:
    """The method a forecast H hours before the close uses.

    In the final day the standard ranges proved too narrow: calibrated on all
    history, the 70% range held about 62% of the time one to three hours
    before the close. Calibrated on the latest two years it holds as stated
    (backtest.near_close_test), so that is what the final day uses.
    """
    return "atr_recent2y" if method == "atr_14d" and H < NEAR_HOURS else method


def _iso(ts) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%MZ")


def one(bars: weeks.Bars, H: int, method: str, now: pd.Timestamp, shut: bool = False):
    """Forecast for the unfinished week, H hours before its close, with that hour's history.

    With `shut` the week ends on Thursday. Such weeks are too few to calibrate
    on, so the range comes from normal weeks at the same number of hours
    before their close; the week's own row is read 24 hours earlier on the
    Friday-based clock, which is the same moment.
    """
    t, paths = backtest.prepare(bars, H, now)
    if shut:
        tl, pl = weeks.checkpoint_table(bars, H + 24, now)
        fin = t["finished"].to_numpy()
        t, paths = pd.concat([t[fin], tl.iloc[[-1]]]), np.vstack([paths[fin], pl[-1:]])
    last = t.iloc[-1]
    if last["finished"] or last.name != pd.Timestamp(bars.weeks[-1]) or last["known_share"] < 0.8:
        return None
    use = method_for(method, H)
    f = backtest.frame(t, paths, H, [use])
    live = f.iloc[-1]
    if not np.isfinite(live["med"]):
        return None
    window = models.NEAR_WINDOW if use != method else None
    return {"H": H, "H_clock": H + 24 * shut, "shut": shut, "live": live, "hist": backtest.score(f), "method": use,
            "feat": last, "table": t, "bands": backtest.band_frame(t, H, method, False, window)}


def one_next(bars: weeks.Bars, H: int, method: str, now: pd.Timestamp, shut: bool = False):
    """Forecast for the close of the following week, made H hours before this week's close."""
    t = backtest.prepare_next(bars, H, now, shut)
    last = t.iloc[-1]
    if last.name != pd.Timestamp(bars.weeks[-1]) or not pd.isna(last["y2"]):
        return None
    f = backtest.next_frame(t, H, [method])
    live = f.iloc[-1]
    if not np.isfinite(live["med"]):
        return None
    return {"H": H, "H_clock": H + 24 * shut, "shut": shut, "live": live, "hist": backtest.score(f),
            "feat": last, "table": t, "bands": backtest.band_frame(t, H, method, True)}


def _label(cut) -> str:
    """Name of a cutoff: the weekday when it is a 17:00 New York session close, else 'hourly'."""
    ny = pd.Timestamp(cut).tz_convert(weeks.NY)
    return ny.strftime("%a") if ny.hour == 17 else "hourly"


def ledger_row(res: dict, method: str, recorded: pd.Timestamp, next_week: bool = False) -> dict:
    """One record row. `week` is the Friday that labels the week forecast, also when it closes on Thursday."""
    live, hist = res["live"], res["hist"]
    P = float(live["price"])
    hold = hist[hist["period"] == "holdout"]
    week = pd.Timestamp(live["target"] if next_week else live["week"])
    cut = pd.Timestamp(live["cut_utc"])
    row = {"recorded_utc": _iso(recorded), "week": str(week.date()),
           "checkpoint": ("next-" if next_week else "") + _label(cut),
           "hours_to_close": int(round((close_utc(week) - cut) / pd.Timedelta(hours=1))),
           "data_cutoff_utc": _iso(cut),
           "hours_after_cutoff": round((recorded - cut) / pd.Timedelta(hours=1), 1),
           "recorded_before_close": bool(recorded < close_utc(week)),
           "method": res.get("method", method), "price_at_cutoff": round(P, 2),
           "prev_friday_close": round(float(live["prev_close"]), 2)}
    for L in LEVELS:
        k = int(L * 100)
        row[f"low{k}"] = round(P * float(np.exp(live[f"lo{k}"])), 2)
        row[f"high{k}"] = round(P * float(np.exp(live[f"hi{k}"])), 2)
    row["width70_usd"] = round(row["high70"] - row["low70"], 2)
    row["width70_pct"] = round(row["width70_usd"] / P * 100, 2)
    row["backtest_weeks"] = len(hist)
    for L in LEVELS:
        k = int(L * 100)
        row[f"backtest_cover{k}"] = round(float(hist[f"hit{k}"].mean() * 100), 1)
    row["holdout_weeks"] = len(hold)
    for L in LEVELS:
        k = int(L * 100)
        row[f"holdout_cover{k}"] = round(float(hold[f"hit{k}"].mean() * 100), 1)
    return row


def append(path, rows: list[dict]) -> int:
    """Add rows whose key is not in the file yet. Existing rows are never rewritten."""
    if not rows:
        return 0
    new = pd.DataFrame(rows).astype({k: str for k in KEY})
    if path.exists():
        old = pd.read_csv(path, dtype=str)
        have = set(zip(*(old[k] for k in KEY)))
        new = new[[k not in have for k in zip(*(new[k] for k in KEY))]]
        if len(new):
            new[list(old.columns)].to_csv(path, mode="a", header=False, index=False)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        new.to_csv(path, index=False)
    return len(new)


def settle(bars: weeks.Bars, wall_now: pd.Timestamp) -> int:
    """Write the outcome of every recorded forecast whose week has closed."""
    if not LEDGER.exists():
        return 0
    led = pd.read_csv(LEDGER)
    rows = []
    wk = pd.to_datetime(bars.weeks)
    for _, r in led.iterrows():
        friday = pd.Timestamp(r["week"])
        due = close_utc(friday)
        if wall_now < due + pd.Timedelta(hours=1) or friday not in wk:
            continue
        w = int(np.flatnonzero(wk == friday)[0])
        reached = bars.time[-1] + pd.Timedelta(hours=1) >= due
        if w == len(wk) - 1 and not reached and wall_now < due + pd.Timedelta(hours=24):
            continue                                   # the last hours may still arrive (or it was an early close)
        close = float(bars.close[bars.end[w] - 1])
        row = {"week": r["week"], "data_cutoff_utc": r["data_cutoff_utc"], "checkpoint": r["checkpoint"],
               "actual_close": round(close, 2),
               "close_quote_utc": _iso(bars.time[bars.end[w] - 1] + pd.Timedelta(hours=1)),
               "move_from_cutoff_pct": round((close / r["price_at_cutoff"] - 1) * 100, 3)}
        for L in LEVELS:
            k = int(L * 100)
            row[f"inside{k}"] = bool(r[f"low{k}"] <= close <= r[f"high{k}"])
        rows.append(row)
    return append(SCORES, rows)


ON_TIME_HOURS = 2.0


def live_record() -> pd.DataFrame | None:
    """Coverage of recorded forecasts, by which week they forecast and the weekday of their data cutoff.

    Only rows written within ON_TIME_HOURS of their cutoff count. A row
    written later was made when later prices were already known; it is kept
    in the file but is a replay, not a forecast.
    """
    if not (LEDGER.exists() and SCORES.exists()):
        return None
    m = pd.read_csv(LEDGER).merge(pd.read_csv(SCORES), on=KEY + ["checkpoint"])
    m = m[m["hours_after_cutoff"] <= ON_TIME_HOURS]
    if m.empty:
        return None
    day = pd.to_datetime(m["data_cutoff_utc"]).dt.tz_convert(weeks.NY).dt.day_name().str[:3]
    which = np.where(m["checkpoint"].astype(str).str.startswith("next"), "Next week's close", "Same week's close")
    out = m.groupby([pd.Series(which, index=m.index, name="for"), day.rename("day")], sort=False).agg(
        forecasts=("week", "size"),
        **{f"inside{int(L * 100)}": (f"inside{int(L * 100)}", "mean") for L in LEVELS})
    return out


# ----------------------------------------------------------------- the report

def _levels(bars: weeks.Bars, open_week: bool = True) -> list[tuple[str, float, float]]:
    """Highs and lows of recent spans, as context."""
    out = []
    spans = [("This week so far" if open_week else "The week just closed", bars.start[-1], len(bars.close)),
             ("Previous week", bars.start[-2], bars.end[-2]),
             ("Last 4 weeks", bars.start[-5], bars.end[-2]),
             ("Last 13 weeks", bars.start[-14], bars.end[-2]),
             ("Last 52 weeks", bars.start[-53], bars.end[-2])]
    for name, a, b in spans:
        out.append((name, float(bars.low[a:b].min()), float(bars.high[a:b].max())))
    return out


def _shape(f: pd.Series, H_clock: int) -> str:
    """A plain label from fixed rules. It describes; it is not a model input."""
    elapsed = max((weeks.SLOTS - H_clock) / weeks.SLOTS, 0.05)
    move = f["ret_prev"] / (f["wscale"] * np.sqrt(elapsed))
    third = "lower" if f["pos_range"] < 1 / 3 else ("upper" if f["pos_range"] > 2 / 3 else "middle")
    where = f"price in the {third} third of the week's range"
    if abs(move) < 0.5:
        return f"little net change for this point in the week; {where}"
    if move > 0:
        return f"up on the week; {where}"
    return f"down on the week; {where}"


def _date(ts) -> str:
    return f"{ts:%A} {ts.day} {ts:%B}"


def _range_rows(P: float, live, hist) -> list[str]:
    hold = hist[hist["period"] == "holdout"]
    L = ["| Range | Low | High | Width | Width, % of price | Held in back-test (all weeks) | Held since 2018 |",
         "|---|---|---|---|---|---|---|"]
    for lev in LEVELS:
        k = int(lev * 100)
        a, b = P * float(np.exp(live[f"lo{k}"])), P * float(np.exp(live[f"hi{k}"]))
        tag = " (primary)" if k == 70 else ""
        L.append(f"| {k}%{tag} | {a:,.0f} | {b:,.0f} | {b - a:,.0f} | {(b - a) / P * 100:.1f}% | "
                 f"{hist[f'hit{k}'].mean() * 100:.1f}% of {len(hist)} | {hold[f'hit{k}'].mean() * 100:.1f}% of {len(hold)} |")
    return L


def _gram_rows(P: float, live) -> list[str]:
    L = ["| Range | Low per gram | High per gram | Low for 5 g | High for 5 g |", "|---|---|---|---|---|"]
    for lev in LEVELS:
        k = int(lev * 100)
        a, b = P * float(np.exp(live[f"lo{k}"])) / GRAMS_PER_OZ, P * float(np.exp(live[f"hi{k}"])) / GRAMS_PER_OZ
        tag = " (primary)" if k == 70 else ""
        L.append(f"| {k}%{tag} | {a:,.2f} | {b:,.2f} | {a * 5:,.2f} | {b * 5:,.2f} |")
    return L


def _few(e: dict) -> str:
    return (f"{e['inside70']} of {e['forecasts']} forecasts at 70% and {e['inside90']} of {e['forecasts']} at 90%")


def _next_block(nx: dict, alone: bool, extra: dict) -> list[str]:
    live, hist = nx["live"], nx["hist"]
    P = float(live["price"])
    target = pd.Timestamp(live["target"])
    end = close_utc(target).tz_convert(weeks.NY)
    L = ["## Where next week is likely to close", ""]
    s = f"Next week runs from {_date(target - pd.Timedelta(days=4))} to its close on {_date(end)} at 17:00 New York"
    L.append(s + (f". Friday {target.day} {target:%B} is a market holiday, so that week ends a day early."
                  if friday_shut(target) else "."))
    L.append("")
    L += _range_rows(P, live, hist)
    L.append("")
    L.append("Per gram, spot value only:")
    L.append("")
    L += _gram_rows(P, live)
    L.append("")
    span = "all of next week" if alone else "the rest of this week and all of next week"
    L.append(f"These ranges start from the same price ({P:,.2f}) and cover {span}, which is why they are wide. "
             f"\"Held\" is the share of past weeks in which the following week's close landed inside the range "
             f"made at this same hour, each range made only from closes already known at that hour. Weeks tested: "
             f"{hist['week'].min():%b %Y} to {hist['week'].max():%b %Y}.")
    if friday_shut(target) and extra.get("target_week_ends_thursday", {}).get("forecasts"):
        e = extra["target_week_ends_thursday"]
        L.append("")
        L.append(f"Weeks that end on a Thursday are rare. For the {e['weeks']} of them in the test, the next-week "
                 f"range held in {_few(e)}. That is in line with normal weeks, on a small sample.")
    if nx["shut"] and extra.get("next_week_from_a_thursday_week", {}).get("forecasts"):
        e = extra["next_week_from_a_thursday_week"]
        L.append("")
        L.append(f"This forecast is made from a week that itself ends on Thursday. The \"held\" figures are from "
                 f"normal weeks; in {e['weeks']} past Thursday weeks, ranges made this way held in {_few(e)}.")
    L.append("")
    return L


def _band_cell(bands: pd.DataFrame, b: float) -> str:
    """Stated probability for one band, with how similar past statements turned out."""
    g = bands[np.isclose(bands["band"], b)]
    p = float(g["p"].iloc[-1])
    past = bands[bands["hit"].notna() & bands["p"].notna()]
    near = past[(past["p"] - p).abs() <= 0.05]
    if not np.isfinite(p):
        return "n/a"
    if len(near) < 30:
        return f"{p * 100:.0f}%"
    return f"{p * 100:.0f}% (similar past: {near['hit'].mean() * 100:.0f}% of {len(near):,})"


def _band_block(res: dict | None, nx: dict | None, P: float) -> list[str]:
    L = ["## Probability of closing within a fixed distance of the current price", ""]
    L.append(f"The same forecast read the other way round: the distance is fixed and the probability is the output. "
             f"Distances are either side of {P:,.2f}.")
    L.append("")
    cols = (["This week's close"] if res else []) + (["Next week's close"] if nx else [])
    L.append("| Distance either side | USD per ounce | USD per gram | " + " | ".join(cols) + " |")
    L.append("|---|---|---|" + "---|" * len(cols))
    for b in models.BANDS:
        cells = [_band_cell(x["bands"], b) for x in (res, nx) if x]
        L.append(f"| {b * 100:g}% | {P * b:,.0f} | {P * b / GRAMS_PER_OZ:,.2f} | " + " | ".join(cells) + " |")
    L.append("")
    note = ("\"Similar past\" is the check: among earlier forecasts made at this same hour that stated a probability "
            "within 5 points of this one, the share in which the close did land inside the band.")
    if BAND_FILE.exists():
        e = json.loads(BAND_FILE.read_text())
        note += (f" Over all {e['all']['forecasts']:,} such statements in the back-test the stated probability "
                 f"averaged {e['all']['stated']:.1f}% and the close landed inside {e['all']['happened']:.1f}% of the time.")
    L.append(note)
    L.append("")
    return L


def render(res: dict | None, nx: dict | None, bars: weeks.Bars, method: str, forming, wall_now, thursday=None) -> str:
    lead = res or nx
    live, f = lead["live"], lead["feat"]
    P, prev = float(live["price"]), float(live["prev_close"])
    i0 = bars.start[-1]
    wk_open, hi, lo = float(bars.open[i0]), float(bars.high[i0:].max()), float(bars.low[i0:].min())
    cut = pd.Timestamp(live["cut_utc"])
    ny = cut.tz_convert(weeks.NY)
    week = pd.Timestamp(live["week"])
    own = close_utc(week).tz_convert(weeks.NY)
    extra = json.loads(NEXT_FILE.read_text()) if NEXT_FILE.exists() else {}
    L = []
    if res:
        L.append(f"# Gold weekly close: forecast for the week ending {own.date()}")
        L.append("")
        holiday = (f" Friday {week.day} {week:%B} is a market holiday, so this week ends on Thursday."
                   if res["shut"] else "")
        L.append(f"Forecast time: {cut:%Y-%m-%d %H:%M} UTC ({ny:%a %H:%M} New York), {res['H']} hours before the "
                 f"{own:%A} 17:00 New York close.{holiday} Written {wall_now:%Y-%m-%d %H:%M} UTC.")
    else:
        end = close_utc(pd.Timestamp(nx["live"]["target"])).tz_convert(weeks.NY)
        L.append(f"# Gold weekly close: forecast for next week, ending {end.date()}")
        L.append("")
        L.append(f"Forecast time: {cut:%Y-%m-%d %H:%M} UTC ({ny:%a %H:%M} New York), the close of the week ending "
                 f"{own.date()}. Written {wall_now:%Y-%m-%d %H:%M} UTC.")
    L.append("")
    L.append(f"Prices are Dukascopy spot XAU/USD mid quotes, USD per troy ounce. All figures use hourly bars "
             f"completed by the forecast time.")
    if forming is not None and len(forming):
        b = forming.iloc[-1]
        L.append(f"The bar still forming at the time of writing ({forming.index[-1]:%H:%M} UTC, last quote "
                 f"{b['close']:,.2f}) is not used.")
    L.append("")
    L.append("## The week so far" if res else "## The week that just closed")
    L.append("")
    L.append("| | |")
    L.append("|---|---|")
    L.append(f"| Previous weekly close | {prev:,.2f} |")
    L.append(f"| This week's open | {wk_open:,.2f} |")
    L.append(f"| {'Price at forecast time' if res else 'Weekly close'} | {P:,.2f} |")
    L.append(f"| Week high / low{' so far' if res else ''} | {hi:,.2f} / {lo:,.2f} |")
    L.append(f"| Change since previous weekly close | {(P / prev - 1) * 100:+.2f}% |")
    L.append(f"| Change since this week's open | {(P / wk_open - 1) * 100:+.2f}% |")
    L.append(f"| Above the week's low / below the week's high | {(P / lo - 1) * 100:+.2f}% / {(P / hi - 1) * 100:+.2f}% |")
    L.append(f"| Typical hourly move this week (20-session figure) | {f['rv_week'] * 100:.2f}% ({f['rv_20d'] * 100:.2f}%) |")
    L.append(f"| Average session range, last 14 sessions | {f['atr14'] * 100:.2f}% of price |")
    L.append(f"| Move over the last 6 / 24 quoted hours | {f['mom_6'] * 100:+.2f}% / {f['mom_24'] * 100:+.2f}% |")
    L.append(f"| Shape | {_shape(f, lead['H_clock'])} |")
    L.append("")
    if res:
        hist = res["hist"]
        L.append("## Where the week is likely to close")
        L.append("")
        L += _range_rows(P, live, hist)
        L.append("")
        L.append(f"The same ranges per gram (one troy ounce is {GRAMS_PER_OZ:.4f} g; price at forecast time "
                 f"{P / GRAMS_PER_OZ:,.2f} per gram). Spot value only; a dealer's premium comes on top.")
        L.append("")
        L += _gram_rows(P, live)
        L.append("")
        a70, b70 = P * float(np.exp(live["lo70"])), P * float(np.exp(live["hi70"]))
        side = "inside" if a70 <= prev <= b70 else ("above" if prev > b70 else "below")
        L.append(f"The previous weekly close ({prev:,.2f}) is {side} the 70% range.")
        L.append("")
        L.append(f"\"Held\" is the share of past weeks in which the actual weekly close landed inside the range "
                 f"this same method gave at this same number of hours before the close, each range made only from "
                 f"data before that week. Weeks tested: {hist['week'].min():%b %Y} to {hist['week'].max():%b %Y}.")
        L.append("")
        if res["shut"] and extra.get("week_ends_thursday", {}).get("forecasts"):
            e = extra["week_ends_thursday"]
            L.append(f"This week ends on Thursday. The \"held\" figures above are from normal weeks, because weeks "
                     f"like this one are too few to calibrate on. In the {e['weeks']} past weeks that ended on a "
                     f"Thursday, ranges made this way held in {_few(e)}.")
            L.append("")
    if nx:
        L += _next_block(nx, alone=res is None, extra=extra)
    L += _band_block(res, nx, P)
    L.append(f"Method: {models.DESCRIBE[method].lower()}. It was chosen by a fixed rule on 2008-2017 and "
             f"checked on 2018 onward"
             + (", then applied unchanged to next week's close and tested there" if nx else "") + "; see REPORT.md.")
    L.append("")
    L.append("## Higher or lower")
    L.append("")
    if res:
        up = (res["hist"]["y"] > 0).mean() * 100
        L.append(f"The range is centred {float(np.exp(live['med']) - 1) * 100:+.2f}% from the current price. "
                 f"From this hour of the week the close has ended above the price at this hour in {up:.0f}% of "
                 f"past weeks. None of the trajectory inputs tested (momentum, session moves, failed highs and "
                 f"lows, path matching) predicted the direction better than that base rate, so the week's shape "
                 f"so far gives no measurable lean either way.")
    if nx:
        up2 = (nx["hist"]["y"] > 0).mean() * 100
        L.append(("" if not res else "\n") +
                 f"Next week's close has ended above the price at this hour in {up2:.0f}% of past weeks. That is "
                 f"gold's long-run drift, not a signal from this week; the next-week range is centred "
                 f"{float(np.exp(nx['live']['med']) - 1) * 100:+.2f}% from the current price.")
    L.append("")
    L.append("## Levels, as context only")
    L.append("")
    L.append("| Span | Low | High |")
    L.append("|---|---|---|")
    for name, a, b in _levels(bars, open_week=res is not None):
        L.append(f"| {name} | {a:,.2f} | {b:,.2f} |")
    L.append("")
    L.append("These are past highs and lows. The model does not use them, and the back-test found no gain "
             "from counting repeated tests of a week's high or low.")
    L.append("")
    L.append("## What would change the forecast")
    L.append("")
    L.append(f"- The ranges move with the price: each completed hour re-centres them on the latest quote.")
    L.append(f"- Their width follows the average session range (now {f['atr14'] * 100:.2f}% of price) and the "
             f"time left. A session much larger or smaller than that changes the next ranges.")
    if res and thursday:
        L.append(f"- If the session range stays the same, the 70% range made at Thursday's close would be "
                 f"about {thursday:.1f}% of price wide, against {(b70 - a70) / P * 100:.1f}% now.")
    if nx:
        L.append("- The next-week range narrows as that week goes on; once it starts, it becomes the "
                 "this-week range above and is remade every hour.")
    L.append(f"- A break of this week's high ({hi:,.2f}) or low ({lo:,.2f}) does not by itself change the "
             f"forecast; only the new price and the size of the move do.")
    L.append("")
    L.append("## Small physical bars (5 g)")
    L.append("")
    past = lead["table"].iloc[:-1]
    deeper = int((past["dd52"] <= f["dd52"]).sum())
    L.append(f"- Spot value of 5 g of gold at the forecast price: {P * 5 / GRAMS_PER_OZ:,.2f} USD. "
             f"Each 1% of dealer premium adds {P * 5 / GRAMS_PER_OZ / 100:,.2f} USD.")
    L.append(f"- The price is {(1 - np.exp(f['dd52'])) * 100:.0f}% below its highest weekly close of the past "
             f"52 weeks. At this hour of the week it stood this far or further below such a high in "
             f"{deeper} of {len(past):,} earlier weeks since mid-2004.")
    if res:
        L.append(f"- The 70% range for this week's close is {(b70 - a70) / P * 100:.1f}% of price wide. If the "
                 f"dealer's premium on a 5 g bar is larger than that, the choice of dealer moves the cost more "
                 f"than the choice of day within this week.")
    if nx:
        n70 = float(np.exp(nx["live"]["hi70"]) - np.exp(nx["live"]["lo70"])) * 100
        L.append(f"- The 70% range for next week's close is {n70:.1f}% of price wide and sits around today's "
                 f"price, so it gives no reason to expect a lower or a higher price by waiting a week.")
    L.append("- This system forecasts ranges for weekly closes. It does not say whether the price will be "
             "lower or higher next month, and it is not advice to buy.")
    rec = live_record()
    if rec is not None:
        L.append("")
        L.append("## Live record so far")
        L.append("")
        L.append(f"Forecasts written within {ON_TIME_HOURS:.0f} hours of their data cutoff, by the day they were made.")
        L.append("")
        L.append("| Forecast of | Made | Forecasts scored | Inside 50% | Inside 70% | Inside 80% | Inside 90% |")
        L.append("|---|---|---|---|---|---|---|")
        for (which, day), r in rec.iterrows():
            L.append(f"| {which} | {day} | {int(r['forecasts'])} | "
                     + " | ".join(f"{r[f'inside{int(x*100)}'] * 100:.0f}%" for x in LEVELS) + " |")
    L.append("")
    return "\n".join(L)


def _thursday_width(res: dict | None, bars, method: str, now) -> float | None:
    """Width of a 70% range made at Thursday's close if the session range stays as it is."""
    if res is None or res["shut"] or method != "atr_14d" or res["H"] <= 24:
        return None
    t, _ = backtest.prepare(bars, 24, now)
    t = t[t["finished"]]
    e = (t["y"] / t["atr14"]).to_numpy()
    lo, hi = models._bounds(e, 0.30)
    a = float(res["feat"]["atr14"])
    return float((np.exp(hi * a) - np.exp(lo * a)) * 100)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="append the forecasts to the record")
    ap.add_argument("--no-refresh", action="store_true", help="use the saved price file")
    ap.add_argument("--now", help="replay a past moment (UTC, ISO); never recorded")
    a = ap.parse_args()

    wall_now = pd.Timestamp.now(tz="UTC")
    now = pd.Timestamp(a.now).tz_convert("UTC") if a.now else wall_now
    if a.no_refresh:
        hourly = data.read_hourly()
    else:
        hourly = data.load_hourly(wall_now)
        if data.HOURLY_FILE.exists():
            # Completed bars saved by an earlier run stay, in case the feed refused them this time.
            old = data.read_hourly().query("complete")
            hourly = pd.concat([old[~old.index.isin(hourly.index)], hourly]).sort_index()
        data.save_hourly(hourly)
    hourly = hourly[hourly.index <= now]
    done = hourly[(hourly.index + pd.Timedelta(hours=1) <= now) & hourly["complete"]]
    forming = hourly[~hourly.index.isin(done.index)]
    bars = weeks.Bars(done)
    now_end = bars.time[-1] + pd.Timedelta(hours=1)
    method = chosen_method()
    record = a.record and not a.now

    friday = pd.Timestamp(bars.weeks[-1])
    shut = friday_shut(friday)                         # this week ends on Thursday
    own_close = close_utc(friday)
    if record:
        n = settle(bars, wall_now)
        print(f"outcomes written: {n}")
    if now >= own_close:
        # The week is over. Its close is the starting point for next week's forecast, but only once
        # the prices reach the scheduled close, or a day has passed and the week simply stopped early.
        reached = now_end >= own_close
        stopped_early = (now >= own_close + pd.Timedelta(hours=24)
                         and int(bars.slot[-1]) >= weeks.last_slot_needed(shut))
        if not (reached or stopped_early):
            print("The week has ended but its last hours are not in the price file yet. No forecast.")
            return
        H, tnow = 0, max(own_close, now_end)
    else:
        H, tnow = int(round((own_close - now_end) / pd.Timedelta(hours=1))), now_end
    if shut and method not in ANY_LENGTH:
        print(f"No forecast: this week ends on Thursday and the method in use ({method}) is only set up for "
              f"weeks that end on Friday.")
        return

    res = one(bars, H, method, tnow, shut) if H >= 1 else None
    try:
        nx = one_next(bars, H, method, tnow, shut)
    except KeyError:
        nx = None                                      # the method in use has no next-week form
    if res is None and nx is None:
        print("No forecast: too few quoted hours so far this week, or too little history.")
        return
    rows = []
    if res:
        rows.append(ledger_row(res, method, wall_now))
    if nx:
        rows.append(ledger_row(nx, method, wall_now, next_week=True))
    if res and not shut:
        for name, Hc in weeks.CHECKPOINTS.items():
            if Hc > H:                                   # a standard checkpoint already passed this week
                r = one(bars, Hc, method, tnow)
                if r is not None:
                    rows.append(ledger_row(r, method, wall_now))
    rows.sort(key=lambda r: (r["data_cutoff_utc"], r["week"]))
    if record:
        added = append(LEDGER, rows)
        print(f"forecasts added to the record: {added}")
    text = render(res, nx, bars, method, forming, wall_now, _thursday_width(res, bars, method, tnow))
    if not a.now:
        OUT.mkdir(parents=True, exist_ok=True)
        LATEST.write_text(text)
    print(text)
    print("Rows for the record:")
    for r in rows:
        print(f"  {r['checkpoint']:>11}  week {r['week']}  cutoff {r['data_cutoff_utc']}  price {r['price_at_cutoff']:,.2f}  "
              f"70%: {r['low70']:,.0f} to {r['high70']:,.0f}  90%: {r['low90']:,.0f} to {r['high90']:,.0f}  "
              f"held 70%: {r['backtest_cover70']}% of {r['backtest_weeks']}")


if __name__ == "__main__":
    main()
