"""Checks for the gold weekly-close forecast. No network, no fitted models.

Run with pytest, or directly:  python tests/test_goldweek.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from goldweek import backtest, events, forecast, market, models, weeks  # noqa: E402


def _hourly(n_weeks=330, seed=0):
    """A random-walk price on the real quoting hours, with volatility that drifts."""
    idx = pd.date_range("2015-01-04", periods=n_weeks * 7 * 24, freq="h", tz="UTC")
    local = idx.tz_convert(weeks.NY)
    sess = local.tz_localize(None) + pd.Timedelta(hours=7)
    open_hours = (sess.weekday <= 4) & (local.hour != 17)
    idx = idx[open_hours]
    rng = np.random.default_rng(seed)
    vol = 0.002 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))) * 0.3)
    close = 1500 * np.exp(np.cumsum(rng.normal(0, 1, len(idx)) * np.clip(vol, 0.0005, 0.01)))
    open_ = np.append(close[0], close[:-1])
    wiggle = np.abs(rng.normal(0, 0.0005, len(idx)))
    return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) * (1 + wiggle),
                         "low": np.minimum(open_, close) * (1 - wiggle), "close": close,
                         "spread_close": 0.4, "complete": True}, index=idx)


HOURLY = _hourly()
BARS = weeks.Bars(HOURLY)


def test_week_and_slot_follow_new_york_time_in_winter_and_summer():
    idx = pd.DatetimeIndex(["2026-01-11 23:00", "2026-01-16 21:00", "2026-01-17 03:00",
                            "2026-07-05 22:00", "2026-07-10 20:00"], tz="UTC")
    h = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "spread_close": 0.0}, index=idx)
    b = weeks.Bars(h)
    assert b.dropped == 1                                   # the Saturday quote
    assert list(b.slot) == [0, 118, 0, 118]
    assert [str(w) for w in b.weeks] == ["2026-01-16", "2026-07-10"]


def test_checkpoint_inputs_do_not_change_when_later_prices_change():
    H = 48
    t, paths = weeks.checkpoint_table(BARS, H)
    row = t.index[-20]
    cut = t.loc[row, "cut_utc"]
    changed = HOURLY.copy()
    after = changed.index >= cut
    changed.loc[after, ["open", "high", "low", "close"]] *= 1.37
    t2, paths2 = weeks.checkpoint_table(weeks.Bars(changed), H)
    inputs = [c for c in t.columns if c not in weeks.OUTCOME + ["full_week"]]
    a, b = t.loc[:row, inputs], t2.loc[:row, inputs]
    pd.testing.assert_frame_equal(a, b)
    k = t.index.get_loc(row)
    assert np.allclose(paths[: k + 1], paths2[: k + 1], equal_nan=True)
    assert not np.isclose(t.loc[row, "y"], t2.loc[row, "y"])   # the outcome did change


def test_a_forecast_is_the_same_whether_or_not_later_weeks_exist():
    H = 72
    t, paths = backtest.prepare(BARS, H)
    names = ["last_price", "hist_median", "momentum", "vol_20d", "atr_14d", "har", "har_regime", "path_match"]
    full = models.run(t, paths, H, names)
    k = len(t) - 15
    cut_t = t.iloc[: k + 1].copy()
    cut_t.loc[cut_t.index[-1], ["y", "rv_rem", "close", "week_ret"]] = np.nan   # week k not finished yet
    part = models.run(cut_t, paths[: k + 1], H, names)
    for name in names:
        assert np.allclose(full[name][1][k], part[name][1][-1]), name
        assert np.isclose(full[name][0][k], part[name][0][-1]), name


def test_ranges_are_nested_and_ordered():
    t, paths = backtest.prepare(BARS, 24)
    med, rng = models.run(t, paths, 24, ["atr_14d"])["atr_14d"]
    ok = np.isfinite(med)
    assert ok.sum() > 30
    lo, hi = rng[ok, :, 0], rng[ok, :, 1]
    assert (np.diff(lo, axis=1) <= 1e-12).all() and (np.diff(hi, axis=1) >= -1e-12).all()
    assert (lo[:, 0] <= med[ok]).all() and (med[ok] <= hi[:, 0]).all()


def test_conformal_order_statistics():
    lo, hi = models._bounds(np.arange(1.0, 100.0), 0.10)     # 99 past values
    assert (lo, hi) == (5.0, 95.0)
    lo, hi = models._bounds(np.arange(1.0, 11.0), 0.10)      # too few values for a 90% range
    assert lo == -np.inf and hi == np.inf


def test_scaled_ranges_reach_their_stated_coverage():
    rng = np.random.default_rng(1)
    n = 3000
    scale = 0.01 * np.exp(np.sin(np.arange(n) / 40))          # volatility that comes and goes
    y = scale * rng.standard_t(4, n)
    med, r = models.residual_ranges(y, np.zeros(n), scale)
    ok = np.isfinite(med)
    for j, L in enumerate(models.LEVELS):
        cover = np.mean((y[ok] >= r[ok, j, 0]) & (y[ok] <= r[ok, j, 1]))
        assert abs(cover - L) < 0.03, (L, cover)
    # the same data with no scaling still covers on average, but not in the wild stretches
    med, r0 = models.residual_ranges(y, np.zeros(n), np.ones(n))
    wild = ok & (scale > np.quantile(scale, 0.8))
    assert np.mean((y[wild] >= r0[wild, 1, 0]) & (y[wild] <= r0[wild, 1, 1])) < 0.6


def test_interval_score_charges_width_and_misses():
    f = pd.DataFrame({"week": pd.to_datetime(["2020-01-03", "2020-01-10"]), "H": 24, "method": "m",
                      "y": [0.00, 0.05], "med": [0.0, 0.0], "price": 100.0, "close": 100.0})
    for k in (50, 70, 80, 90):
        f[f"lo{k}"], f[f"hi{k}"] = -0.01, 0.01
    s = backtest.score(f)
    assert list(s["hit70"]) == [True, False]
    assert np.isclose(s["is70"].iloc[0], 2.0)                                # width only, in percent
    assert np.isclose(s["is70"].iloc[1], 2.0 + (2 / 0.3) * 4.0)              # plus the 4-point miss


def test_record_is_append_only():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "ledger.csv"
        row = {"week": "2026-12-18", "data_cutoff_utc": "2026-12-17T22:00Z", "low70": 3600.0, "high70": 3750.0}
        assert forecast.append(path, [row]) == 1
        first = path.read_text()
        edited = dict(row, low70=1.0)                        # same key, different numbers
        other = dict(row, data_cutoff_utc="2026-12-18T10:00Z")
        assert forecast.append(path, [edited, other]) == 1
        after = path.read_text()
        assert after.startswith(first)
        assert len(after.splitlines()) == len(first.splitlines()) + 1
        assert "1.0" not in after.splitlines()[1]


def test_fridays_with_no_session():
    import datetime as dt
    assert forecast.friday_shut(dt.date(2026, 4, 3))         # Good Friday
    assert forecast.friday_shut(dt.date(2026, 12, 25))
    assert forecast.friday_shut(dt.date(2027, 1, 1))
    assert forecast.friday_shut(dt.date(2027, 12, 24))       # Christmas Day on a Saturday
    assert not forecast.friday_shut(dt.date(2026, 12, 18))
    # the scheduled close moves to Thursday 17:00 New York when Friday is shut
    assert weeks.week_close_utc("2026-12-25") == pd.Timestamp("2026-12-24 22:00", tz="UTC")
    assert weeks.week_close_utc("2026-12-18") == pd.Timestamp("2026-12-18 22:00", tz="UTC")


def _without_friday(hourly, friday):
    """The same prices with one week's Friday session removed, as the feed shows a holiday."""
    sess = hourly.index.tz_convert(weeks.NY).tz_localize(None) + pd.Timedelta(hours=7)
    return hourly[sess.normalize() != pd.Timestamp(friday)]


