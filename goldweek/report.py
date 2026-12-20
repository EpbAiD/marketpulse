"""Write outputs/goldweek/REPORT.md from the saved back-test.

Run:  python -m goldweek.report      (after python -m goldweek.backtest)
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import backtest, data, fine, models, weeks
from .models import BASELINES, DESCRIBE, LEVELS

OUT = backtest.OUT
CPS = list(weeks.CHECKPOINTS)


def _md(df: pd.DataFrame) -> str:
    head = "| " + " | ".join(df.columns) + " |\n|" + "---|" * len(df.columns)
    body = "\n".join("| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False))
    return head + "\n" + body


def _pick(s, method, checkpoint="pooled", period="all", regime="all"):
    r = s[(s.method == method) & (s.checkpoint == checkpoint) & (s.period == period) & (s.regime == regime)]
    return r.iloc[0]


def build() -> str:
    s = pd.read_csv(OUT / "backtest_summary.csv")
    sel = json.loads((OUT / "selection.json").read_text())
    f = pd.read_parquet(OUT / "backtest_all_methods.parquet")
    chosen, base, cand = sel["chosen"], sel["best_baseline"], sel["best_candidate"]
    methods = [m for m in BASELINES + models.CANDIDATES if m in set(s.method)]
    hourly = data.read_hourly()
    bars = weeks.Bars(hourly[hourly["complete"]])
    t24, _ = weeks.checkpoint_table(bars, 24)
    fin = t24[t24["finished"]]
    L = []
    w = L.append

    w("# Gold weekly close: what the back-test shows")
    w("")
    w(f"Generated {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC from prices through {hourly.index[-1]:%Y-%m-%d %H:%M} UTC. "
      "Every number here comes from `python -m goldweek.backtest`; this file is rebuilt by `python -m goldweek.report`.")
    w("")
    w("## The question")
    w("")
    w("At a given hour of the trading week, what is the narrowest range that the Friday close of spot gold "
      "lands inside 50%, 70%, 80% and 90% of the time, when each range is made only from data available at that hour?")
    w("")
    w("## Short answer")
    w("")
    c_all, c_hold = _pick(s, chosen), _pick(s, chosen, period="holdout")
    lp_hold = _pick(s, "last_price", period="holdout")
    w(f"- The ranges hold what they state. For the method in use, across {int(c_all.weeks):,} week-and-checkpoint "
      f"forecasts from {sel['scored_weeks']['first'][:4]} to {sel['scored_weeks']['last'][:4]}, the actual close "
      f"was inside the 50 / 70 / 80 / 90% range {c_all.cover50:.1f} / {c_all.cover70:.1f} / {c_all.cover80:.1f} / "
      f"{c_all.cover90:.1f}% of the time; on 2018 onward, which played no part in choosing the method, "
      f"{c_hold.cover50:.1f} / {c_hold.cover70:.1f} / {c_hold.cover80:.1f} / {c_hold.cover90:.1f}%.")
    rows = {cp: _pick(s, chosen, cp, "holdout") for cp in CPS}
    w("- The ranges are not narrow. Average width of the 70% range since 2018, as a share of the price: "
      + ", ".join(f"{rows[cp].width70:.1f}% from {cp}'s close" for cp in CPS)
      + ". The weekly close is hard to predict; most of what can be known is how large the move is likely to be, not where it ends.")
    w(f"- Scaling the range by recent volatility is the one thing that helped. It lowers the score by about "
      f"{(1 - sel['score_vs_last_price'][base]) * 100:.0f}% against a range built from all past weeks alike, and it "
      "fixes that range's main fault: too narrow in turbulent weeks, too wide in calm ones.")
    w("- The week's trajectory (momentum, session moves, failed highs and lows, matching to similar past weeks) "
      "added nothing measurable on top of volatility, and no method predicted the direction of the remaining move.")
    w(f"- Method in use: **{DESCRIBE[chosen].lower()}** (`{chosen}`).")
    w("")

    w("## Data")
    w("")
    w("| | |")
    w("|---|---|")
    w("| Instrument | XAU/USD spot gold, USD per troy ounce |")
    w("| Provider | Dukascopy Bank SA public data feed (its own bid and ask quotes) |")
    w("| Price used | Mid, (bid + ask) / 2 |")
    w(f"| Hourly bars | {len(hourly):,}, from {hourly.index[0]:%Y-%m-%d} to {hourly.index[-1]:%Y-%m-%d}; hours without quotes are absent, not filled |")
    w(f"| Trading weeks | {len(bars.weeks):,} (Sunday 18:00 to Friday 17:00 New York time) |")
    w("| Weekly close | Close of the last hourly bar before the weekly shutdown: normally Friday 17:00 New York (21:00 UTC in summer, 22:00 UTC in winter), and Thursday 17:00 when Friday is a market holiday |")
    w(f"| Median bid-ask spread at the hourly close | {hourly['spread_close'].median():.2f} USD (2026: {hourly.loc[hourly.index.year == 2026, 'spread_close'].median():.2f}) |")
    ft = json.loads((OUT / "fine_test.json").read_text()) if (OUT / "fine_test.json").exists() else None
    if ft:
        a5, b5 = ft["five_minute_data"]["first"], ft["five_minute_data"]["last"]
        w(f"| 1-minute bars | Bid side, {a5} to {b5} only, reduced to 5-minute moves inside each hour. The feed exists to the present, "
          "but it began refusing requests partway through the download, and the download was stopped there |")
    w("")
    w("Spot gold has no single exchange close. Another provider's quote at the same second can differ by some "
      "cents, so the close here is Dukascopy's and is defined by the rule above.")
    w("")
    w("Not used, and why:")
    w("")
    w("- COMEX futures (for example Yahoo `GC=F`): a different instrument with its own settlement price.")
    w("- Daily history before May 2003: Dukascopy has no hourly files before then, its daily file for 2000 (the one "
      "earlier year checked) failed a basic consistency check (lows above the open or close), and the other free "
      "source tried (Stooq) answers automated downloads with a browser check. No pre-2003 data is used, so nothing "
      "here says how the method would have done in the 1970s to 1990s.")
    w("- Volume: the feed's volume is Dukascopy's own quoted size, not market volume.")
    w("- Scheduled events (payrolls, inflation, Federal Reserve meetings): no reliable time-stamped history of "
      "release times was available for free. A first-Friday-of-the-month flag stands in for payrolls week and is "
      "labelled as a stand-in.")
    w("")
    yr = pd.DataFrame({"n": bars.end - bars.start}, index=pd.to_datetime(bars.weeks))
    g = yr.groupby(yr.index.year)["n"].agg(["count", "median", "min"])
    span = [(2003, 2007), (2008, 2012), (2013, 2017), (2018, 2022), (2023, 2026)]
    cov = pd.DataFrame([{"Years": f"{a}-{b}", "Weeks": int(g.loc[a:b, "count"].sum()),
                         "Median hourly bars per week": int(g.loc[a:b, "median"].median()),
                         "Fewest in a week": int(g.loc[a:b, "min"].min())} for a, b in span])
    w(_md(cov))
    w("")
    w("Until 2012 the feed shows a quote in every hour of the week, including the 17:00 New York hour and public "
      "holidays; from 2013 it shows the daily one-hour break and holiday closures. Both are used as published.")
    w("")
    n_elig = int(fin["eligible"].sum())
    w(f"Weeks used. A week is used at a checkpoint if it ran to a Friday close, traded after the checkpoint and had "
      f"at least 80% of its hours quoted before it. At the Thursday checkpoint that is {n_elig:,} of {len(fin):,} "
      f"finished weeks with enough earlier history; the {len(fin) - n_elig} left out are mostly weeks with no "
      "Friday session (Good Friday, Christmas, New Year), which are tested separately below. The first 208 eligible weeks are used only to fit and "
      f"calibrate, so scoring runs from {sel['scored_weeks']['first']} to {sel['scored_weeks']['last']}: "
      + ", ".join(f"{sel['scored_weeks']['per_checkpoint'][cp]} weeks at {cp}" for cp in CPS) + ".")
    w("")

    w("## How the test was run")
    w("")
    w("- Four checkpoints: the 17:00 New York close on Monday, Tuesday, Wednesday and Thursday (96, 72, 48 and 24 "
      "hours before the weekly close). What is forecast is the move from the price at the checkpoint to the Friday close.")
    w("- For each week, each method is fitted, scaled and calibrated on earlier weeks only. Trends, volatility and "
      "calibration quantiles are all computed from data before the checkpoint. A test in `tests/test_goldweek.py` "
      "changes every price after a checkpoint and confirms the inputs do not move.")
    w("- Calibration is conformal: a range is widened by the size of the method's own past misses, measured on "
      "forecasts that were themselves made walk-forward.")
    w(f"- The scored weeks are split at {sel['rule']['split']}. The method is chosen on the earlier part by a rule "
      "written before the results were seen; the later part is reported as it came out.")
    w("- Score: the weighted interval score, which charges a range for its width and, more heavily, for every "
      "miss. Lower is better. It is shown relative to the last-price baseline at the same checkpoint.")
    w("")

    w("## The method in use, by checkpoint")
    w("")
    w("Coverage is the share of weeks in which the close was inside the range. Width is the average width as a share of the price at the checkpoint.")
    w("")
    tab = []
    for cp in CPS:
        for per, lab in (("selection", "2008-2017"), ("holdout", "2018-2026")):
            r = _pick(s, chosen, cp, per)
            row = {"Checkpoint": cp, "Period": lab, "Weeks": int(r.weeks)}
            for lev in LEVELS:
                k = int(lev * 100)
                row[f"{k}%: coverage"] = f"{r[f'cover{k}']:.1f}%"
                row[f"{k}%: width"] = f"{r[f'width{k}']:.2f}%"
            tab.append(row)
    w(_md(pd.DataFrame(tab)))
    w("")
    worst = min(((cp, k, _pick(s, chosen, cp, "holdout")[f"p_under{k}"]) for cp in CPS for k in (50, 70, 80, 90)), key=lambda x: x[2])
    w(f"With about 450 weeks per row, coverage within roughly 3 to 4 points of its target is what chance alone allows. "
      f"The weakest cell since 2018 is the {worst[1]}% range at {worst[0]} "
      f"({_pick(s, chosen, worst[0], 'holdout')[f'cover{worst[1]}']:.1f}%; the chance of a result that low from a "
      f"correctly calibrated range is {worst[2] * 100:.0f}%).")
    w("")

    w("## Every method, all checkpoints pooled")
    w("")
    w("Score is relative to the last-price baseline (1.000 = same). Selection period is 2008-2017, check period 2018-2026.")
    w("")
    rel = {}
    for per in ("selection", "holdout"):
        d = s[(s.regime == "all") & (s.period == per) & (s.checkpoint != "pooled")].pivot(index="method", columns="checkpoint", values="wis")
        rel[per] = (d.div(d.loc["last_price"])).mean(axis=1)
    tab = []
    for m in sorted(methods, key=lambda m: rel["selection"][m]):
        h = _pick(s, m, period="holdout")
        tab.append({"Method": DESCRIBE[m], "Name": f"`{m}`", "Kind": "baseline" if m in BASELINES else "candidate",
                    "Score, selection": f"{rel['selection'][m]:.3f}", "Score, check": f"{rel['holdout'][m]:.3f}",
                    "70% coverage, check": f"{h.cover70:.1f}%", "90% coverage, check": f"{h.cover90:.1f}%",
                    "70% width, check": f"{h.width70:.2f}%"})
    w(_md(pd.DataFrame(tab)))
    w("")
    w(f"The rule: a candidate replaces the best baseline only if its selection-period score is at least "
      f"{sel['rule']['min_gain'] * 100:.0f}% lower and it is ahead in at least {sel['rule']['min_years'] * 100:.0f}% of "
      f"calendar years; candidates within {sel['rule']['tie'] * 100:.0f}% of each other count as tied and the simplest wins. "
      f"Best baseline: `{base}`. Best candidate: `{cand}`, {sel.get('gain_vs_best_baseline', 0) * 100:.1f}% lower and ahead in "
      f"{sel.get('years_better', 0) * 100:.0f}% of {sel.get('years_tested', 0)} years. "
      + (f"That clears the bar, so `{cand}` is used." if chosen == cand else f"That does not clear the bar, so the baseline `{base}` is used."))
    w("")

    w("## What the comparisons say")
    w("")
    r = rel["selection"], rel["holdout"]
    def pair(m):
        return f"{r[0][m]:.3f} / {r[1][m]:.3f}"
    w("Scores below are selection / check period.")
    w("")
    w("**Removing the price level.** All methods work on log returns from the checkpoint price, so a week at 1,800 "
      "and a week at 3,700 are compared as percentages, and every range is converted back to dollars by multiplying by the checkpoint price.")
    w("")
    w(f"- Raw log returns, all weeks alike: {pair('last_price')}.")
    w(f"- Divided by trailing volatility: 20-session hourly volatility {pair('vol_20d')}; 14-session average true range {pair('atr_14d')}; volatility forecast from hourly data {pair('har')}.")
    w(f"- Centred on a long-term trend instead of the latest price: robust 2-year trend {pair('har_trend_ts')}, 1-year straight line {pair('har_trend_ols')}, against {pair('har')} with no trend. The trend is too small next to a week's noise to matter.")
    w(f"- The same boosted model on raw returns {pair('gbm_raw_returns')} against volatility-normalised returns {pair('gbm_quantile')}.")
    w("")
    w("**Old weeks against recent weeks.**")
    w("")
    w(f"- All history, equal weight {pair('har')}; latest 5 years only {pair('har_recent5y')}; weights halving every 5 years {pair('har_decay')}; "
      f"past weeks from the same volatility third {pair('har_regime')}. Boosted model with recency weights {pair('gbm_recency')} against equal {pair('gbm_quantile')}. "
      "Nothing is gained by discarding or down-weighting old weeks once moves are expressed relative to volatility.")
    w("")
    w("**The week's trajectory.**")
    w("")
    w(f"- Boosted model with every trajectory feature {pair('gbm_quantile')}; the same model with volatility and calendar inputs only {pair('gbm_no_trajectory')}.")
    w(f"- Penalised linear quantile regression on the trajectory features {pair('lin_quantile')}.")
    w(f"- Matching to the 60 most similar past weeks: plain {pair('path_match')}, with the volatility forecast {pair('path_match_har')}, with dynamic time warping {pair('path_match_dtw')}.")
    w(f"- Centre shifted by week-to-date momentum {pair('momentum')}; by a ridge regression on the trajectory {pair('har_ridge_centre')} against {pair('har')} unshifted.")
    w("")
    sc = backtest.score(f)
    up = (sc.loc[sc.method == "last_price", "y"] > 0).mean() * 100
    dirs = []
    for m, lab in (("momentum", "week-to-date momentum"), ("har_ridge_centre", "ridge regression on the trajectory"),
                   ("gbm_quantile", "boosted model"), ("path_match_dtw", "path matching")):
        g = sc[sc.method == m]
        dirs.append(f"{lab} {(np.sign(g.med) == np.sign(g.y)).mean() * 100:.1f}%")
    w(f"**Direction.** The close ended above the checkpoint price in {up:.1f}% of scored forecasts. Share of forecasts whose "
      f"centre pointed the right way: " + "; ".join(dirs) + f". None beats always saying \"up\" ({up:.1f}%).")
    w("")
    if "har_5min" in rel["selection"].index:
        w(f"**Finer data.** A volatility forecast built from 5-minute moves scores {pair('har_5min')}, against {pair('har')} from hourly bars.")
        w("")
    elif ft:
        v, sc5 = ft["score_vs_last_price"], ft["scored"]
        w(f"**Finer data (partial test).** 1-minute bars were obtained only through {ft['five_minute_data']['last']}, so this is a side test on "
          f"{sc5['forecasts']:,} forecasts from {sc5['first']} to {sc5['last']}, all inside the selection period, and the 5-minute method "
          f"did not take part in the selection. Score against the last-price baseline on those weeks: volatility forecast from 5-minute moves "
          f"{v['har_5min']:.3f}, from hourly bars {v['har']:.3f}, average true range {v['atr_14d']:.3f}. "
          f"70% coverage: {ft['coverage']['har_5min']['70']:.1f}%, {ft['coverage']['har']['70']:.1f}% and {ft['coverage']['atr_14d']['70']:.1f}%. "
          "Whether finer data helps after 2015 is untested.")
        w("")

    w("## Different market conditions")
    w("")
    w("All checkpoints pooled, 2008-2026. Conditions are judged from data before each forecast, except the last row, which is picked after the fact.")
    w("")
    tab = []
    for reg in ["high volatility", "low volatility", "rising trend", "falling trend", "correction (10%+ below 1y high)", "largest 10% of weekly moves"]:
        a, b = _pick(s, chosen, regime=reg), _pick(s, "last_price", regime=reg)
        tab.append({"Condition": reg, "Forecasts": int(a.weeks), "70% coverage": f"{a.cover70:.1f}%", "90% coverage": f"{a.cover90:.1f}%",
                    "70% width": f"{a.width70:.2f}%", "Last-price baseline: 70% coverage": f"{b.cover70:.1f}%",
                    "Baseline 70% width": f"{b.width70:.2f}%", "Score vs baseline": f"{a.wis / b.wis:.3f}"})
    w(_md(pd.DataFrame(tab)))
    w("")
    hv, lv = _pick(s, chosen, regime="high volatility"), _pick(s, chosen, regime="low volatility")
    w(f"The method in use removes most of the last-price baseline's fault but not all of it: its 70% range held "
      f"{hv.cover70:.1f}% in turbulent weeks and {lv.cover70:.1f}% in calm ones, so it still runs slightly wide when "
      "markets are rough and slightly narrow when they are quiet.")
    w("")
    big = _pick(s, chosen, regime="largest 10% of weekly moves")
    w(f"In the weeks with the largest moves the 70% range held {big.cover70:.0f}% of the time and the 90% range "
      f"{big.cover90:.0f}%. That is what a range is: the weeks it misses are, by definition, the large ones. "
      "No method here saw those weeks coming.")
    w("")

    nw = json.loads((OUT / "next_week.json").read_text()) if (OUT / "next_week.json").exists() else None
    if nw:
        m = nw["method"]
        w("## Next week's close")
        w("")
        w("The same question one week further out: from a given hour of this week, what range holds the close of the "
          "following week? The method was not chosen again. The one in use for this week's close was applied with a "
          "longer time to run (the hours left in this week plus the sessions of the next) and tested walk-forward. "
          "A forecast of next week's close is calibrated only on earlier forecasts whose week had already closed "
          "when it was made, so the newest one, still open, is never used.")
        w("")
        tab = []
        for cp, v in nw["by_checkpoint"].items():
            for per, lab in (("all", f"{nw['scored']['first'][:4]}-{nw['scored']['last'][:4]}"), ("since_2018", "2018 onward")):
                r = v[per]
                row = {"Made at the close of": cp, "Period": lab, "Weeks": r["forecasts"]}
                for lev in LEVELS:
                    k = int(lev * 100)
                    row[f"{k}%: coverage"] = f"{r[f'cover{k}']:.1f}%"
                    row[f"{k}%: width"] = f"{r[f'width{k}']:.2f}%"
                tab.append(row)
        w(_md(pd.DataFrame(tab)))
        w("")
        a, lp = nw["pooled"][m]["all"], nw["pooled"]["last_price"]["all"]
        hv, lv = nw["pooled"][m]["high_volatility"], nw["pooled"][m]["low_volatility"]
        fri = nw["by_checkpoint"]["Fri"]["since_2018"]
        w(f"- The ranges hold what they state: pooled over the five rows, {a['cover50']:.1f} / {a['cover70']:.1f} / "
          f"{a['cover80']:.1f} / {a['cover90']:.1f}% for the 50 / 70 / 80 / 90% ranges across {a['forecasts']:,} forecasts.")
        w(f"- They are wide. A 70% range for a close one full week ahead, made at Friday's close, averaged "
          f"{fri['width70']:.1f}% of the price since 2018, and the 90% range {fri['width90']:.1f}%.")
        w(f"- Volatility scaling matters less at this distance. Score against the plain last-price range: "
          f"{nw['score_vs_last_price']['all'][m]:.3f} over all years and {nw['score_vs_last_price']['since_2018'][m]:.3f} since 2018 "
          f"(20-session volatility: {nw['score_vs_last_price']['all']['vol_20d']:.3f} and {nw['score_vs_last_price']['since_2018']['vol_20d']:.3f}). "
          f"The plain range covers more than it states ({lp['cover70']:.1f}% for its 70% range) at about the same average width.")
        w(f"- The same slight fault as for this week's close: the 70% range held {hv['cover70']:.1f}% in turbulent "
          f"stretches and {lv['cover70']:.1f}% in calm ones.")
        w(f"- Direction: the following week's close was above the price at the checkpoint in {nw['up_share']:.1f}% of "
          "forecasts, which is gold's drift over these years. Nothing from the current week was tested as a signal for next week.")
        w("")
        w("### Weeks that end on Thursday")
        w("")
        w("When Friday is a market holiday (Good Friday; 25 December or 1 January on a Friday; 24 December on a Friday) "
          "the week ends with Thursday's session and that last quote is its close. Until 2012 the feed shows quotes "
          "through such Fridays and those weeks are treated as normal; from 2013 it stops on Thursday, which leaves "
          f"{nw['week_ends_thursday']['weeks']} weeks. That is too few to calibrate on, so a Thursday week gets the range of "
          "normal weeks at the same number of hours before the close, scaled by its own session range. How that did:")
        w("")
        tab = []
        for key, lab in (("week_ends_thursday", "Close of a Thursday week, made Mon to Wed"),
                         ("target_week_ends_thursday", "Next week's close, when next week ends on Thursday"),
                         ("next_week_from_a_thursday_week", "Next week's close, made from a Thursday week")):
            e = nw[key]
            tab.append({"Forecast": lab, "Weeks": e["weeks"], "Forecasts": e["forecasts"],
                        "Inside 50%": e["inside50"], "Inside 70%": e["inside70"],
                        "Inside 80%": e["inside80"], "Inside 90%": e["inside90"]})
        w(_md(pd.DataFrame(tab)))
        w("")
        w("The counts are close to what the stated coverage implies, but with this few weeks a real difference from "
          "normal weeks could not be seen. Forecasts within one week share most of their outcome, so the number of "
          "independent cases is the number of weeks, not the number of forecasts.")
        w("")

    it = json.loads((OUT / "implied_test.json").read_text()) if (OUT / "implied_test.json").exists() else None
    if it:
        r, ms = it["rule"], it["methods"]
        base_m, cand_m = it["compared_with"], it["rule"]["best_candidate"]
        w("## Options-implied volatility")
        w("")
        w("Can the ranges be made narrower without losing coverage by using the options market's own volatility "
          f"figure for gold? The figure is the Cboe Gold ETF Volatility Index, one closing value per US trading day "
          f"from Cboe's history file, {it['data']['first']} to {it['data']['last']}. A forecast uses the latest value "
          "dated before the day of its data cutoff, so it never needs a value that might not be published yet. "
          f"Because the figure starts in 2009, its methods are first scored on {it['scored']['first']}; every method "
          f"below is compared on those same {it['scored']['forecasts']:,} forecasts, {it['scored']['before_split']:,} of them before 2018.")
        w("")
        tab = []
        order = sorted(ms, key=lambda m: ms[m]["selection"]["score_vs_last_price"])
        for m in order:
            a, b = ms[m]["selection"], ms[m]["holdout"]
            tab.append({"Method": DESCRIBE[m], "Name": f"`{m}`", "Score before 2018": f"{a['score_vs_last_price']:.3f}",
                        "Score 2018 on": f"{b['score_vs_last_price']:.3f}",
                        "70%: coverage 2018 on": f"{b['cover70']:.1f}%", "70%: width": f"{b['width70']:.2f}%",
                        "90%: coverage 2018 on": f"{b['cover90']:.1f}%", "90%: width": f"{b['width90']:.2f}%"})
        w(_md(pd.DataFrame(tab)))
        w("")
        bh, ch = ms[base_m]["holdout"], ms[cand_m]["holdout"]
        w(f"The rule is the main one. The best implied-volatility method, `{cand_m}`, scores "
          f"{r.get('gain_vs_best_baseline', 0) * 100:.1f}% lower than the method in use on the weeks before 2018 and is ahead in "
          f"{r.get('years_better', 0) * 100:.0f}% of {r.get('years_tested', 0)} calendar years. The bar is "
          f"{r['rule']['min_gain'] * 100:.0f}%, so "
          + (f"`{cand_m}` replaces `{base_m}`." if it["in_use"] == cand_m else f"`{base_m}` stays in use.")
          + f" Since 2018 its 70% range averaged {ch['width70']:.2f}% of the price against {bh['width70']:.2f}%, about "
          f"{(1 - ch['width70'] / bh['width70']) * 100:.0f}% narrower, and held {ch['cover70']:.1f}% against {bh['cover70']:.1f}%; "
          f"its 90% range held {ch['cover90']:.1f}% against {bh['cover90']:.1f}%. Part of the narrowing is paid for in coverage.")
        w("")
        if "gvz_sameday" in ms:
            w(f"Using the cutoff day's own closing value instead of the previous day's changes the score from "
              f"{ms['gvz']['selection']['score_vs_last_price']:.3f} to {ms['gvz_sameday']['selection']['score_vs_last_price']:.3f} "
              f"before 2018 and from {ms['gvz']['holdout']['score_vs_last_price']:.3f} to {ms['gvz_sameday']['holdout']['score_vs_last_price']:.3f} after, "
              "so the one-day delay costs almost nothing.")
            w("")

    bt = json.loads((OUT / "band_test.json").read_text()) if (OUT / "band_test.json").exists() else None
    if bt:
        w("## Fixed bands: the probability for a chosen distance")
        w("")
        w("The ranges answer \"how wide for 70%?\". The same history answers the reverse: for a set distance either "
          "side of the current price, what is the probability that the close lands inside it? The forecast page gives "
          "this for 0.5%, 1%, 2% and 3% either side, for this week's and next week's close. It is not a narrower "
          "forecast; it is the same one with the width fixed and the probability as the output.")
        w("")
        w(f"The check is whether stated probabilities came true. Across {bt['all']['forecasts']:,} statements "
          f"({bt['scored']['first'][:4]} to {bt['scored']['last'][:4]}, the standard checkpoints, four distances, both closes), "
          f"each made only from earlier data, the stated probability averaged {bt['all']['stated']:.1f}% and the close "
          f"landed inside {bt['all']['happened']:.1f}% of the time; since 2018, {bt['since_2018']['stated']:.1f}% and "
          f"{bt['since_2018']['happened']:.1f}%. By the probability stated:")
        w("")
        tab = [{"Stated": x["bracket"], "Statements": f"{x['forecasts']:,}", "Average stated": f"{x['stated']:.1f}%",
                "Happened": f"{x['happened']:.1f}%",
                "Happened, 2018 on": f"{x['since_2018']['happened']:.1f}%" if x.get("since_2018") else ""}
               for x in bt["by_stated_probability"]]
        w(_md(pd.DataFrame(tab)))
        w("")
        gap = max(abs(x["stated"] - x["happened"]) for x in bt["by_stated_probability"])
        w(f"The largest gap in any bracket is {gap:.1f} points. Low probabilities run a little low and high ones a "
          "little high, the same slight fault as in the ranges: too wide in rough markets, too narrow in calm ones. "
          "Statements from the same week overlap, so these counts overstate the number of independent cases.")
        w("")

    mk = json.loads((OUT / "market_test.json").read_text()) if (OUT / "market_test.json").exists() else None
    if mk:
        a = mk["all"]
        w("## A public prediction market on the same close")
        w("")
        w("Kalshi, a US prediction market, lists contracts each week on whether gold will be above a given price at "
          "17:00 New York on Friday, at prices 20 dollars apart. A contract's price is the market's probability of that "
          "outcome, so the set of prices at one moment gives the market's own 50 / 70 / 80 / 90% ranges for the close. "
          "They are read here at the same moments as our checkpoints, from the middle of the best bid and offer, and "
          f"scored the same way as ours. The market's closing value and ours differ by {mk['close_gap_pct_median']:.2f}% "
          f"at the median and {mk['close_gap_pct_max']:.2f}% at most, so both forecast the same number.")
        w("")
        w(f"{mk['weeks_listed']} finished weeks have prices, {mk['first_week']} to {mk['last_week']}, and "
          f"{mk['weeks_same_target']} of them settle at the Friday 17:00 close. Of the {mk['forecasts_matched']} checkpoint "
          f"forecasts in those weeks, {mk['forecasts_scored']} had enough contracts quoted within "
          f"{mk['max_spread']:.2f} of each other to read all four ranges ({a['weeks']} weeks). Ours are the walk-forward "
          "forecasts of the method in use for the same weeks and checkpoints.")
        w("")
        tab = []
        for name, key in (("Prediction market", "market"), ("Method in use", "ours")):
            x = a[key]
            tab.append({"": name, "50%: coverage": f"{x['cover50']:.1f}%", "50%: width": f"{x['width50']:.2f}%",
                        "70%: coverage": f"{x['cover70']:.1f}%", "70%: width": f"{x['width70']:.2f}%",
                        "80%: coverage": f"{x['cover80']:.1f}%", "80%: width": f"{x['width80']:.2f}%",
                        "90%: coverage": f"{x['cover90']:.1f}%", "90%: width": f"{x['width90']:.2f}%",
                        "Score": f"{x['score']:.3f}", "Centre error": f"{x['centre_error']:.2f}%"})
        w(_md(pd.DataFrame(tab)))
        w("")
        m, o, rg, qt = a["market"], a["ours"], mk["rough_weeks"], mk["quiet_weeks"]
        w(f"The market's 70% range is about {(1 - m['width70'] / o['width70']) * 100:.0f}% narrower than ours and held "
          f"equally often. Its 80% and 90% ranges held less often than ours. On the score, which charges for width and "
          f"for misses, the market is {(a['score_ours_over_market'] - 1) * 100:.1f}% better over all forecasts, and it "
          f"scored better in {a['weeks_market_better']} of {a['weeks']} weeks. Split at the median of each week's largest "
          f"move, the market leads in the quieter half ({qt['market']['score']:.3f} against {qt['ours']['score']:.3f}) and "
          f"ours leads slightly in the rougher half ({rg['ours']['score']:.3f} against {rg['market']['score']:.3f}): the "
          "market gains a little in most weeks and gives it back in the few weeks with large moves. "
          f"The middle of the market's range missed the close by {m['centre_error']:.2f}% on average, the latest price by "
          f"{o['centre_error']:.2f}%, so the market showed no better sense of direction than no change.")
        w("")
        w(f"This is {a['weeks']} weeks from one year, and both sides held their ranges less often than stated in it. "
          "It is enough to say the two are close and that the market is the narrower of the two in ordinary weeks; it "
          "is not enough to rank them. The market's prices are not used in the forecast.")
        w("")

    r2 = json.loads((OUT / "round2_test.json").read_text()) if (OUT / "round2_test.json").exists() else None
    if r2:
        base, det, ms, rl, cal = r2["compared_with"], r2["candidates_detail"], r2["methods"], r2["rule"], r2["calendar"]
        w("## Second round: scheduled events, stock-market volatility and a model for the size of the move")
        w("")
        w("Three ideas, named before any was run. First, gold moves more around the US jobs report, the US inflation "
          "report and Fed decisions, which are scheduled long in advance; the number of each that falls between the data "
          f"cutoff and the close becomes an input. The dates are the publishers' own ({sum(c['dates'] for c in cal.values())} "
          f"dates, {min(c['first'] for c in cal.values())[:4]} to {max(c['last'] for c in cal.values())[:4]}); unscheduled Fed "
          "meetings are left out. Second, the stock market's implied volatility (Cboe VIX), used with a one-day delay. "
          "Third, a boosted model trained to predict the size of the remaining move, not its direction, from all of these. "
          f"Same walk-forward test, same {r2['scored']['forecasts']:,} forecasts and same rule as the main run. The hourly "
          "volatility forecast from the first round is shown for reference.")
        w("")
        tab = []
        for m in sorted(det, key=lambda m: -det[m]["selection"]["gain"]):
            a, b, h = det[m]["selection"], det[m]["holdout"], ms[m]["holdout"]
            tab.append({"Method": DESCRIBE[m], "Name": f"`{m}`",
                        "Better than the method in use, before 2018": f"{a['gain'] * 100:.1f}%",
                        "Years ahead, before 2018": f"{a['years_ahead']} of {a['years']}",
                        "Better, 2018 on": f"{b['gain'] * 100:.1f}%",
                        "Years ahead, 2018 on": f"{b['years_ahead']} of {b['years']}",
                        "70%: coverage 2018 on": f"{h['cover70']:.1f}%", "70%: width 2018 on": f"{h['width70']:.2f}%"})
        hb = ms[base]["holdout"]
        tab.append({"Method": DESCRIBE[base] + " (in use)", "Name": f"`{base}`",
                    "Better than the method in use, before 2018": "", "Years ahead, before 2018": "", "Better, 2018 on": "",
                    "Years ahead, 2018 on": "", "70%: coverage 2018 on": f"{hb['cover70']:.1f}%",
                    "70%: width 2018 on": f"{hb['width70']:.2f}%"})
        w(_md(pd.DataFrame(tab)))
        w("")
        cand = rl["best_candidate"]
        w(f"Under the rule the candidate is `{cand}`, the simplest of those within 1% of the best: "
          f"{rl['gain_vs_best_baseline'] * 100:.1f}% better than `{base}` before 2018 and ahead in "
          f"{rl['years_better'] * 100:.0f}% of {rl['years_tested']} years. The bar is {rl['rule']['min_gain'] * 100:.0f}%, so "
          + (f"`{base}` stays in use." if rl["chosen"] == base else f"`{cand}` passes.")
          + " No candidate reaches the bar before 2018. From 2018 on, the candidates built on the hourly volatility forecast "
          "are about 1.5% better and ahead in almost every year, but those years are the check, not the choice.")
        w("")
        ee = r2["event_effects_pct"]
        w(f"The events do matter. Measured over all weeks, a jobs report still to come goes with a remaining move "
          f"{ee['Thu']['jobs']:.0f}% larger at the Thursday checkpoint and {ee['Mon']['jobs']:.0f}% larger at Monday; a Fed "
          f"decision with {ee['Mon']['fed']:.0f}% at Monday and {ee['Tue']['fed']:.0f}% at Tuesday; an inflation report with "
          f"{ee['Mon']['cpi']:.0f}% at Monday. The score still gains little, because a range that is 10 to 20% too wide or too "
          "narrow in one week costs little. Scaling by volatility at all is worth about 3% over one fixed width (the "
          "last-price baseline), and each refinement of it is worth a fraction of that.")
        w("")
        mc = (mk or {}).get("candidates")
        if mc:
            x = mc["market"]
            tab = [{"": "Prediction market", "Score": f"{x['score']:.3f}", "Score against the market": "1.000",
                    "70%: coverage": f"{x['cover70']:.1f}%", "70%: width": f"{x['width70']:.2f}%",
                    "90%: coverage": f"{x['cover90']:.1f}%", "Weeks ahead of the market": ""}]
            ours = [m for m in sorted(mc["methods"], key=lambda m: mc["methods"][m]["score"]) if m in set(det) | {base}]
            for m in ours:
                x = mc["methods"][m]
                tab.append({"": f"`{m}`", "Score": f"{x['score']:.3f}", "Score against the market": f"{x['score_over_market']:.3f}",
                            "70%: coverage": f"{x['cover70']:.1f}%", "70%: width": f"{x['width70']:.2f}%",
                            "90%: coverage": f"{x['cover90']:.1f}%",
                            "Weeks ahead of the market": f"{x['weeks_better_than_market']} of {mc['weeks']}"})
            w(f"The same methods on the {mc['forecasts']} forecasts shared with the prediction market ({mc['weeks']} weeks in "
              "2026). A score against the market below 1 would mean better than the market:")
            w("")
            w(_md(pd.DataFrame(tab)))
            w("")
            best = mc["methods"][ours[0]]
            w(f"The best of this round on these weeks, `{ours[0]}`, scores {best['score_over_market']:.3f} against the market: "
              f"level with it, not ahead. None of these methods beats the market here, and {mc['weeks']} weeks could not show "
              "it if one did.")
            w("")
        w("What this round shows: the market's lead over the method in use is matched by methods already in hand, and "
          "nothing in this round goes beyond it. The clean way to choose between them is forward: record each method's "
          "ranges and the market's every week, and compare on weeks none of them has seen.")
        w("")


    p3 = json.loads((OUT / "pooled_test.json").read_text()) if (OUT / "pooled_test.json").exists() else None
    o3 = json.loads((OUT / "outside_test.json").read_text()) if (OUT / "outside_test.json").exists() else None
    if p3 and o3:
        from . import outside, pooled
        names = {**pooled.DESCRIBE, **outside.DESCRIBE}
        det3 = {**{k: v for k, v in p3["detail"].items() if k != "har"}, **{k: v for k, v in o3["detail"].items() if k != "har"}}
        ms3 = {**p3["methods"], **o3["methods"]}
        b3 = p3["compared_with"]
        ps, af = p3["detail"]["pool_size"], o3["aftershocks"]["last_fit"]
        w("## Third round: many markets, new ways to describe the data, and two methods from other fields")
        w("")
        w(f"Gold alone gives about {round(p3['gold_rows'] / 4, -2):,.0f} finished weeks, too few for a flexible model to learn from, "
          "whatever its inputs. This round changes what the model is shown and how the outcome is described. Six ideas, "
          "named before any was run:")
        w("")
        w(f"1. **Many markets instead of one.** The same free feed carries currencies, silver, oil, copper, gas and share "
          f"indices. A model is trained on {p3['markets']} markets at once ({p3['rows']:,} week-and-checkpoint rows, "
          f"{p3['rows'] // p3['gold_rows']} times gold's own), with every input a ratio so that markets of different "
          "volatility are comparable, and is then tested on gold alone. A second version is tuned on gold's own weeks "
          "with a very small extra model. A forecast for a gold week uses only weeks, in any market, that ended before it.")
        w("2. **The outcome as a ladder of yes/no questions.** One classifier answers \"will the move, in units of its "
          f"usual size, end above k?\" for {len(p3['ladder_steps'])} values of k. The answers form a whole distribution, so "
          "the range may be lopsided or heavy-tailed in one week and not in another, and its middle may sit away from the "
          "latest price.")
        w("3. **The week's path as a signature.** A fixed-length summary of a path that keeps the order in which moves "
          "happened, used in handwriting recognition. The path has three channels: time, the market's own price, and the "
          "dollar against seven major currencies, so it records which of the two moved first.")
        w("4. **The state of the other markets.** How unsettled the other markets are that week, compared with their own "
          "usual, as added inputs.")
        w("5. **Aftershocks, from seismology.** An hour whose move is over three times the usual hourly move is a shock. "
          "Each shock raises the chance of more for a while, fading fast at first and then slowly, as after an earthquake. "
          "The model gives the number of shocks to expect before the close.")
        w(f"6. **A pretrained general model.** `{o3['pretrained_model']}`, an open model trained by its makers on series from "
          "other fields, used as published with no training on gold. It reads the last 512 prices before the checkpoint.")
        w("")
        w(f"Same walk-forward test, same {p3['scored']['forecasts']:,} forecasts and same rule. Every method's ranges are "
          "calibrated on gold's own past misses, as before.")
        w("")
        tab = []
        for m in sorted(det3, key=lambda m: -det3[m]["selection"]["gain"]):
            a, b, h = det3[m]["selection"], det3[m]["holdout"], ms3[m]["holdout"]
            tab.append({"Method": names[m], "Name": f"`{m}`",
                        "Better than the method in use, before 2018": f"{a['gain'] * 100:.1f}%",
                        "Years ahead, before 2018": f"{a['years_ahead']} of {a['years']}",
                        "Better, 2018 on": f"{b['gain'] * 100:.1f}%",
                        "Years ahead, 2018 on": f"{b['years_ahead']} of {b['years']}",
                        "70%: coverage 2018 on": f"{h['cover70']:.1f}%", "70%: width 2018 on": f"{h['width70']:.2f}%"})
        hb = ms3[b3]["holdout"]
        tab.append({"Method": DESCRIBE[b3] + " (in use)", "Name": f"`{b3}`", "Better than the method in use, before 2018": "",
                    "Years ahead, before 2018": "", "Better, 2018 on": "", "Years ahead, 2018 on": "",
                    "70%: coverage 2018 on": f"{hb['cover70']:.1f}%", "70%: width 2018 on": f"{hb['width70']:.2f}%"})
        w(_md(pd.DataFrame(tab)))
        w("")
        rl3 = p3["rule"]
        w(f"Under the rule the candidate is `{rl3['best_candidate']}`: {rl3['gain_vs_best_baseline'] * 100:.1f}% better than "
          f"`{b3}` before 2018 and ahead in {rl3['years_better'] * 100:.0f}% of {rl3['years_tested']} years. The bar is "
          f"{rl3['rule']['min_gain'] * 100:.0f}%, so " + (f"`{b3}` stays in use." if rl3["chosen"] == b3 else "it passes.")
          + f" It is the largest gain of any method tested so far, and from 2018 on it reaches {ps['holdout']['gain'] * 100:.1f}%, "
          "but those years are the check, not the choice, and they have now been looked at in three rounds.")
        w("")
        w("What each idea showed:")
        w("")
        g2 = det.get("gbm_size") if r2 else None
        plain = {"ln_rv_1d": "the latest session", "ln_rv_5d": "the last 5 sessions", "ln_rv_20d": "the 20-session level itself",
                 "ln_rv_60d": "the last 60 sessions", "ln_rv_week": "the week so far", "ln_atr14": "the 14-session range",
                 "ln_wvol26": "26 weeks of weekly moves", "ln_wvol52": "52 weeks of weekly moves", "ln_vix": "stock-market volatility"}
        w(f"- **Many markets: a real but small gain.** The pooled size model is {ps['selection']['gain'] * 100:.1f}% better "
          f"before 2018 and {ps['holdout']['gain'] * 100:.1f}% better from 2018 on."
          + (f" The same kind of model trained on gold alone (second round) reached {g2['selection']['gain'] * 100:.1f}% and "
             f"{g2['holdout']['gain'] * 100:.1f}%." if g2 else "")
          + " Tuning on gold afterwards changed nothing: what the model learns about the size of a remaining move is common "
          "to markets, and gold's own weeks add no correction to it.")
        top = list(p3["largest_inputs_last_fit"]["pool_size"].items())[:5]
        w("- **What that model relies on.** Its largest inputs in the latest fit are all volatility measured over a recent "
          "stretch, set against the 20-session norm: " + ", ".join(f"{plain.get(k, k)} ({v * 100:.0f}%)" for k, v in top)
          + ", each with its share of what the model gains from its inputs. Scheduled events and stock-market volatility follow. No input describing the shape or direction of the "
          "week's path is among the first ten.")
        dl = p3["direction"]["pool_ladder"]
        w(f"- **The ladder: no gain.** It is {abs(det3['pool_ladder']['selection']['gain']) * 100:.1f}% worse before 2018 and "
          f"{det3['pool_ladder']['holdout']['gain'] * 100:.1f}% better after. Its middle pointed the right way in "
          f"{dl['pointed_right_pct']:.1f}% of {dl['forecasts']:,} forecasts, and its error as a point forecast was "
          f"{dl['centre_error_pct']:.3f}% of the price against {dl['latest_price_error_pct']:.3f}% for the latest price. "
          f"Gold closed higher than the checkpoint price in {p3['direction']['closed_higher_share']:.1f}% of cases. With "
          f"{p3['rows'] // p3['gold_rows']} times the data and a free shape, the model still found no direction and no "
          "lopsidedness worth having.")
        w(f"- **The signature and the other markets' state: no gain.** Added to the size model they give "
          f"{det3['pool_size_sig']['selection']['gain'] * 100:.1f}% and {det3['pool_size_world']['selection']['gain'] * 100:.1f}% "
          f"before 2018, against {ps['selection']['gain'] * 100:.1f}% without them. The order of gold's and the dollar's moves "
          "within the week carries nothing more about the close.")
        eff = o3["aftershocks"]["effect_on_size"]
        w(f"- **Aftershocks: real clustering, little new information.** {af['shock_share_of_hours_pct']:.1f}% of hours are "
          f"shocks; the fit attributes {af['caused_by_earlier_shocks_pct']:.0f}% of them to earlier shocks, with "
          f"{af['effect_left_after_a_day_pct']:.0f}% of a shock's effect still to come after a day and "
          f"{af['effect_left_after_a_week_pct']:.0f}% after a week. The range built from that alone is "
          f"{det3['aftershock']['selection']['gain'] * 100:.1f}% better before 2018 and "
          f"{det3['aftershock']['holdout']['gain'] * 100:.1f}% after, about the same as the hourly volatility forecast: "
          "recent volatility already carries the aftershock effect. When the expected shock rate was in its top fifth, the "
          f"remaining move differed from what the session range implied by {min(e['top_fifth_vs_rest_pct'] for e in eff.values()):+.0f}% "
          f"to {max(e['top_fifth_vs_rest_pct'] for e in eff.values()):+.0f}%, depending on the checkpoint.")
        sr = o3["since_model_release"]
        w(f"- **The pretrained model: worse.** Used whole it is {abs(det3['pretrained']['selection']['gain']) * 100:.1f}% worse "
          f"before 2018 and {abs(det3['pretrained']['holdout']['gain']) * 100:.1f}% worse after; taking only its width, "
          f"{abs(det3['pretrained_width']['selection']['gain']) * 100:.1f}% worse and "
          f"{det3['pretrained_width']['holdout']['gain'] * 100:.1f}% better. On the {sr['forecasts']} forecasts made after its "
          f"weights were fixed, its score is {sr['pretrained']:.3f} times that of the method in use. A general sense of how "
          "series behave does not replace a volatility measure made for this market.")
        w("")
        lm = o3["large_moves"]
        w(f"Large moves stay the weak point of every method. On the tenth of forecasts after which gold moved most "
          f"({lm[b3]['forecasts']} forecasts), the 90% range of the method in use held {lm[b3]['cover90']:.0f}% of the time, "
          f"the aftershock model's {lm['aftershock']['cover90']:.0f}% and the pretrained model's {lm['pretrained']['cover90']:.0f}%. "
          "None of them sees those weeks coming.")
        w("")
        mc = (mk or {}).get("candidates")
        if mc:
            x = mc["market"]
            tab = [{"": "Prediction market", "Score against the market": "1.000", "70%: coverage": f"{x['cover70']:.1f}%",
                    "70%: width": f"{x['width70']:.2f}%", "Weeks ahead of the market": "", "If the weeks are redrawn": ""}]
            for m in sorted([m for m in mc["methods"] if m in det3 or m == b3], key=lambda m: mc["methods"][m]["score"]):
                x = mc["methods"][m]
                r = x["resampled"]
                tab.append({"": f"`{m}`", "Score against the market": f"{x['score_over_market']:.3f}",
                            "70%: coverage": f"{x['cover70']:.1f}%", "70%: width": f"{x['width70']:.2f}%",
                            "Weeks ahead of the market": f"{x['weeks_better_than_market']} of {mc['weeks']}",
                            "If the weeks are redrawn": f"{r['ratio_5th']:.2f} to {r['ratio_95th']:.2f}, ahead in {r['draws_ahead_pct']:.0f}%"})
            w(f"Against the prediction market, on the {mc['forecasts']} shared forecasts ({mc['weeks']} weeks in 2026). Below 1 "
              "is better than the market. The last column redraws the weeks at random 4,000 times: the range the score "
              "falls in nine times in ten, and how often the method comes out ahead.")
            w("")
            w(_md(pd.DataFrame(tab)))
            w("")
            bp = mc["methods"]["pool_size"]
            w(f"The many-market models are the first of ours to score below the market: `pool_size` at "
              f"{bp['score_over_market']:.3f}, ahead in {bp['weeks_better_than_market']} of {mc['weeks']} weeks. Redrawing the "
              f"weeks puts that score anywhere from {bp['resampled']['ratio_5th']:.2f} to {bp['resampled']['ratio_95th']:.2f}, "
              f"ahead in {bp['resampled']['draws_ahead_pct']:.0f}% of draws. That is level with the market, not a lead that "
              "can be claimed.")
            w("")
        cb = (mk or {}).get("combined")
        if cb:
            tab = []
            for m, x in cb["blends"].items():
                r = x["resampled"]
                tab.append({"Blended with the market": f"`{m}`", "Alone": f"{x['alone']['score'] / cb['market']['score']:.3f}",
                            "Blend": f"{x['blend_over_market']:.3f}", "Blend: 70% coverage": f"{x['blend']['cover70']:.1f}%",
                            "Blend: 70% width": f"{x['blend']['width70']:.2f}%",
                            "Weeks the blend is ahead of the market": f"{x['weeks_blend_better_than_market']} of {cb['weeks']}",
                            "If the weeks are redrawn": f"{r['ratio_5th']:.2f} to {r['ratio_95th']:.2f}, ahead in {r['draws_ahead_pct']:.0f}%"})
            w("A blend with the market, the plain average of the two ranges bound by bound, with nothing fitted. Scores are "
              "against the market alone. Here every range, the market's included, is scored against our closing price, so "
              "the figures differ slightly from the table above:")
            w("")
            w(_md(pd.DataFrame(tab)))
            w("")
            w("Blending gains almost nothing. A blend beats its members when their misses fall in different weeks; ours and "
              "the market's sit around the same price and miss in the same weeks.")
            w("")
        w("What this round shows. Changing how the data is described did not uncover new information: the ladder, the "
          "signature, the other markets' state, the aftershock count and the pretrained model all end where a good "
          "volatility measure already was. Giving the model far more examples did help, by about 1 to 2% of the score, and "
          "brought the range level with the prediction market. The width of the range is set by how much gold moves, and "
          "in three rounds nothing has measured that more than a percent or two better than recent volatility does.")
        w("")

    a4 = json.loads((OUT / "after_test.json").read_text()) if (OUT / "after_test.json").exists() else None
    if a4:
        inc, base4 = a4["incidents"], a4["compared_with"]
        w("## Fourth round: what happens to the close after an incident")
        w("")
        w("News moves the price within minutes, so by the time of a forecast the price already holds it. This round asks "
          "what is left: once an incident has happened, how far does the week's close end from the price just after it, "
          "and does the first reaction carry on? The earlier rounds gave the methods the events still to come; this one "
          "gives them the events already released.")
        w("")
        w(f"The measurement, {inc['first'][:4]} to {inc['last'][:4]}. For each incident, the gap from the price at the end of "
          "its hour to that week's close, as a share of the price. A sudden large move is an hour that moved more than "
          f"{inc['shock_threshold']:.0f} times the usual hourly amount with no scheduled release in it. Ordinary hours are "
          "hours at the same time of the week with neither:")
        w("")
        tab = []
        for k, v in inc["kinds"].items():
            tab.append({"Incident": v["name"], "Cases": f"{v['cases']:,}", "Trading hours left (median)": f"{v['hours_left_median']:.0f}",
                        "Half the time within": f"{v['gap_median_pct']:.2f}%", "9 in 10 within": f"{v['gap_90_pct']:.2f}%",
                        "Ordinary hours, 9 in 10 within": f"{v['ordinary_gap_90_pct']:.2f}%",
                        "Wider than ordinary": f"{v['wider_than_ordinary_pct']:.0f}%",
                        "First reaction carried on": f"{v['carried_on_pct']:.1f}%",
                        "Undone by the close": f"{v['undone_by_close_pct']:.1f}%"})
        w(_md(pd.DataFrame(tab)))
        w("")
        halves = "; ".join(f"{v['name']} {v['first_half']['wider_than_ordinary_pct']:.0f}% and {v['second_half']['wider_than_ordinary_pct']:.0f}%"
                           for v in inc["kinds"].values())
        w("\"Wider than ordinary\" compares the gaps after each is divided by the usual hourly move at the time, measured "
          f"before the incident. Before and from 2015: {halves}. \"Undone by the close\" is the share of cases in which "
          "the close ended on the other side of the price that stood before the incident.")
        w("")
        w("So the gap to the close is wider after an incident, not narrower, most of all after a Fed decision. The first "
          "reaction says nothing about direction: it carried on to the close about half the time for every kind. The Fed "
          f"figure rests on {inc['kinds']['fed']['cases']} decisions and is within what chance gives.")
        w("")
        w("The test. Five methods were given the events already released in the week, under the same rule as before. "
          f"An input is used only once it has been seen in {a4['min_seen']} earlier weeks. Each is set against the same "
          "method without the new inputs:")
        w("")
        names = {**DESCRIBE, "pool_size_after": "Size model trained on all markets, with the events already released this week as added inputs"}
        tab = []
        for m in a4["candidates"]:
            add, det = a4["added_by_the_new_inputs"][m], a4["detail"][m]
            tab.append({"Method": names.get(m, m), "Set against": f"`{add['selection']['against']}`",
                        "Added before 2018": f"{add['selection']['gain'] * 100:.2f}%",
                        "Added 2018 on": f"{add['holdout']['gain'] * 100:.2f}%",
                        "Against the method in use, before 2018": f"{det['selection']['gain'] * 100:.2f}%",
                        "Against the method in use, 2018 on": f"{det['holdout']['gain'] * 100:.2f}%"})
        w(_md(pd.DataFrame(tab)))
        w("")
        r4 = a4["rule"]
        w(f"Rule outcome: the best candidate is `{r4['best_candidate']}`, {r4['gain_vs_best_baseline'] * 100:.2f}% better "
          f"before 2018 against a bar of {r4['rule']['min_gain'] * 100:.0f}%, ahead in "
          f"{r4['years_better'] * 100:.0f}% of years. The method in use stays `{r4['chosen']}`.")
        w("")
        fed = a4["after_event"]["fed"]
        cp = ", ".join(f"{k} {v}" for k, v in fed["by_checkpoint"].items() if v)
        w(f"Forecasts made after a Fed decision in the same week ({cp}), against all other forecasts:")
        w("")
        tab = []
        for m in [base4, "atr_after", "har", "har_after", "pool_size", "pool_size_after"]:
            if m not in fed:
                continue
            g = fed[m]
            tab.append({"Method": f"`{m}`", "Forecasts after": g["after"]["forecasts"],
                        "70% range held, after": f"{g['after']['cover70']:.1f}%", "90% range held, after": f"{g['after']['cover90']:.1f}%",
                        "70% range held, other": f"{g['other']['cover70']:.1f}%", "90% range held, other": f"{g['other']['cover90']:.1f}%",
                        "70% held after, 2018 on": f"{g['after_since_2018']['cover70']:.1f}% of {g['after_since_2018']['forecasts']}"})
        w(_md(pd.DataFrame(tab)))
        w("")
        eff = a4["size_after_event_pct"]
        fe = ", ".join(f"{eff[c]['fed']['larger_pct']:.0f}% at the {c} checkpoint ({eff[c]['fed']['weeks']} weeks)"
                       for c in ("Tue", "Wed", "Thu") if "fed" in eff.get(c, {}))
        w(f"What this round shows. The method in use is too narrow after a Fed decision: its 70% range held "
          f"{fed[base4]['after']['cover70']:.1f}% of {fed[base4]['after']['forecasts']} such forecasts against "
          f"{fed[base4]['other']['cover70']:.1f}% of the others. Given the session range, the remaining move was larger by {fe}. "
          f"Telling the method that a decision has been released brings its 70% range back to {fed['atr_after']['after']['cover70']:.1f}% "
          f"over the whole history, though not its 90% range ({fed['atr_after']['after']['cover90']:.1f}%). "
          "Such forecasts are about 8% of all forecasts, so the score moves by under 1%. The hourly volatility forecast and "
          "the many-market model gain nothing from the new inputs, most likely because the latest session's volatility "
          "already tells them. From 2018 on, every method's 70% range held 60 to 66% of the forecasts made after a decision; two "
          "forecasts come from each such week, so this rests on about 70 weeks and is not firm. Inflation reports leave "
          "no measurable trace by the checkpoints, and a jobs report almost always comes on Friday, after the last checkpoint.")
        w("")

    nc = json.loads((OUT / "near_close_test.json").read_text()) if (OUT / "near_close_test.json").exists() else None
    if nc:
        rows = {(r["hours"], r["method"], r["period"]): r for r in nc["rows"]}
        short = [rows[(H, "atr_14d", per)]["cover70"] for H in nc["hours_before_close"] if H <= 3
                 for per in ("selection", "holdout")]
        w("## The final day before a close")
        w("")
        w(f"Forecasts made in the final hours were too narrow. Calibrated on all past weeks, the 70% range made one to "
          f"three hours before the close held {min(short):.0f} to {max(short):.0f}% of the time. Calibrated on the latest two "
          "years only, it holds about as stated, at no cost on the score. The table shows how often the 70% range held:")
        w("")
        tab = []
        for H in nc["hours_before_close"]:
            a0, a1 = rows[(H, "atr_14d", "selection")], rows[(H, "atr_14d", "holdout")]
            b0, b1 = rows[(H, "atr_recent2y", "selection")], rows[(H, "atr_recent2y", "holdout")]
            tab.append({"Hours before the close": H, "All history, before 2018": f"{a0['cover70']:.1f}%",
                        "All history, 2018 on": f"{a1['cover70']:.1f}%", "Two years, before 2018": f"{b0['cover70']:.1f}%",
                        "Two years, 2018 on": f"{b1['cover70']:.1f}%",
                        "Score 2018 on: all history": f"{a1['score']:.3f}", "Score 2018 on: two years": f"{b1['score']:.3f}"})
        w(_md(pd.DataFrame(tab)))
        w("")
        w("A forecast made with fewer than 24 hours left now uses the two-year calibration (`atr_recent2y`). The Monday to "
          "Thursday checkpoint forecasts are unchanged. A five-year window repaired only part of the shortfall. Why the "
          "full history falls short in the final hours was not investigated.")
        w("")

    w("## Limits")
    w("")
    w("- The ranges are wide. This is a measured property of gold's weekly close, not a setting that can be tightened without losing coverage.")
    w("- Coverage is an average over many weeks. It is not a promise for any one week, and misses cluster in turbulent stretches.")
    w(f"- One provider's quotes, from 2003. Weeks without a normal Friday session ({len(fin) - n_elig} of {len(fin):,}) are outside the main test; the few that end on Thursday are checked separately and too few to calibrate on.")
    w("- The next-week ranges use the method chosen for this week's close. No other method was tried for that distance beyond the two shown, so a better one may exist.")
    w("- The selection rule's thresholds (2%, 60%, 1%) were set by judgement before the run. A different threshold could pick a different, near-identical method.")
    w("- The years from 2018 have now been looked at in four rounds of candidates. They are no longer an untouched check for a method chosen from here on; the live record is.")
    w("- The many-market models are a back-test only. The other markets' prices are read for completed months, the dollar pairs to the latest day, and nothing in the weekly job fetches them yet.")
    w("- The pretrained model's weights date from November 2024. Whether gold prices were among its makers' training series for earlier weeks was not checked; it scored worse than the method in use in both periods, so the question does not change the result.")
    w("- Generalised additive models and random forests were not run. Given that linear, boosted and matching methods found nothing in the trajectory, they were not expected to change the result; that is an expectation, not a test.")
    w("- The back-test is computed after the fact. The live record in `ledger.csv` starts in December 2026 and means little until it holds a few dozen scored weeks.")
    w("")
    w("## Files")
    w("")
    w("| File | What it holds |")
    w("|---|---|")
    w("| `backtest_ledger.csv` | Every walk-forward forecast of the method in use: checkpoint, data cutoff, four ranges in USD, actual close, inside or not |")
    w("| `backtest_summary.csv` | Coverage, widths and scores for every method, checkpoint, period and condition |")
    w("| `selection.json` | The selection rule, every method's score, the method chosen and the one in use |")
    w("| `implied_test.json` | The implied-volatility test: scores, coverage, widths and the rule's outcome |")
    w("| `band_test.json` | Fixed-band probabilities: stated against what happened |")
    w("| `round2_test.json` | The second round of candidates: scores, coverage, the rule's outcome and the measured effect of each event |")
    w("| `pooled_test.json` | Third round, many-market models: markets and rows used, scores, the rule's outcome, the direction check and the largest inputs |")
    w("| `outside_test.json` | Third round, aftershock and pretrained models: the fitted aftershock numbers, scores, large-move coverage |")
    w("| `after_test.json` | Fourth round: the gap from an incident to the close, the test of the released-events inputs, and coverage after each kind of event |")
    w("| `near_close_test.json` | The final hours before a close: coverage with all history and with the latest two years |")
    w("| `market_test.json`, `market_compare.csv` | The prediction-market comparison: both sides' ranges, closes and scores |")
    w("| `next_week.json`, `next_week_summary.csv` | Coverage, widths and scores of the next-week ranges, and the results for weeks that end on Thursday |")
    w("| `next_week_ledger.csv` | Every walk-forward next-week forecast of the method in use, with the actual close |")
    w("| `ledger.csv` | Live forecasts for this week's and next week's close, appended once, never edited |")
    w("| `ledger_scores.csv` | Outcomes of live forecasts, written after each week closes |")
    w("| `LATEST.md` | The current forecast for this week's and next week's close |")
    w("")
    return "\n".join(L)


if __name__ == "__main__":
    text = build()
    (OUT / "REPORT.md").write_text(text)
    print(text)
