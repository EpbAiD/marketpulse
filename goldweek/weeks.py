"""Trading weeks, forecast checkpoints and trajectory features.

Week: opens Sunday 18:00 New York time, closes Friday 17:00 New York time
(119 clock hours, with a one-hour break at 17:00 each day). The weekly close
is the mid price of the last quote before the weekly shutdown, taken as the
close of the last hourly bar of the week. When Friday is a market holiday
(see friday_shut) the week ends with Thursday's session, and that last quote
is the weekly close.

A checkpoint is named by H, the number of clock hours before the Friday
close. The four standard ones are the 17:00 New York closes of Monday (96),
Tuesday (72), Wednesday (48) and Thursday (24). Any whole H from 1 to 118
works the same way, which lets the live forecast use every completed hour.
H = 0 is the Friday close itself; it has no move left in its own week and is
used only as the starting point of a forecast for the following week.

Each row also carries a second target, the close of the following week
(columns y2, close2, close2_utc, ok2).

Everything in a checkpoint row is computed from bars that ended at or before
the checkpoint, except the columns named in OUTCOME, which are what is being
forecast.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

NY = "America/New_York"
SLOTS = 119
CHECKPOINTS = {"Mon": 96, "Tue": 72, "Wed": 48, "Thu": 24}
WEEK_HOURS = 115  # quoted hours in a full week (5 sessions of 23)

OUTCOME = ["y", "rv_rem", "rv5_rem", "n_rem", "close", "close_utc", "week_ret", "eligible",
           "y2", "close2", "close2_utc", "ok2"]
MOM = (1, 3, 6, 12, 24)


def _easter(year: int) -> dt.date:
    a, (b, c) = year % 19, divmod(year, 100)
    (d, e), f = divmod(b, 4), (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    return dt.date(year, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)


def friday_shut(friday) -> bool:
    """Fridays with no session, all known in advance from the calendar.

    Good Friday; 25 December or 1 January on a Friday; and 24 December on a
    Friday, when Christmas Day is a Saturday and the holiday is taken a day early.
    """
    d = dt.date(friday.year, friday.month, friday.day)
    return d == _easter(d.year) - dt.timedelta(days=2) or (d.month, d.day) in {(12, 24), (12, 25), (1, 1)}


def week_close_utc(friday) -> pd.Timestamp:
    """Scheduled end of the week's last session: Friday 17:00 New York, or Thursday 17:00 when Friday is shut."""
    f = pd.Timestamp(friday).normalize()
    last_day = f - pd.Timedelta(days=1 if friday_shut(f) else 0)
    return (last_day + pd.Timedelta(hours=17)).tz_localize(NY).tz_convert("UTC")


def last_slot_needed(shut: bool) -> int:
    """A week's last bar must start in the final four hours of its last session to count as its close."""
    return 90 if shut else 114