def test_week_before_a_holiday_friday_targets_the_thursday_close():
    h = _without_friday(HOURLY, "2018-03-30")                # Good Friday 2018
    t, _ = weeks.checkpoint_table(weeks.Bars(h), 24)
    before, holiday = pd.Timestamp("2018-03-23"), pd.Timestamp("2018-03-30")
    thursday_end = pd.Timestamp("2018-03-29 21:00", tz="UTC")   # Thursday 17:00 New York
    last_quote = h.loc[h.index < thursday_end, "close"].iloc[-1]
    assert t.loc[holiday, "shut"] and not t.loc[holiday, "full_week"]
    assert t.loc[before, "sess2"] == 4 and t.loc[before, "ok2"]
    assert np.isclose(t.loc[before, "close2"], last_quote)
    assert t.loc[before, "close2_utc"] == thursday_end
    assert np.isclose(t.loc[before, "y2"], np.log(last_quote / t.loc[before, "price"]))
    assert t.loc[pd.Timestamp("2018-03-16"), "sess2"] == 5


def test_next_week_forecast_uses_only_closes_already_known():
    H = 48
    t = backtest.prepare_next(BARS, H)
    f = backtest.next_frame(t, H, ["atr_14d"])
    k = len(t) - 20
    cut = t["cut_utc"].iloc[k]
    changed = HOURLY.copy()
    changed.loc[changed.index >= cut, ["open", "high", "low", "close"]] *= 1.37
    t2 = backtest.prepare_next(weeks.Bars(changed), H)
    f2 = backtest.next_frame(t2, H, ["atr_14d"])
    cols = ["med"] + [f"{side}{int(L * 100)}" for L in models.LEVELS for side in ("lo", "hi")]
    assert np.isfinite(f.loc[k, "med"])
    assert np.allclose(f.loc[k, cols].astype(float), f2.loc[k, cols].astype(float))
    # the forecast made one week earlier is still open at this cutoff: its outcome moved, the range did not
    assert not np.isclose(t["y2"].iloc[k - 1], t2["y2"].iloc[k - 1])
    # made at the Friday close, last week's target is the price just seen, so it may be used
    t0 = backtest.prepare_next(BARS, 0)
    assert pd.DatetimeIndex(t0["close2_utc"])[k - 1] == pd.DatetimeIndex(t0["cut_utc"])[k]


