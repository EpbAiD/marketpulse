"""Checks on the scorecard's arithmetic. No network and no neural models needed."""
import numpy as np
import pandas as pd
import pytest

from scorecard import config as C
from scorecard import data, entrants, scoring

H = C.HORIZON


def market(n=900, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-01", periods=n)
    prices = {}
    for i, (asset, meta) in enumerate(C.ASSETS.items()):
        vol = 0.01 * np.exp(0.5 * np.sin(np.arange(n) / 40 + i))
        if meta["kind"] == "return":
            prices[asset] = 100 * np.exp(np.cumsum(rng.normal(0, vol)))
        else:
            prices[asset] = 4 + np.cumsum(rng.normal(0, vol * 5))
    vix = pd.Series(15 + 5 * np.sin(np.arange(n) / 40), index=idx)
    return pd.DataFrame(prices, index=idx), vix


def test_rms_is_not_fooled_by_a_steady_fall():
    steady = pd.Series([-0.01] * 10)
    assert data.rms(steady, 10).iloc[-1] == pytest.approx(0.01)


def test_inputs_do_not_change_when_later_days_arrive():
    prices, vix = market()
    full = data.build_inputs(prices, vix)
    early = data.build_inputs(prices.iloc[:700], vix.iloc[:700])
    both = early.merge(full, on=["unique_id", "date"], suffixes=("_a", "_b"))
    assert len(both) == len(early)
    for col in data.FEATURES:
        assert np.allclose(both[f"{col}_a"], both[f"{col}_b"])


def test_outcome_covers_exactly_the_next_ten_days():
    prices, vix = market()
    inputs = data.build_inputs(prices, vix)
    out = data.outcomes(inputs)
    f = inputs[inputs["unique_id"] == "GSPC"].set_index("ds")
    ds = int(f.index[200])
    row = out[(out["asset"] == "GSPC") & (out["ds"] == ds)].iloc[0]
    p = prices["GSPC"]
    pos = p.index.get_loc(f.loc[ds, "date"])
    moves = p.pct_change().iloc[pos + 1: pos + 1 + H]
    assert row["realised_log_vol"] == pytest.approx(np.log(np.sqrt((moves ** 2).mean())))
    assert row["realised_move"] == pytest.approx(p.iloc[pos + H] / p.iloc[pos] - 1)
    assert pd.Timestamp(row["end_date"]) == p.index[pos + H]
    assert row["realised_low"] == pytest.approx(p.iloc[pos + 1: pos + 1 + H].min() / p.iloc[pos] - 1)
    # the last ten days have no outcome yet
    assert out["ds"].max() == inputs["ds"].max() - H


def test_simple_model_ignores_everything_after_the_forecast_day():
    prices, vix = market()
    inputs = data.build_inputs(prices, vix)
    f = inputs[inputs["unique_id"] == "GOLD"].sort_values("ds").reset_index(drop=True)
    t = int(f["ds"].iloc[700])
    before = entrants.simple(f, [t])[t]
    changed = f.copy()
    later = changed["ds"] > t
    changed.loc[later, entrants.SIMPLE_X] = changed.loc[later, entrants.SIMPLE_X] + 3.0
    assert entrants.simple(changed, [t])[t] == pytest.approx(before)
    # and it does use the most recent finished outcome
    changed = f.copy()
    changed.loc[changed["ds"] == t, "y"] += 3.0
    assert entrants.simple(changed, [t])[t] != pytest.approx(before)


def test_range_uses_only_finished_forecasts():
    n = 600
    hist = pd.DataFrame({"ds": np.arange(n), "log_vol": np.log(0.01),
                         "realised_move": np.random.default_rng(1).normal(0, 0.03, n)})
    base = scoring.range_factors(hist, [n - 1])
    changed = hist.copy()
    changed.loc[changed["ds"] > n - 1 - H, "realised_move"] = 5.0   # outcomes not finished by day n-1
    again = scoring.range_factors(changed, [n - 1])
    assert again["q_lo"].iloc[0] == pytest.approx(base["q_lo"].iloc[0])
    assert again["q_hi"].iloc[0] == pytest.approx(base["q_hi"].iloc[0])
    # too little history gives no range rather than a guess
    assert scoring.range_factors(hist.iloc[:100], [150])["q_lo"].isna().all()


def test_ranges_hold_about_eighty_percent_on_simulated_data():
    rng = np.random.default_rng(2)
    n = 4000
    vol = 0.01 * np.exp(rng.normal(0, 0.3, n))
    rows = pd.DataFrame({"ds": np.arange(n), "asset": "GSPC", "entrant": "naive", "log_vol": np.log(vol),
                         "realised_move": rng.normal(0, vol * np.sqrt(H))})
    r = scoring.add_ranges(rows, rows).dropna(subset=["range_lo"])
    inside = ((r["realised_move"] >= r["range_lo"]) & (r["realised_move"] <= r["range_hi"])).mean()
    assert 0.77 < inside < 0.83


def _scored(entrant, err, days=80, role="model", version=""):
    dates = pd.bdate_range("2026-01-01", periods=days).strftime("%Y-%m-%d")
    return pd.DataFrame({"asof_date": np.repeat(dates, 2), "asset": ["GSPC", "GOLD"] * days,
                         "entrant": entrant, "role": role, "version": version, "abs_log_err": err,
                         "inside": 1.0})


def test_block_test_finds_a_real_gain_and_ignores_noise():
    rng = np.random.default_rng(3)
    base = rng.uniform(0.2, 0.4, 160)
    better = scoring.block_test(_scored("a", base), _scored("b", base - 0.05 + rng.normal(0, 0.01, 160)))
    assert better["blocks"] == 8 and better["p"] < 0.01 and better["gain"] > 0
    same = scoring.block_test(_scored("a", base), _scored("b", base + rng.normal(0, 0.05, 160)))
    assert same["p"] > C.ALPHA
    worse = scoring.block_test(_scored("a", base), _scored("b", base + 0.05))
    assert worse["p"] > 0.5 and worse["gain"] < 0


def test_block_test_needs_shared_forecasts():
    a = _scored("a", 0.3, days=5)
    out = scoring.block_test(a, a.iloc[0:0])
    assert out["days"] == 0 and out["blocks"] == 0 and np.isnan(out["p"])


def test_summary_compares_on_shared_forecasts_and_skips_challengers():
    naive = _scored("naive", 0.4, role="baseline")
    simple = _scored("simple", 0.3)
    champ = _scored("nhits", 0.35, role="champion", version="2021-12-31")
    chall = _scored("nhits", 0.01, role="challenger", version="2026-12-10")
    t = scoring.summarise(pd.concat([naive, simple, champ, chall])).set_index("entrant")
    assert t.loc["simple", "vs_naive"] == pytest.approx(0.75)
    assert t.loc["nhits", "vs_naive"] == pytest.approx(0.875)
    assert t.loc["naive", "vs_naive"] == pytest.approx(1.0)


def test_a_forecast_saved_after_the_next_open_is_refused():
    from datetime import datetime, timezone

    from scorecard.run_daily import on_time

    utc = timezone.utc
    assert on_time("2026-12-10", datetime(2026, 12, 10, 22, 40, tzinfo=utc))       # Thursday evening
    assert on_time("2026-12-10", datetime(2026, 12, 11, 9, 0, tzinfo=utc))         # early Friday
    assert not on_time("2026-12-10", datetime(2026, 12, 11, 15, 0, tzinfo=utc))    # Friday session open
    assert on_time("2026-12-11", datetime(2026, 12, 13, 20, 0, tzinfo=utc))        # Friday close, Sunday
    assert not on_time("2026-12-11", datetime(2026, 12, 14, 14, 0, tzinfo=utc))    # Monday session open


def test_only_finished_sessions_are_used():
    from datetime import datetime, timezone

    utc = timezone.utc
    assert str(data.last_final_session(datetime(2026, 12, 10, 22, 40, tzinfo=utc))) == "2026-12-10"
    assert str(data.last_final_session(datetime(2026, 12, 10, 17, 0, tzinfo=utc))) == "2026-12-09"
    assert str(data.last_final_session(datetime(2026, 12, 11, 9, 0, tzinfo=utc))) == "2026-12-10"


def test_usual_move_size_uses_only_the_past():
    prices, vix = market(n=1400)
    full = data.build_inputs(prices, vix)
    early = data.build_inputs(prices.iloc[:1200], vix.iloc[:1200])
    both = early.merge(full, on=["unique_id", "date"], suffixes=("_a", "_b")).dropna(subset=["usual_vol_a"])
    assert len(both) > 0
    assert np.allclose(both["usual_vol_a"], both["usual_vol_b"])


def test_risk_levels():
    assert scoring.risk_level(0.5) == "Low"
    assert scoring.risk_level(1.0) == "Normal"
    assert scoring.risk_level(C.RISK_HIGH + 0.01) == "High"
    assert scoring.risk_level(float("nan")) == "n/a"


def test_level_evidence_reports_deeper_falls_after_high():
    rng = np.random.default_rng(4)
    n = 3000
    high = rng.random(n) < 0.3
    vol = np.where(high, 0.02, 0.006)      # 2.0x and 0.6x usual: well clear of the level boundaries
    move = rng.normal(0, vol * np.sqrt(H))
    hist = pd.DataFrame({"asset": "GSPC", "log_vol": np.log(vol), "usual_vol": 0.01,
                         "realised_move": move, "realised_low": np.minimum(move, 0) - 0.001})
    e = scoring.level_evidence(hist).set_index("level")
    assert set(e.index) == {"Low", "High"}
    assert e.loc["High", "deep"] < e.loc["Low", "deep"] < 0
    assert e["days"].sum() == n


def _plan_inputs(n=400, seed=5):
    from scorecard import planner

    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2020-01-01", periods=n)
    bad = pd.DataFrame({"GSPC": -rng.uniform(0.02, 0.08, n), "GOLD": -rng.uniform(0.02, 0.06, n)}, index=days)
    returns = pd.DataFrame({"GSPC": rng.normal(0.0004, 0.01, n), "GOLD": rng.normal(0.0002, 0.008, n)}, index=days)
    cash = pd.Series(0.0001, index=days)
    return planner, bad, returns, cash


def test_share_to_hold_stays_between_nothing_and_everything():
    from scorecard import planner

    assert planner.share_to_hold(0.03, {"GSPC": 1.0}, {"GSPC": -0.06}) == pytest.approx(0.5)
    assert planner.share_to_hold(0.05, {"GSPC": 1.0}, {"GSPC": -0.03}) == 1.0
    assert planner.share_to_hold(0.03, {"GSPC": 0.75, "GOLD": 0.25}, {"GSPC": -0.04, "GOLD": -0.08}) == pytest.approx(0.6)
    assert planner.share_to_hold(0.03, {"GSPC": 1.0}, {"GSPC": float("nan")}) == 0.0


def test_plan_never_uses_later_information():
    planner, bad, returns, cash = _plan_inputs()
    base, _ = planner.simulate(bad, returns, cash, {"GSPC": 1.0}, limit=0.03)
    changed = bad.copy()
    changed.iloc[200:] = -0.5                      # the outlook from day 200 on becomes far worse
    again, _ = planner.simulate(changed, returns, cash, {"GSPC": 1.0}, limit=0.03)
    assert np.allclose(base.iloc[:200], again.iloc[:200])
    assert not np.allclose(base.iloc[200:], again.iloc[200:])


def test_plan_in_cash_earns_cash_and_full_plan_earns_the_market():
    planner, bad, returns, cash = _plan_inputs()
    in_cash, held = planner.simulate(bad, returns, cash, {"GSPC": 1.0}, fixed=0.0)
    assert held == 0.0 and np.allclose(in_cash, cash.iloc[1:])
    full, held = planner.simulate(bad, returns, cash, {"GSPC": 1.0})
    assert held == pytest.approx(1.0)
    assert np.allclose(full.iloc[1:], returns["GSPC"].iloc[2:])     # after the one-off cost of buying in
    limited, held = planner.simulate(bad, returns, cash, {"GSPC": 1.0}, limit=0.03)
    assert 0 < held < 1



def test_job_runs_only_when_a_session_has_closed_since_the_report():
    from scorecard import due, report

    assert report.covered_through(f"# Market risk report\n\n{report.UPDATED}2026-12-10. Rules") == "2026-12-10"
    assert report.covered_through("no date here") is None
    assert not due.is_due("2026-12-10", "2026-12-10")       # already reported
    assert due.is_due("2026-12-11", "2026-12-10")           # a session has closed since
    assert due.is_due(None, "2026-12-10")                   # prices unavailable: run, never skip
    assert due.is_due("2026-12-11", None)                   # no report yet