class Bars:
    """Hourly bars as plain arrays, each tagged with its week and hour slot."""

    def __init__(self, hourly: pd.DataFrame, rv5: pd.Series | None = None):
        h = hourly.sort_index()
        local = h.index.tz_convert(NY).tz_localize(None)
        sess = local + pd.Timedelta(hours=7)          # 17:00 becomes midnight
        wd = np.asarray(sess.weekday)
        friday = sess.normalize() + pd.to_timedelta(4 - wd, unit="D")
        open_local = friday - pd.Timedelta(days=5) + pd.Timedelta(hours=18)
        slot = np.asarray((local - open_local) / pd.Timedelta(hours=1)).round().astype(int)
        keep = (wd <= 4) & (slot >= 0) & (slot < SLOTS)
        self.dropped = int((~keep).sum())             # stray weekend quotes
        h, local, friday, slot, wd = h[keep], local[keep], friday[keep], slot[keep], wd[keep]

        self.time = h.index
        self.open = h["open"].to_numpy()
        self.high = h["high"].to_numpy()
        self.low = h["low"].to_numpy()
        self.close = h["close"].to_numpy()
        self.spread = h["spread_close"].to_numpy()
        # optional: sum of squared 5-minute returns inside each hour (see fine.py)
        self.rv5 = None if rv5 is None else rv5.reindex(h.index).to_numpy()
        self.slot = slot
        self.wd = wd
        hour = np.asarray(local.hour)
        # 0 Asia 18:00-02:59, 1 London 03:00-07:59, 2 New York 08:00-16:59
        self.sess = np.where((hour >= 18) | (hour < 3), 0, np.where(hour < 8, 1, 2))
        r = np.zeros(len(h))
        r[1:] = np.log(self.close[1:] / self.close[:-1])
        self.r = r

        fr = np.asarray(friday.values, dtype="datetime64[D]")
        self.weeks, self.start = np.unique(fr, return_index=True)
        self.end = np.append(self.start[1:], len(h))
        self.widx = np.repeat(np.arange(len(self.weeks)), self.end - self.start)
        self._days()

    def _days(self) -> None:
        """One row per session day: range and close, for ATR and day patterns."""
        key = self.widx * 5 + self.wd
        keys, first = np.unique(key, return_index=True)
        last = np.append(first[1:], len(key))
        self.day_key = keys
        self.day_high = np.array([self.high[a:b].max() for a, b in zip(first, last)])
        self.day_low = np.array([self.low[a:b].min() for a, b in zip(first, last)])
        self.day_close = self.close[last - 1]
        pc = np.append(self.day_close[0], self.day_close[:-1])
        tr = np.log(np.maximum(self.day_high, pc) / np.minimum(self.day_low, pc))
        self.atr14 = pd.Series(tr).rolling(14, min_periods=14).mean().to_numpy()


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x * x))) if len(x) else np.nan


def _episodes(flag: np.ndarray, gap: int = 3) -> int:
    """Count separate runs of True, merging runs less than `gap` bars apart."""
    idx = np.flatnonzero(flag)
    if len(idx) == 0:
        return 0
    return int(1 + np.sum(np.diff(idx) > gap))


def _theil_sen(y: np.ndarray) -> float:
    n = len(y)
    i, j = np.triu_indices(n, 1)
    return float(np.median((y[j] - y[i]) / (j - i)))