def test_week_ending_thursday_gets_the_normal_range_for_the_same_hours_left():
    wednesday_close = pd.Timestamp("2021-03-31 21:00", tz="UTC")     # Good Friday week of 2021
    bars = weeks.Bars(HOURLY[HOURLY.index < wednesday_close])
    res = forecast.one(bars, 24, "atr_14d", wednesday_close, shut=True)
    assert res["live"]["cut_utc"] == wednesday_close and res["live"]["week"] == pd.Timestamp("2021-04-02")
    pool, _ = backtest.prepare(bars, 24, wednesday_close)
    lo, hi = models._bounds((pool["y"] / pool["atr14"]).to_numpy(), 0.30)
    atr = res["feat"]["atr14"]
    assert np.isclose(res["live"]["lo70"], atr * lo) and np.isclose(res["live"]["hi70"], atr * hi)
    nx = forecast.one_next(bars, 24, "atr_14d", wednesday_close, shut=True)
    assert nx["live"]["target"] == pd.Timestamp("2021-04-09") and nx["live"]["hi70"] > res["live"]["hi70"]


def test_band_probability_is_the_share_of_past_moves_inside_the_band():
    n = 260
    y = np.where(np.arange(n) % 4 == 0, 0.02, 0.004)         # one move in four is large
    p = models.band_probability(y, np.ones(n), np.arange(n), bands=(0.005, 0.03))
    assert np.isnan(p[: models.T0 + models.BURN]).all()      # not enough history yet
    past = y[: n - 1]
    assert np.isclose(p[-1, 0], np.mean(np.abs(past) <= 0.004 + 1e-9)) and np.isclose(p[-1, 1], 1.0)
    # the same past moves in a week twice as volatile: fewer stay inside the narrow band
    scale = np.ones(n)
    scale[-1] = 2.0
    assert models.band_probability(y, scale, np.arange(n), bands=(0.005,))[-1, 0] == 0.0
    # with the outcome arriving late, the newest row is not used
    lagged = models.band_probability(y, np.ones(n), np.maximum(np.arange(n) - 1, 0), bands=(0.005,))
    assert np.isclose(lagged[-1, 0], np.mean(np.abs(y[: n - 2]) <= 0.004 + 1e-9))


def test_implied_volatility_value_is_dated_before_the_cutoff_day():
    from goldweek import implied
    gvz = pd.Series([20.0, 21.0, 22.0], index=pd.to_datetime(["2026-12-11", "2026-12-14", "2026-12-15"]))
    cuts = pd.DatetimeIndex(["2026-12-14 22:00", "2026-12-15 15:00", "2026-12-30 22:00"], tz="UTC")
    assert list(implied.at(cuts, gvz)[:2]) == [20.0, 21.0]             # Monday close uses Friday; Tuesday uses Monday
    assert list(implied.at(cuts, gvz, same_day=True)[:2]) == [21.0, 21.0]
    assert np.isnan(implied.at(cuts, gvz)[2])                         # a value two weeks old counts as missing


