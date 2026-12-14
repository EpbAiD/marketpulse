#!/usr/bin/env python3
"""
MarketPulse — market risk dashboard.

Written for someone who wants to avoid large losses. It answers three
questions, in this order:
  1. How risky does each market look for the next two weeks?
  2. How much should I hold, for a loss I say I can live with?
  3. How often has this page been right?

It never says whether prices will rise or fall, and never says buy or sell.
Everything shown comes from the files the daily risk job commits.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

BASE_DIR = Path(__file__).parent.parent
sys.path.append(str(BASE_DIR))

from scorecard import config as C  # noqa: E402
from scorecard import planner, scoring  # noqa: E402

DATA = C.OUT_DIR if C.OUT_DIR.is_absolute() else BASE_DIR / C.OUT_DIR

st.set_page_config(page_title="MarketPulse — Market Risk", page_icon=None, layout="wide",
                   initial_sidebar_state="collapsed")

# One blue for what we said, one orange for misses, grays for everything else.
BLUE, BLUE_WASH, ORANGE = "#257de0", "#cce3fd", "#f47230"
INK, INK_SOFT, GRID = "#191919", "#666666", "#ebebeb"
CHIP = {"Low": ("#eef1f4", "#3d4852"), "Normal": ("#eef1f4", "#3d4852"),
        "High": ("#fde9c8", "#7a4a00"), "n/a": ("#f3f3f3", "#666666")}

# Plain names for the methods. The page describes what a method does, not how it is built.
METHOD = {
    "naive": "Baseline: same as the last 10 days",
    "average": "Baseline: five-year average",
    "simple": "Statistical model",
    "nhits": "Neural network A",
    "nbeatsx": "Neural network B",
    "patchtst": "Neural network C",
    "blend": "Statistical and neural combined",
}

st.markdown("""
<style>
    #MainMenu, footer, header {visibility: hidden;}
    .block-container {padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1180px;}
    h1 {font-weight: 400; font-size: 2.0rem; color: #191919; letter-spacing: -0.4px; margin-bottom: 0;}
    h2 {font-weight: 500; font-size: 1.3rem; color: #191919; margin-top: 2.2rem;
        border-bottom: 1px solid #ebebeb; padding-bottom: 0.35rem;}
    .lede {color: #444; font-size: 1.02rem; max-width: 780px;}
    .tile {background: #f7f8fa; border-radius: 6px; padding: 0.9rem 1.1rem; height: 100%;}
    .tile .k {color: #666; font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.5px;}
    .tile .v {color: #191919; font-size: 1.75rem; font-weight: 500; line-height: 1.25;}
    .tile .s {color: #666; font-size: 0.85rem;}
    table.risk {border-collapse: collapse; width: 100%; font-size: 0.95rem;}
    table.risk th {text-align: left; color: #666; font-weight: 500; font-size: 0.74rem;
        text-transform: uppercase; letter-spacing: 0.5px; padding: 0.45rem 0.6rem;
        border-bottom: 1px solid #dcdcdc;}
    table.risk td {padding: 0.55rem 0.6rem; border-bottom: 1px solid #f0f0f0; color: #191919;}
    table.risk td.num {font-variant-numeric: tabular-nums;}
    .chip {display: inline-block; padding: 0.12rem 0.6rem; border-radius: 10px; font-size: 0.82rem;
        font-weight: 600;}
    .note {color: #666; font-size: 0.86rem;}
    .callout {background: #f7f8fa; border-left: 3px solid #257de0; padding: 0.8rem 1.1rem;
        border-radius: 3px; font-size: 0.98rem;}
    .small {color: #666; font-size: 0.78rem; border-top: 1px solid #ebebeb; padding-top: 0.6rem;
        margin-top: 2.2rem;}
</style>
""", unsafe_allow_html=True)


# ----------------------------------------------------------------------------
# Data
# ----------------------------------------------------------------------------
@st.cache_data(ttl=900)
def load() -> dict | None:
    need = ["forecasts.csv", "state.json", "backtest.parquet", "level_evidence.csv"]
    if any(not (DATA / f).exists() for f in need):
        return None
    text = {c: str for c in ("asof_date", "asset", "entrant", "role", "version")}
    forecasts = pd.read_csv(DATA / "forecasts.csv", dtype=text, keep_default_na=False,
                            na_values={c: [""] for c in ("range_lo", "range_hi", "usual_vol")})
    scores = pd.read_csv(DATA / "scores.csv", dtype=text) if (DATA / "scores.csv").exists() else pd.DataFrame()
    backtest = pd.read_parquet(DATA / "backtest.parquet")
    backtest["asof_date"] = pd.to_datetime(backtest["asof_date"]).dt.strftime("%Y-%m-%d")
    return {
        "forecasts": forecasts,
        "scores": scores,
        "backtest": backtest,
        "state": json.loads((DATA / "state.json").read_text()),
        "evidence": pd.read_csv(DATA / "level_evidence.csv"),
        "limits": pd.read_csv(DATA / "limit_evidence.csv") if (DATA / "limit_evidence.csv").exists() else None,
        "designs": json.loads((DATA / "designs.json").read_text()) if (DATA / "designs.json").exists() else None,
        "design_days": (pd.read_csv(DATA / "design_forecasts.csv", dtype=str).groupby("design")["asof_date"].nunique().to_dict()
                        if (DATA / "design_forecasts.csv").exists() else {}),
    }


def is_price(asset: str) -> bool:
    return C.ASSETS[asset]["kind"] == "return"


def fmt_move(asset: str, x: float) -> str:
    if pd.isna(x):
        return "n/a"
    return f"{x * 100:+.1f}%" if is_price(asset) else f"{x:+.2f} pts"


def pct0(x: float) -> str:
    return "none" if abs(x) < 0.005 else f"{x * 100:.0f}%"


def chip(level: str) -> str:
    bg, fg = CHIP[level]
    return f'<span class="chip" style="background:{bg};color:{fg};">{level}</span>'


def tile(label: str, value: str, sub: str) -> str:
    return f'<div class="tile"><div class="k">{label}</div><div class="v">{value}</div><div class="s">{sub}</div></div>'


data = load()

st.markdown("# Market risk today")
st.markdown('<p class="lede">For people who want to avoid large losses. Each trading day this page says how '
            'rough the next two weeks are likely to be in eight markets, and shows how often it has been '
            'right. It does not predict whether prices will rise or fall.</p>', unsafe_allow_html=True)

if data is None:
    st.info("The first risk report will appear here after the next US market close.")
    st.stop()

state, forecasts, evidence = data["state"], data["forecasts"], data["evidence"]
pub = state["published"]["entrant"]
asof = forecasts["asof_date"].max()
today = forecasts[(forecasts["asof_date"] == asof) & (forecasts["entrant"] == pub)
                  & (forecasts["role"] != "challenger")].set_index("asset")
today = today.reindex([a for a in C.ASSETS if a in today.index])
today["ratio"] = today["vol"].astype(float) / today["usual_vol"].astype(float)
today["level"] = today["ratio"].map(scoring.risk_level)
ev = evidence.set_index(["asset", "level"])

live = data["scores"]
live_pub = live[(live["entrant"] == pub) & (live["role"] != "challenger")] if len(live) else live
back_pub = data["backtest"][data["backtest"]["entrant"] == pub]
use_live = len(live_pub) and live_pub["asof_date"].nunique() >= C.HEALTH_WINDOW
record = live_pub if use_live else back_pub
record_name = "live record" if use_live else "test on past data"
held = record["inside"].mean() * 100

# ----------------------------------------------------------------------------
# Headline
# ----------------------------------------------------------------------------
high = [C.ASSETS[a]["name"] for a in today.index if today.loc[a, "level"] == "High"]
sp = today.loc["GSPC"] if "GSPC" in today.index else None
c1, c2, c3 = st.columns(3)
if sp is not None:
    c1.markdown(tile("US shares (S&P 500)", f"{sp['level']} risk",
                     f"Moves expected to be {sp['ratio']:.1f} times their usual size"), unsafe_allow_html=True)
c2.markdown(tile("Markets at high risk", f"{len(high)} of {len(today)}",
                 ", ".join(high) if high else "None today"), unsafe_allow_html=True)
c3.markdown(tile("Ranges that held", f"{held:.0f}%",
                 f"Target 80%. From the {record_name}, {record['asof_date'].nunique():,} days."),
            unsafe_allow_html=True)
st.markdown(f'<p class="note" style="margin-top:0.6rem;">Based on prices at the US close of {asof}. '
            'Looks ahead 10 trading days, about two weeks.</p>', unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# Risk right now
# ----------------------------------------------------------------------------
st.markdown("## Risk right now")
left, right = st.columns([1.05, 1])
with left:
    rows = ""
    for a, r in today.iterrows():
        rows += (f"<tr><td>{C.ASSETS[a]['name']}</td><td>{chip(r['level'])}</td>"
                 f"<td class='num'>{r['ratio']:.1f}x usual</td>"
                 f"<td class='num'>{fmt_move(a, r['range_lo'])} to {fmt_move(a, r['range_hi'])}</td></tr>")
    st.markdown("<table class='risk'><tr><th>Market</th><th>Risk level</th><th>Size of moves expected</th>"
                f"<th>Likely range, next 10 trading days</th></tr>{rows}</table>", unsafe_allow_html=True)
    st.markdown('<p class="note">The likely range should contain the actual move 8 times out of 10. '
                'High starts at 1.25 times the usual size of moves for that market; Low is below 0.8 times.</p>',
                unsafe_allow_html=True)
with right:
    bars = today[[is_price(a) for a in today.index]].iloc[::-1]
    names = [C.ASSETS[a]["name"] for a in bars.index]
    lo, hi = bars["range_lo"].astype(float) * 100, bars["range_hi"].astype(float) * 100
    fig = go.Figure(go.Bar(
        y=names, x=hi - lo, base=lo, orientation="h", width=0.34, marker_color=BLUE,
        customdata=np.column_stack([lo, hi]),
        hovertemplate="%{y}<br>%{customdata[0]:+.1f}% to %{customdata[1]:+.1f}%<extra></extra>"))
    for n, a, b in zip(names, lo, hi):
        fig.add_annotation(x=a, y=n, text=f"{a:+.1f}%", showarrow=False, xanchor="right", xshift=-6,
                           font=dict(size=12, color=INK_SOFT))
        fig.add_annotation(x=b, y=n, text=f"{b:+.1f}%", showarrow=False, xanchor="left", xshift=6,
                           font=dict(size=12, color=INK_SOFT))
    span = max(abs(lo.min()), hi.max()) * 1.28
    fig.update_layout(
        title=dict(text="Likely range for the next 10 trading days", font=dict(size=14, color=INK)),
        height=330, margin=dict(l=10, r=10, t=44, b=30), plot_bgcolor="white", paper_bgcolor="white",
        xaxis=dict(range=[-span, span], ticksuffix="%", gridcolor=GRID, zeroline=True, zerolinecolor="#9c9c9c",
                   zerolinewidth=1, tickfont=dict(color=INK_SOFT)),
        yaxis=dict(tickfont=dict(color=INK, size=13)), showlegend=False)
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

st.markdown(
    '<div class="callout"><b>High risk means bigger moves in both directions.</b> It does not mean prices '
    'will fall, so it is not a reason to sell. It is a reason to be careful with new money, and to avoid '
    'decisions made in a hurry.</div>', unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# How much should I hold?
# ----------------------------------------------------------------------------
st.markdown("## How much should I hold?")
st.markdown('<p class="lede">You choose the loss you can live with. The page works out what share of your '
            'money to keep invested so that a bad two weeks stays inside it, and what share to keep safe. It '
            'works the same for any amount.</p>', unsafe_allow_html=True)
PLAN_LABEL = {"shares": "US shares", "shares_gold": "US shares and gold (3 parts to 1)"}
PART = {"GSPC": "a US share fund", "GOLD": "gold"}
q1, q2 = st.columns(2)
limit = q1.selectbox("Most you can stand to lose in a bad two weeks", planner.LIMITS, index=1,
                     format_func=lambda x: f"{x * 100:.0f}% of your money")
plan = q2.selectbox("Invested in", list(planner.PLANS), format_func=lambda k: PLAN_LABEL[k])
split = planner.PLANS[plan]
if all(a in today.index and not pd.isna(today.loc[a, "range_lo"]) for a in split):
    bad = {a: float(today.loc[a, "range_lo"]) for a in split}
    frac = planner.share_to_hold(limit, split, bad)
    invested = round(frac * 100)
    loss = min(limit, frac * sum(w * abs(bad[a]) for a, w in split.items())) * 100
    if len(split) == 1:
        parts = f"Of your money, in {PART[next(iter(split))]}"
    else:
        parts = "Of your money: " + ", ".join(f"{frac * w * 100:.0f}% in {PART[a]}" for a, w in split.items())
    k1, k2, k3 = st.columns(3)
    k1.markdown(tile("Keep invested", f"{invested}%", parts), unsafe_allow_html=True)
    k2.markdown(tile("Keep safe", f"{100 - invested}%", "Of your money, in cash or a savings account"),
                unsafe_allow_html=True)
    k3.markdown(tile("A bad two weeks", f"about -{loss:.1f}%".replace(".0%", "%"),
                     "Of your money. Expect worse than this about 1 time in 10"), unsafe_allow_html=True)
    st.markdown('<p class="note">The share to keep invested goes down when risk rises and back up when it '
                'calms. Look again every two weeks. These figures are for US shares and gold, priced in US dollars. '
                'They do not apply to the shares of other countries.</p>', unsafe_allow_html=True)
else:
    st.info("Today's figures for this choice are not available yet.")

if data["limits"] is not None:
    le = data["limits"]
    le = le[le["plan"] == plan]
    start_year = str(le["start"].iloc[0])[:4]
    order = [("cash", None, "Kept it all in cash")] + [("limit", x, f"Followed a {x * 100:.0f}% limit") for x in planner.LIMITS] \
        + [("full", None, "Stayed fully invested")]
    rows = ""
    for choice, x, label in order:
        g = le[(le["choice"] == choice) & (le["limit"].isna() if x is None else np.isclose(le["limit"], x))]
        if g.empty:
            continue
        g = g.iloc[0]
        chosen = choice == "limit" and np.isclose(x, limit)
        style = " style='background:#f0f6fe;font-weight:600;'" if chosen else ""
        rows += (f"<tr{style}><td>{label}{' (your choice)' if chosen else ''}</td>"
                 f"<td class='num'>{g['end_value'] / planner.START_VALUE * 100:,.0f}</td><td class='num'>{g['growth_per_year'] * 100:.1f}%</td>"
                 f"<td class='num'>{pct0(g['worst_fall'])}</td><td class='num'>{pct0(g['worst_two_weeks'])}</td></tr>")
    st.markdown(f"<p style='margin-top:1.2rem;'><b>What each choice would have done since {start_year}</b></p>"
                "<table class='risk'><tr><th>What the person did</th><th>Every 100 became</th><th>Growth per year</th>"
                f"<th>Worst fall along the way</th><th>Worst two weeks</th></tr>{rows}</table>", unsafe_allow_html=True)
    st.markdown('<p class="note">Tested on real prices, reviewed every two weeks, with trading costs and dividends '
                'counted and tax left out. The limit is not a guarantee: it should hold about 9 times in 10, and '
                'the worst two weeks in the table went well beyond it. This is a calculator for a limit you '
                'choose. It is not advice about what you should do with your money.</p>', unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# What each level has meant
# ----------------------------------------------------------------------------
st.markdown("## What each risk level has meant")
since = str(evidence["since"].iloc[0])
st.markdown(f'<p class="note">What followed each level since {since[:4]}, judged only on what was known on each '
            'day. Each figure is the fall that was exceeded in 1 two-week period out of 10, measured at the '
            'lowest point. For the 10-year yield it is the size of move in either direction.</p>',
            unsafe_allow_html=True)
rows = ""
for a in today.index:
    cells = ""
    for lv in scoring.LEVELS:
        x = ev.loc[(a, lv), "deep"] if (a, lv) in ev.index else np.nan
        cells += "<td class='num'>" + ("n/a" if pd.isna(x) else f"{x * 100:.1f}%" if is_price(a)
                                       else f"±{abs(x):.2f} pts") + "</td>"
    up = ev.loc[(a, "High"), "higher"] if (a, "High") in ev.index else np.nan
    rows += (f"<tr><td>{C.ASSETS[a]['name']}</td>{cells}"
             f"<td class='num'>{'n/a' if pd.isna(up) else f'{up * 100:.0f}%'}</td></tr>")
st.markdown("<table class='risk'><tr><th>Market</th><th>After Low</th><th>After Normal</th><th>After High</th>"
            f"<th>Ended higher after High</th></tr>{rows}</table>", unsafe_allow_html=True)
st.markdown('<p class="note">The last column is why High is not a signal to sell: after a High reading, most '
            'markets still ended the two weeks higher more often than lower.</p>', unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# Has it been right?
# ----------------------------------------------------------------------------
st.markdown("## Has it been right?")
h1, h2 = st.columns([1, 1])
which = h1.selectbox("Market ", list(today.index), format_func=lambda a: C.ASSETS[a]["name"], key="hist")
window = h2.radio("Period", ["Last 12 months", "Everything"], horizontal=True)
hist = pd.concat([back_pub, live_pub], ignore_index=True) if len(live_pub) else back_pub
hist = hist[(hist["asset"] == which)].dropna(subset=["range_lo", "range_hi"]).sort_values("asof_date")
hist = hist.drop_duplicates("asof_date", keep="last")
if window == "Last 12 months":
    hist = hist.tail(250)
k = 100 if is_price(which) else 1
unit = "%" if is_price(which) else " pts"
x = pd.to_datetime(hist["asof_date"])
miss = hist[hist["inside"] == 0]
fig = go.Figure()
fig.add_trace(go.Scatter(x=x, y=hist["range_hi"] * k, mode="lines", line=dict(width=0), hoverinfo="skip",
                         showlegend=False))
fig.add_trace(go.Scatter(x=x, y=hist["range_lo"] * k, mode="lines", line=dict(width=0), fill="tonexty",
                         fillcolor=BLUE_WASH, name="Range given beforehand", hoverinfo="skip"))
fig.add_trace(go.Scatter(x=x, y=hist["realised_move"] * k, mode="lines", line=dict(width=2, color=BLUE),
                         name="What happened",
                         customdata=np.column_stack([hist["range_lo"] * k, hist["range_hi"] * k]),
                         hovertemplate="%{x|%d %b %Y}<br>Moved %{y:+.1f}" + unit +
                                       "<br>Range was %{customdata[0]:+.1f} to %{customdata[1]:+.1f}" + unit +
                                       "<extra></extra>"))
fig.add_trace(go.Scatter(x=pd.to_datetime(miss["asof_date"]), y=miss["realised_move"] * k, mode="markers",
                         marker=dict(size=8, color=ORANGE, line=dict(width=2, color="white")),
                         name="Outside the range", hoverinfo="skip"))
share = hist["inside"].mean() * 100
fig.update_layout(
    title=dict(text=f"{C.ASSETS[which]['name']}: the range held {share:.0f}% of the time "
                    f"({len(hist):,} days, target 80%)", font=dict(size=14, color=INK)),
    height=380, margin=dict(l=10, r=10, t=48, b=30), plot_bgcolor="white", paper_bgcolor="white",
    xaxis=dict(gridcolor=GRID, tickfont=dict(color=INK_SOFT),
               title=dict(text="Day the range was given. The line is the move over the 10 trading days after it.",
                          font=dict(size=12, color=INK_SOFT))),
    yaxis=dict(gridcolor=GRID, ticksuffix=unit, zeroline=True, zerolinecolor="#9c9c9c", zerolinewidth=1,
               tickfont=dict(color=INK_SOFT)),
    legend=dict(orientation="h", y=-0.22, x=0, font=dict(color=INK), traceorder="normal"),
    hovermode="closest")
st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
note = ("These days come from the live record and from a test on past data."
        if len(live_pub) else "These days come from a test on past data, worked out after the fact.")
st.markdown(f'<p class="note">{note} Ranges saved live, before the outcome was known, started on '
            f'{state["started"]}; {live_pub["asof_date"].nunique() if len(live_pub) else 0} of those days '
            'have been checked so far. A range can only be checked once its 10 trading days are over.</p>',
            unsafe_allow_html=True)
with st.expander("Show these days as a table"):
    show = hist[["asof_date", "range_lo", "range_hi", "realised_move", "inside"]].copy()
    show[["range_lo", "range_hi", "realised_move"]] = (show[["range_lo", "range_hi", "realised_move"]] * k).round(2)
    show["inside"] = show["inside"].map({1.0: "Yes", 0.0: "No"})
    show.columns = ["Day", f"Range low ({unit.strip()})", f"Range high ({unit.strip()})",
                    f"What happened ({unit.strip()})", "Inside the range"]
    st.dataframe(show.iloc[::-1], hide_index=True, use_container_width=True)

# ----------------------------------------------------------------------------
# How the methods compare
# ----------------------------------------------------------------------------
st.markdown("## How it is kept honest")
st.markdown('<p class="lede">Seven methods make the same forecast every day and are scored against each other. '
            f'The one with the best record supplies the figures above: <b>{METHOD[pub].lower()}</b>, since '
            f'{state["published"]["since"]}. It is replaced only when another method has clearly beaten it on '
            'forecasts saved in advance.</p>', unsafe_allow_html=True)
table = scoring.summarise(live if use_live else data["backtest"])
rows = ""
for _, t in table.iterrows():
    mark = " (in use)" if t["entrant"] == pub else ""
    rows += (f"<tr><td>{METHOD[t['entrant']]}{mark}</td><td class='num'>{t['vs_naive']:.2f}</td>"
             f"<td class='num'>{t['inside_pct']:.0f}%</td><td class='num'>{int(t['days']):,}</td></tr>")
st.markdown("<table class='risk'><tr><th>Method</th><th>Error against the first baseline</th>"
            f"<th>Ranges that held</th><th>Days checked</th></tr>{rows}</table>", unsafe_allow_html=True)
st.markdown(f'<p class="note">From the {record_name}. Error below 1.00 means better than assuming the next 10 '
            'days will look like the last 10.</p>', unsafe_allow_html=True)

if data["designs"] is not None:
    st.markdown("### New versions under test")
    st.markdown('<p class="lede">Each week an AI model proposes a new version of the statistical model, chosen '
                'from a fixed list of settings. A proposal is first checked on past data, then tested beside the '
                'version in use. It takes over only if it is clearly more accurate on forecasts saved in '
                'advance. Most proposals are expected to be dropped.</p>', unsafe_allow_html=True)
    proposals = data["designs"].get("designs", [])
    if proposals:
        rows = ""
        for number, d in enumerate(proposals, start=1):
            days = data["design_days"].get(d["id"], 0)
            status = {"testing": f"In testing, {days} days so far",
                      "rejected": "Turned down: no better on past data",
                      "retired": "Dropped: no clear gain in testing",
                      "dropped": "Testing ended when another version was adopted",
                      "adopted": "Adopted"}.get(d["status"], d["status"])
            who = "AI model" if str(d.get("proposer", "")).startswith("AI model") else "Fixed list"
            rows = (f"<tr><td>Version {number}</td><td>{d['proposed']}</td><td>{who}</td>"
                    f"<td>{status}</td></tr>") + rows
        st.markdown("<table class='risk'><tr><th>Proposal</th><th>Proposed</th><th>Proposed by</th>"
                    f"<th>Status</th></tr>{rows}</table>", unsafe_allow_html=True)
        st.markdown('<p class="note">"Fixed list" means the AI model was not available or its answer could not '
                    'be used, so the next prepared proposal was taken.</p>', unsafe_allow_html=True)
    else:
        st.markdown('<p class="note">No proposal has been made yet.</p>', unsafe_allow_html=True)

st.markdown('<div class="small">This page is general information about how markets have behaved. It is not '
            'investment advice and does not take your circumstances into account. Ranges miss about 2 times '
            'in 10 by design. Prices are from Yahoo Finance; gold, silver, oil and copper are futures prices '
            'in US dollars.</div>', unsafe_allow_html=True)