def checkpoint_table(bars: Bars, H: int, now: pd.Timestamp | None = None):
    """Features and outcomes for every week at the checkpoint H hours before the close.

    Returns (table, paths). `paths[i, s]` is ln(price at the end of slot s /
    previous Friday close) for row i, carried forward over hours without
    quotes, for slots before the checkpoint; later slots are NaN.

    `now` marks the present. A week whose Friday 17:00 has not passed yet has
    no outcome; it appears as a row only if its checkpoint has passed.
    """
    c = SLOTS - H                       # bars with slot < c are known
    days_done = (c + 1) // 24           # completed sessions this week
    now = now if now is not None else bars.time[-1] + pd.Timedelta(hours=1)
    B = bars
    wk_close = np.array([B.close[e - 1] for e in B.end])
    ln_wk = np.log(wk_close)
    fridays = pd.to_datetime(B.weeks)
    shut = np.array([friday_shut(d) for d in fridays])
    # the week's last bar is its close if it falls at the end of the last session
    good_close = B.slot[B.end - 1] >= np.where(shut, last_slot_needed(True), last_slot_needed(False))
    rows, paths = [], []

    for w in range(len(B.weeks)):
        i0, i_end = B.start[w], B.end[w]
        if i0 < 1500 or w < 60:         # need trailing history first
            continue
        friday = pd.Timestamp(B.weeks[w])
        close_local = friday + pd.Timedelta(hours=17)
        close_utc = close_local.tz_localize(NY).tz_convert("UTC")
        cut_utc = (close_local - pd.Timedelta(hours=H)).tz_localize(NY).tz_convert("UTC")
        if cut_utc > now:
            continue
        finished = close_utc <= now
        i1 = i0 + int(np.searchsorted(B.slot[i0:i_end], c))
        known = i1 - i0
        last = i1 - 1
        P = B.close[last]
        prev = B.close[i0 - 1]
        O = B.open[i0] if known else prev
        hi = B.high[i0:i1].max() if known else P
        lo = B.low[i0:i1].min() if known else P
        r_w = B.r[i0:i1]

        # volatility, per quoted hour, from bars ending at or before the checkpoint
        rv20 = _rms(B.r[last - 459:last + 1])
        wscale = rv20 * np.sqrt(WEEK_HOURS)
        f = {
            "week": friday, "H": H, "cut_utc": cut_utc, "price": P, "prev_close": prev,
            "known_bars": known, "last_slot_known": int(B.slot[last]) if known else -1,
            "rv_1d": _rms(B.r[last - 22:last + 1]), "rv_5d": _rms(B.r[last - 114:last + 1]),
            "rv_20d": rv20, "rv_60d": _rms(B.r[last - 1379:last + 1]),
            "rv_week": _rms(r_w) if known >= 6 else np.nan,
        }
        dpos = int(np.searchsorted(B.day_key, w * 5 + days_done - 1, side="right")) - 1
        f["atr14"] = B.atr14[dpos]
        if B.rv5 is not None:
            # the same windows measured from 5-minute moves; hourly figure where none exist
            for name, n in (("1d", 23), ("5d", 115), ("20d", 460), ("60d", 1380)):
                v = B.rv5[last - n + 1:last + 1]
                f[f"rv5_{name}"] = np.sqrt(np.nanmean(v)) if np.isfinite(v).sum() > n // 2 else f[f"rv_{name}"]
            v = B.rv5[i0:i1]
            f["rv5_week"] = np.sqrt(np.nanmean(v)) if np.isfinite(v).sum() >= 6 else f["rv5_5d"]

        # weekly movement
        f["ret_prev"] = np.log(P / prev)
        f["ret_open"] = np.log(P / O)
        f["gap"] = np.log(O / prev)
        f["range_w"] = np.log(hi / lo)
        f["pos_range"] = (P - lo) / (hi - lo) if hi > lo else 0.5
        f["from_low"] = np.log(P / lo)
        f["from_high"] = np.log(P / hi)
        f["absmove_w"] = float(np.sqrt(np.sum(r_w * r_w)))

        # momentum over the last k quoted hours
        for k in MOM:
            f[f"mom_{k}"] = np.log(P / B.close[last - k])
        f["dmom_6"] = f["mom_6"] - np.log(B.close[last - 6] / B.close[last - 12])
        f["dmom_12"] = f["mom_12"] - np.log(B.close[last - 12] / B.close[last - 24])
        r24 = B.r[last - 23:last + 1]
        f["eff_24"] = r24.sum() / max(np.abs(r24).sum(), 1e-12)
        f["eff_week"] = r_w.sum() / max(np.abs(r_w).sum(), 1e-12) if known else 0.0
        f["upfrac_24"] = float(np.mean(r24 > 0))

        # pressure
        tol = 0.5 * rv20 * P
        if known:
            hs, ls = B.high[i0:i1], B.low[i0:i1]
            k_hi, k_lo = int(np.argmax(hs)), int(np.argmin(ls))
            f["touch_high"] = _episodes(hs >= hi - tol)
            f["touch_low"] = _episodes(ls <= lo + tol)
            f["hrs_since_high"] = known - 1 - k_hi
            f["hrs_since_low"] = known - 1 - k_lo
            up, dn = r_w[r_w > 0], -r_w[r_w < 0]
            f["updown"] = np.log((up.mean() if len(up) else 1e-6) / (dn.mean() if len(dn) else 1e-6))
            f["max_up"] = r_w.max() / rv20
            f["max_down"] = r_w.min() / rv20
            f["decline_speed"] = -f["from_high"] / max(f["hrs_since_high"], 1) / rv20
            f["recover_speed"] = f["from_low"] / max(f["hrs_since_low"], 1) / rv20
            top_after = hs[k_lo:].max()
            bot_after = ls[k_hi:].min()
            f["rebound_kept"] = (P - lo) / (top_after - lo) if top_after > lo else 1.0
            f["drop_kept"] = (hi - P) / (hi - bot_after) if hi > bot_after else 1.0
        else:
            f.update(touch_high=0, touch_low=0, hrs_since_high=0, hrs_since_low=0, updown=0.0,
                     max_up=0.0, max_down=0.0, decline_speed=0.0, recover_speed=0.0,
                     rebound_kept=1.0, drop_kept=1.0)
        f["speed_diff"] = f["recover_speed"] - f["decline_speed"]

        # day-on-day highs and lows inside this week (completed sessions only)
        d_lo = int(np.searchsorted(B.day_key, w * 5))
        dh, dl = B.day_high[d_lo:dpos + 1], B.day_low[d_lo:dpos + 1]
        f["hh_net"] = float(np.sum(np.sign(np.diff(dh)))) if len(dh) > 1 else 0.0
        f["hl_net"] = float(np.sum(np.sign(np.diff(dl)))) if len(dl) > 1 else 0.0

        # sessions: latest 23 quoted hours, and the week so far
        s23, r23 = B.sess[last - 22:last + 1], B.r[last - 22:last + 1]
        day = [r23[s23 == k].sum() for k in range(3)]
        wk = [r_w[B.sess[i0:i1] == k].sum() for k in range(3)]
        f.update(asia_1d=day[0], london_1d=day[1], ny_1d=day[2],
                 asia_w=wk[0], london_w=wk[1], ny_w=wk[2])
        f["cont_asia_london"] = np.sign(day[0]) * day[1]
        f["cont_london_ny"] = np.sign(day[1]) * day[2]

        # history before this week, from weekly closes that were already final
        past = ln_wk[:w]
        for k in (1, 2, 4, 8):
            f[f"w{k}"] = past[-1] - past[-1 - k]
        wr = np.diff(past)
        f["wvol26"] = float(np.std(wr[-26:]))
        f["wvol52"] = float(np.std(wr[-52:]))
        f["dd13"] = np.log(P / max(np.exp(past[-13:]).max(), P))
        f["dd52"] = np.log(P / max(np.exp(past[-52:]).max(), P))
        f["up52"] = np.log(P / min(np.exp(past[-52:]).min(), P))

        # long-term trend, estimated only from earlier weekly closes
        y52 = past[-52:]
        x52 = np.arange(len(y52))
        b, a = np.polyfit(x52, y52, 1)
        frac_now = c / SLOTS
        fit_now = a + b * (len(y52) - 1 + frac_now)
        resid = y52 - (a + b * x52)
        f["slope52"] = b
        f["dev52"] = (np.log(P) - fit_now) / max(resid.std(), 1e-6)
        f["drift_exp"] = float(wr.mean())
        f["drift_ts104"] = _theil_sen(past[-104:])
        f["drift_med"] = float(np.median(wr))

        # calendar facts known in advance
        f["first_friday"] = float(friday.day <= 7)
        f["yearend"] = float((friday.month == 12 and friday.day >= 24) or (friday.month == 1 and friday.day <= 3))
        f["wscale"] = wscale
        fri2 = friday + pd.Timedelta(days=7)
        f["shut"] = bool(shut[w])                      # this week ends on Thursday
        f["sess2"] = 4 if friday_shut(fri2) else 5     # sessions in the following week

        # outcome
        n_rem = i_end - i1
        last_slot = int(B.slot[i_end - 1])
        f["n_rem"] = n_rem if finished else np.nan
        f["close"] = wk_close[w] if finished else np.nan
        f["close_utc"] = B.time[i_end - 1] + pd.Timedelta(hours=1) if finished else pd.NaT
        f["y"] = np.log(wk_close[w] / P) if finished else np.nan
        f["rv_rem"] = float(np.sum(B.r[i1:i_end] ** 2)) if finished else np.nan
        if B.rv5 is not None:
            v = B.rv5[i1:i_end]
            ok = finished and np.isfinite(v).sum() > len(v) // 2 and np.nansum(v) > 0
            f["rv5_rem"] = float(np.nansum(v)) if ok else f["rv_rem"]
        f["week_ret"] = np.log(wk_close[w] / prev) if finished else np.nan
        # the following week's close: the second target, known once that week has ended
        has2 = w + 1 < len(B.weeks) and pd.Timestamp(B.weeks[w + 1]) == fri2
        fin2 = bool(has2 and week_close_utc(fri2) <= now)
        f["y2"] = np.log(wk_close[w + 1] / P) if fin2 else np.nan
        f["close2"] = wk_close[w + 1] if fin2 else np.nan
        f["close2_utc"] = B.time[B.end[w + 1] - 1] + pd.Timedelta(hours=1) if fin2 else pd.NaT
        f["ok2"] = bool(fin2 and good_close[w + 1])
        # ran to a Friday close (slot 114 or later covers the early holiday closes)
        f["full_week"] = bool(finished and last_slot >= 114)
        expected_known = c - (c + 1) // 24
        f["known_share"] = known / max(expected_known, 1)
        f["finished"] = bool(finished)
        rows.append(f)

        # price path on the hour grid, carried forward where there was no quote
        p = np.full(SLOTS, np.nan)
        if known:
            p[B.slot[i0:i1]] = np.log(B.close[i0:i1] / prev)
        p[:c] = pd.Series(np.concatenate([[0.0], p[:c]])).ffill().to_numpy()[1:]
        p[c:] = np.nan
        paths.append(p)

    t = pd.DataFrame(rows).set_index("week")
    t["rv_week"] = t["rv_week"].fillna(t["rv_5d"])
    # A week is used for fitting and scoring when it ran to a normal Friday
    # close, traded after the checkpoint, and most hours before it were quoted.
    t["eligible"] = t["full_week"] & (t["n_rem"] > 0) & (t["known_share"] >= 0.8)
    return t, np.array(paths)