def test_market_ranges_are_read_from_the_ladder_of_prices():
    K = np.array([100.0, 120.0, 140.0, 160.0, 180.0])
    above = np.array([0.95, 0.80, 0.50, 0.20, 0.05])
    assert market.quantile(K, above, 0.5) == 140.0
    assert abs(market.quantile(K, above, 0.15) - (100 + (0.15 - 0.05) / (0.20 - 0.05) * 20)) < 1e-9
    assert np.isnan(market.quantile(K, above, 0.01)) and np.isnan(market.quantile(K, above, 0.99))

    fixed = market._falling(np.array([0.9, 0.6, 0.7, 0.2]))
    assert np.all(np.diff(fixed) <= 1e-12)
    assert abs(fixed[1] - 0.65) < 1e-9 and abs(fixed[2] - 0.65) < 1e-9

    t = 100 * 3600
    q = pd.DataFrame({
        "strike": [100.0, 120.0, 140.0, 160.0, 180.0, 200.0],
        "ts": [t, t - 3600, t, t, t - 5 * 3600, t],
        "bid": [0.90, 0.70, 0.20, 0.28, 0.05, 0.02],
        "ask": [0.94, 0.74, 0.80, 0.32, 0.07, 0.04],
    })
    K2, above2 = market.ladder(q, t)
    assert list(K2) == [100.0, 120.0, 160.0, 200.0]      # wide quote and five-hour-old quote left out
    assert np.allclose(above2, [0.92, 0.72, 0.30, 0.03])
    K3, _ = market.ladder(q[q["ts"] <= t - 3600], t - 3600)
    assert 100.0 not in K3                                 # a later quote is never used


def test_scheduled_events_are_counted_only_between_cutoff_and_close():
    ev = pd.DataFrame({"when": pd.to_datetime(["2020-01-08 13:30", "2020-01-10 13:30", "2020-01-10 13:30",
                                               "2020-01-15 19:00"], utc=True),
                       "kind": ["cpi", "jobs", "cpi", "fed"]})
    start = pd.to_datetime(["2020-01-06 22:00", "2020-01-08 13:30", "2020-01-10 13:30"], utc=True)
    end = pd.to_datetime(["2020-01-10 22:00"] * 3, utc=True)
    c = events.counts(start, end, ev)
    assert c.tolist() == [[1.0, 2.0, 0.0], [1.0, 1.0, 0.0], [0.0, 0.0, 0.0]]   # jobs, cpi, fed; an event at the cutoff is past
    cal = events.read()
    assert cal is not None and set(cal["kind"]) == set(events.KINDS)
    per_year = cal.assign(year=cal["when"].dt.year).groupby(["kind", "year"]).size()
    assert per_year["fed"].loc[2004:2019].between(7, 8).all()
    assert per_year["jobs"].loc[2004:2024].eq(12).all() and per_year["cpi"].loc[2004:2024].eq(12).all()


def test_final_day_forecast_is_calibrated_on_recent_weeks():
    assert forecast.method_for("atr_14d", 3) == "atr_recent2y"
    assert forecast.method_for("atr_14d", 24) == "atr_14d" and forecast.method_for("har", 3) == "har"
    rng = np.random.default_rng(3)
    n = 400
    y = rng.normal(0, 0.01, n) * np.where(np.arange(n) < 250, 0.3, 1.0)      # early moves are much smaller
    zero, one = np.zeros(n), np.ones(n)
    _, wide = models.residual_ranges(y, zero, one, window=models.NEAR_WINDOW)
    _, narrow = models.residual_ranges(y, zero, one)
    lo, hi = models._bounds(y[n - 1 - models.NEAR_WINDOW:n - 1], 0.3)
    assert wide[-1, 1, 0] == lo and wide[-1, 1, 1] == hi
    assert (wide[-1, 1, 1] - wide[-1, 1, 0]) > (narrow[-1, 1, 1] - narrow[-1, 1, 0])
    known = np.arange(n)
    p_all = models.band_probability(y, one, known, bands=(0.005,))[-1, 0]
    p_recent = models.band_probability(y, one, known, bands=(0.005,), window=models.NEAR_WINDOW)[-1, 0]
    assert p_recent < p_all


def test_signature_keeps_the_order_of_moves():
    from goldweek import pooled
    v = np.array([1.0, 2.0])
    line = np.linspace(0, 1, 5)[1:, None] * v[None, :]                       # straight line from 0 to v in four steps
    s = pooled.signature3(line[None, :, :])[0]
    assert np.allclose(s[:2], v)
    assert np.allclose(s[2:6], np.outer(v, v).ravel() / 2)
    assert np.allclose(s[6:], np.einsum("i,j,k->ijk", v, v, v).ravel() / 6)
    first_then_second = np.array([[[1.0, 0.0], [1.0, 1.0]]])                 # channel 0 moves, then channel 1
    second_then_first = np.array([[[0.0, 1.0], [1.0, 1.0]]])
    a, b = pooled.signature3(first_then_second)[0], pooled.signature3(second_then_first)[0]
    assert np.allclose(a[:2], b[:2])                                         # same total move
    assert np.isclose(a[2 + 1], 1.0) and np.isclose(b[2 + 1], 0.0)           # the (0, 1) term tells the order


def test_ladder_of_yes_no_answers_gives_quantiles():
    from scipy.stats import norm
    from goldweek import pooled
    above = norm.sf(pooled.GRID)[None, :]                                    # a standard bell curve, asked step by step
    q = pooled.ladder_quantiles(above)[0]
    assert np.allclose(q, norm.ppf(models.QS), atol=0.06)
    bumpy = above.copy()
    bumpy[0, 5] = bumpy[0, 4] + 0.05                                         # an answer that contradicts the step below it
    q2 = pooled.ladder_quantiles(bumpy)[0]
    assert np.all(np.diff(q2) >= 0)


def test_other_markets_average_leaves_out_gold_and_the_row_itself():
    from goldweek import pooled
    n = pooled.WORLD_MIN + 1
    rows = pd.DataFrame({"sym": ["XAUUSD"] + [f"M{i}" for i in range(n)], "week": pd.Timestamp("2020-01-03"), "H": 48})
    for col in pooled.WORLD.values():
        rows[col] = np.arange(len(rows), dtype=float) * 10.0                 # gold 0, then 10, 20, ...
    out = pooled.add_world(rows)
    others = np.arange(1, n + 1) * 10.0
    assert np.isclose(out.loc[0, "world_rv_5d"], others.mean())              # gold sees every other market
    assert np.isclose(out.loc[1, "world_rv_5d"], others[1:].mean())          # a market does not see itself
    few = pooled.add_world(rows.iloc[:5].copy())
    assert few["world_rv_5d"].isna().all()                                   # too few markets: left empty


def test_expected_shocks_rise_after_a_shock_and_fade_slowly():
    from goldweek import outside
    quiet = np.zeros((1, len(outside.FADES)))
    just_hit = np.ones((1, len(outside.FADES)))                              # one shock in the latest hour
    args = (0.01, 0.5, 0.5)
    calm = outside.expected_shocks(quiet, 24, *args)[0]
    hot = outside.expected_shocks(just_hit, 24, *args)[0]
    assert hot > calm > 0
    week_later = np.array([outside.excitation(np.r_[1.0, np.zeros(115)], h)[-1] for h in outside.FADES])[None, :]
    assert calm < outside.expected_shocks(week_later, 24, *args)[0] < hot    # still raised a week on, but less
    no_link = outside.expected_shocks(just_hit, 24, 0.01, 0.0, 0.5)[0]
    assert np.isclose(no_link, 0.24)                                         # with no aftershocks only the background rate is left


def test_shock_measures_at_a_checkpoint_ignore_later_hours():
    from goldweek import outside
    H = 48
    t, _ = backtest.prepare(BARS, H)
    week = t.index[200]
    cut = pd.Timestamp(t.loc[week, "cut_utc"])
    cut = cut.tz_localize("UTC") if cut.tzinfo is None else cut
    changed = HOURLY.copy()
    later = changed.index >= cut
    changed.loc[later, ["open", "high", "low", "close"]] *= np.exp(np.linspace(0, 0.2, later.sum()))[:, None]
    bars2 = weeks.Bars(changed)
    a, b = outside.hourly_state(BARS), outside.hourly_state(bars2)
    i = outside.cut_index(BARS, t.loc[[week]])[0]
    assert BARS.time[i] < cut <= BARS.time[i + 1]
    for k in a:
        assert np.allclose(a[k][: i + 1], b[k][: i + 1], equal_nan=True)
    x1, x2 = outside.contexts(BARS, t.loc[[week]], H), outside.contexts(bars2, t.loc[[week]], H)
    assert np.allclose(x1, x2, equal_nan=True) and x1[0, -1] == 0.0