# Feature groups. RAW_RET are log returns; dividing them by `wscale`
# (trailing 20-session volatility scaled to one week) gives the
# volatility-normalised set.
RAW_RET = ["ret_prev", "ret_open", "gap", "range_w", "from_low", "from_high", "absmove_w",
           "mom_1", "mom_3", "mom_6", "mom_12", "mom_24", "dmom_6", "dmom_12",
           "asia_1d", "london_1d", "ny_1d", "asia_w", "london_w", "ny_w",
           "cont_asia_london", "cont_london_ny", "w1", "w2", "w4", "w8", "dd13", "dd52", "up52"]
SHAPE = ["pos_range", "eff_24", "eff_week", "upfrac_24", "touch_high", "touch_low",
         "hrs_since_high", "hrs_since_low", "updown", "max_up", "max_down", "decline_speed",
         "recover_speed", "speed_diff", "rebound_kept", "drop_kept", "hh_net", "hl_net",
         "first_friday", "yearend"]
VOL = ["rv_1d", "rv_5d", "rv_20d", "rv_60d", "rv_week", "atr14", "wvol26", "wvol52"]
TREND = ["slope52", "dev52", "drift_ts104"]


def design(t: pd.DataFrame, *, normalised: bool, trend: bool = True) -> pd.DataFrame:
    """Model inputs. `normalised` divides return features by the weekly volatility scale."""
    X = pd.DataFrame(index=t.index)
    for col in RAW_RET:
        X[col] = t[col] / t["wscale"] if normalised else t[col]
    for col in SHAPE:
        X[col] = t[col]
    for col in VOL:
        X["ln_" + col] = np.log(t[col].clip(lower=1e-7))
    X["vol_5_60"] = np.log(t["rv_5d"] / t["rv_60d"])
    X["vol_wk_20"] = np.log(t["rv_week"] / t["rv_20d"])
    if trend:
        X["slope52"] = t["slope52"] / t["wscale"] if normalised else t["slope52"]
        X["dev52"] = t["dev52"]
        X["drift_ts104"] = t["drift_ts104"] / t["wscale"] if normalised else t["drift_ts104"]
    return X