def test_pretrained_quantiles_are_spread_onto_our_levels_in_order():
    from scipy.stats import norm
    from goldweek import outside
    R = norm.ppf(outside.MODEL_LEVELS)[None, :] * 0.02                       # a bell curve two percent wide
    q = outside.to_quantiles(R)[0]
    assert np.all(np.diff(q) > 0)
    assert np.allclose(q[[1, 4, 7]], norm.ppf([0.10, 0.50, 0.90]) * 0.02)
    assert np.allclose(q[[0, 8]], norm.ppf([0.05, 0.95]) * 0.02, atol=1e-9)  # the ends are extended along the same curve


def test_released_events_are_counted_only_between_the_week_opening_and_the_cutoff():
    t, _ = weeks.checkpoint_table(BARS, 48)
    t = t.iloc[-3:]
    fri = t.index[1]
    cut = pd.Timestamp(t["cut_utc"].iloc[1])
    cut = cut.tz_localize("UTC") if cut.tzinfo is None else cut
    ev = pd.DataFrame({"when": [cut - pd.Timedelta(days=8), cut - pd.Timedelta(hours=30), cut - pd.Timedelta(hours=3),
                                cut + pd.Timedelta(hours=1)],
                       "kind": ["fed", "cpi", "fed", "jobs"]})
    got = events.attach_past(t, ev).loc[fri, events.PAST]
    assert list(got) == [0, 1, 1]                           # last week's Fed and the later jobs report are left out


def test_a_rarely_seen_input_is_left_out_of_the_fit():
    t, _ = weeks.checkpoint_table(BARS, 48)
    t = t[t["eligible"]]
    rare = np.zeros(len(t))
    rare[[70, 90, len(t) - 1]] = 1.0                        # seen twice before the last row: fewer than MIN_SEEN
    plain = models.har_scale(t, 48)
    guarded = models.har_scale(t, 48, extra=rare, min_seen=models.MIN_SEEN)
    assert np.allclose(plain, guarded)
    assert not np.allclose(plain, models.har_scale(t, 48, extra=rare))


def test_incident_measures_use_only_hours_before_the_incident():
    from goldweek import after
    ev = pd.DataFrame({"when": pd.DatetimeIndex([HOURLY.index[9000]]), "kind": ["fed"]})
    a = after.incident_hours(HOURLY, ev)
    changed = HOURLY.copy()
    later = changed.index > HOURLY.index[9000]
    changed.loc[later, ["open", "high", "low", "close"]] *= 1.2
    b = after.incident_hours(changed, ev)
    upto = a.index <= HOURLY.index[9000]
    assert (a.loc[upto, "kind"] == "fed").sum() == 1
    for col in ("r", "usual", "shock", "kind"):
        assert a.loc[upto, col].equals(b.loc[b.index <= HOURLY.index[9000], col])
    last = a.groupby("wk").tail(1)
    assert (last["left"] == 0).all() and np.allclose(last["gap"], 0.0)


def test_a_refusing_price_feed_is_not_asked_again():
    import types
    from goldweek import data

    class Refusal:
        status_code = 429
        content = b""

    class Feed:
        calls = 0

        def get(self, url, timeout=None):
            Feed.calls += 1
            return Refusal()

    feed = Feed()
    kept = data._session, data.time
    data._session = lambda: feed
    data.time = types.SimpleNamespace(sleep=lambda seconds: None)
    data._refused.clear()
    try:
        for rel in ("2026/00/05/00h_ticks.bi5", "2026/00/05/01h_ticks.bi5"):
            try:
                data._fetch(rel, final=False, keep=False)
            except RuntimeError as e:
                assert "refusing" in str(e)
            else:
                raise AssertionError("a refused download must not pass as data")
        # The first file used up the patience; the second was not requested at all.
        assert Feed.calls == data.REFUSAL_TRIES
    finally:
        data._session, data.time = kept
        data._refused.clear()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("passed", name)
