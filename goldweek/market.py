"""A public prediction market on the same target, used for comparison only.

Run:  python -m goldweek.market            download, then compare
      python -m goldweek.market --no-download

Kalshi lists a weekly gold series (KXGOLDW). For each Friday there are about
40 yes/no contracts, "gold above K at 17:00 New York", with K in 20-dollar
steps. A contract's price is the market's probability of that outcome, so the
ladder of prices at one moment is the market's whole view of the close. Its
50 / 70 / 80 / 90% ranges are read from that ladder and scored like ours.

The price used is the middle of the best bid and best offer at the end of the
hour that ends at our data cutoff. Contracts quoted wider than MAX_SPREAD are
left out. The market settles on its own gold index; each side is scored
against its own closing value, and the gap between the two is reported.

Nothing in the forecast depends on this file.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

from . import data
from .models import LEVELS

API = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = "KXGOLDW"
DIR = data.RAW.parent / "market"
OUT = data.ROOT / "outputs" / "goldweek"
MAX_SPREAD = 0.20
HEAD = {"User-Agent": "research-client"}


def _get(path: str, **params) -> dict:
    for attempt in range(5):
        r = requests.get(API + path, params=params, headers=HEAD, timeout=60)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 + 2 * attempt)
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()
    return {}


def _quote(c: dict) -> list:
    def last(side):
        q = c.get(side) or {}
        return q.get("close_dollars", q.get("close"))
    return [c["end_period_ts"], last("yes_bid"), last("yes_ask")]


def _candles_live(names: list, t0: int, t1: int) -> dict:
    out = {}
    for i in range(0, len(names), 20):
        d = _get("/markets/candlesticks", market_tickers=",".join(names[i:i + 20]),
                 start_ts=t0, end_ts=t1, period_interval=60)
        for m in d.get("markets", []):
            out[m["market_ticker"]] = [_quote(c) for c in m.get("candlesticks", [])]
        time.sleep(0.15)
    return out


def _candles_archive(names: list, t0: int, t1: int) -> dict:
    def one(name):
        d = _get(f"/historical/markets/{name}/candlesticks", start_ts=t0, end_ts=t1, period_interval=60)
        return name, [_quote(c) for c in d.get("candlesticks", [])]
    with ThreadPoolExecutor(4) as pool:
        return dict(pool.map(one, names))


def download() -> None:
    """Live weeks come from the market endpoints, older ones from the archive."""
    DIR.mkdir(parents=True, exist_ok=True)
    events, cursor = [], None
    while True:
        d = _get("/events", series_ticker=SERIES, limit=200, **({"cursor": cursor} if cursor else {}))
        events += d.get("events", [])
        cursor = d.get("cursor")
        if not cursor:
            break
    (DIR / "events.json").write_text(json.dumps(events))
    for e in events:
        tk = e["event_ticker"]
        f = DIR / f"{tk}.json"
        if f.exists() and json.loads(f.read_text()).get("settled"):
            continue
        ms = _get("/markets", event_ticker=tk, limit=1000).get("markets", [])
        archive = not ms
        if archive:
            ms = _get("/historical/markets", event_ticker=tk, limit=1000).get("markets", [])
        if not ms:
            print(tk, "no contracts found", flush=True)
            continue
        t0 = int(pd.Timestamp(min(m["open_time"] for m in ms)).timestamp())
        t1 = int(pd.Timestamp(max(m["close_time"] for m in ms)).timestamp())
        names = [m["ticker"] for m in ms]
        candles = _candles_archive(names, t0, t1) if archive else _candles_live(names, t0, t1)
        keep = [{k: m.get(k) for k in ("ticker", "floor_strike", "open_time", "close_time",
                                         "result", "expiration_value", "status")} for m in ms]
        settled = all(m.get("result") in ("yes", "no") for m in ms)
        f.write_text(json.dumps({"event": tk, "settled": settled, "markets": keep, "candles": candles}))
        print(tk, len(ms), "contracts", sum(len(v) for v in candles.values()), "hourly quotes", flush=True)


def load() -> pd.DataFrame:
    """One row per contract and hour: event, settle time, settle value, strike, hour end, bid, ask."""
    rows = []
    for f in sorted(DIR.glob(SERIES + "-*.json")):
        d = json.loads(f.read_text())
        if not d.get("settled"):
            continue
        for m in d["markets"]:
            try:
                value = float(m["expiration_value"])
            except (TypeError, ValueError):
                continue
            for ts, bid, ask in d["candles"].get(m["ticker"], []):
                rows.append((d["event"], m["close_time"], value, float(m["floor_strike"]), ts, bid, ask))
    q = pd.DataFrame(rows, columns=["event", "close_time", "settle", "strike", "ts", "bid", "ask"])
    q["bid"] = pd.to_numeric(q["bid"], errors="coerce")
    q["ask"] = pd.to_numeric(q["ask"], errors="coerce")
    q["close_time"] = pd.to_datetime(q["close_time"], utc=True)
    return q


def _falling(p: np.ndarray) -> np.ndarray:
    """Nearest sequence that never rises as the strike goes up (pool adjacent violators)."""
    vals, cnt = [], []
    for v in -np.asarray(p, float):
        vals.append(v)
        cnt.append(1)
        while len(vals) > 1 and vals[-2] > vals[-1]:
            v2, c2 = vals.pop(), cnt.pop()
            vals[-1] = (vals[-1] * cnt[-1] + v2 * c2) / (cnt[-1] + c2)
            cnt[-1] += c2
    return -np.repeat(vals, cnt)


def ladder(q: pd.DataFrame, ts: int, stale_hours: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """Strikes and the market's probability of a close above each, at the hour ending `ts`.

    A contract with no quote in that hour uses its latest quote from the previous
    `stale_hours` hours. Contracts quoted wider than MAX_SPREAD are left out.
    """
    w = q[(q["ts"] <= ts) & (q["ts"] > ts - stale_hours * 3600)]
    w = w.sort_values("ts").groupby("strike").tail(1)
    w = w[w["bid"].notna() & w["ask"].notna() & (w["ask"] - w["bid"] <= MAX_SPREAD)].sort_values("strike")
    if len(w) < 3:
        return np.array([]), np.array([])
    return w["strike"].to_numpy(), _falling(((w["bid"] + w["ask"]) / 2).to_numpy())


def quantile(K: np.ndarray, above: np.ndarray, p: float) -> float:
    """Price below which the market puts probability p, by straight line between strikes."""
    F = 1 - above
    if len(K) == 0 or F[0] > p or F[-1] < p:
        return np.nan
    j = int(np.argmax(F >= p))
    if j == 0:
        return float(K[0])
    if F[j] == F[j - 1]:
        return float(K[j - 1])
    return float(K[j - 1] + (p - F[j - 1]) / (F[j] - F[j - 1]) * (K[j] - K[j - 1]))


def _interval_scores(lo, hi, y, L):
    a = 1 - L
    return (hi - lo) + (2 / a) * np.clip(lo - y, 0, None) + (2 / a) * np.clip(y - hi, 0, None)


def compare() -> dict:
    """Score the market's ranges and ours on the same weeks and the same moments."""
    q = load()
    ours = pd.read_csv(OUT / "backtest_ledger.csv", parse_dates=["data_cutoff_utc"])
    ours["week"] = ours["week"].astype(str)
    ev = q.groupby("event").agg(close_time=("close_time", "first"), settle=("settle", "first")).reset_index()
    local = ev["close_time"].dt.tz_convert("America/New_York")
    ev = ev[(local.dt.weekday == 4) & (local.dt.hour == 17)].copy()
    ev["week"] = ev["close_time"].dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d")
    rows = []
    for _, e in ev.iterrows():
        qe = q[q["event"] == e["event"]]
        for _, r in ours[ours["week"] == e["week"]].iterrows():
            ts = int(r["data_cutoff_utc"].timestamp())
            K, above = ladder(qe, ts)
            med = quantile(K, above, 0.5)
            row = {"week": e["week"], "checkpoint": r["checkpoint"], "price": r["price_at_cutoff"],
                   "our_close": r["actual_close"], "market_close": e["settle"], "market_median": med,
                   "contracts_quoted": len(K)}
            for L in LEVELS:
                k = int(L * 100)
                row[f"m_lo{k}"] = quantile(K, above, (1 - L) / 2)
                row[f"m_hi{k}"] = quantile(K, above, 1 - (1 - L) / 2)
                row[f"o_lo{k}"], row[f"o_hi{k}"] = r[f"low{k}"], r[f"high{k}"]
            rows.append(row)
    d = pd.DataFrame(rows)
    need = [f"m_{s}{int(L * 100)}" for L in LEVELS for s in ("lo", "hi")] + ["market_median"]
    full = d.dropna(subset=need).copy()
    for side, close, centre in (("m", "market_close", "market_median"), ("o", "our_close", "price")):
        y = np.log(full[close].to_numpy())
        wis = np.zeros(len(full))
        for L in LEVELS:
            k = int(L * 100)
            lo, hi = full[f"{side}_lo{k}"].to_numpy(), full[f"{side}_hi{k}"].to_numpy()
            full[f"{side}_in{k}"] = (full[close] >= lo) & (full[close] <= hi)
            full[f"{side}_w{k}"] = (hi - lo) / full[centre] * 100
            wis += (1 - L) / 2 * _interval_scores(np.log(lo), np.log(hi), y, L)
        full[f"{side}_score"] = wis / len(LEVELS) * 100
        full[f"{side}_centre_err"] = np.abs(y - np.log(full[centre].to_numpy())) * 100
    full.to_csv(OUT / "market_compare.csv", index=False)

    def block(f):
        out = {"forecasts": int(len(f)), "weeks": int(f["week"].nunique())}
        for side, name in (("m", "market"), ("o", "ours")):
            out[name] = {
                **{f"cover{int(L * 100)}": round(float(f[f"{side}_in{int(L * 100)}"].mean()) * 100, 1) for L in LEVELS},
                **{f"width{int(L * 100)}": round(float(f[f"{side}_w{int(L * 100)}"].mean()), 2) for L in LEVELS},
                "score": round(float(f[f"{side}_score"].mean()), 4),
                "centre_error": round(float(f[f"{side}_centre_err"].mean()), 3),
            }
        out["score_ours_over_market"] = round(out["ours"]["score"] / out["market"]["score"], 3)
        wk = f.groupby("week")[["m_score", "o_score"]].mean()
        out["weeks_ours_better"] = int((wk["o_score"] < wk["m_score"]).sum())
        out["weeks_market_better"] = int((wk["m_score"] < wk["o_score"]).sum())
        return out

    res = {
        "market": "Kalshi weekly gold series KXGOLDW, hourly best bid and offer",
        "first_week": full["week"].min(), "last_week": full["week"].max(),
        "weeks_listed": int(q["event"].nunique()), "weeks_same_target": int(len(ev)),
        "forecasts_matched": int(len(d)), "forecasts_scored": int(len(full)),
        "max_spread": MAX_SPREAD,
        "close_gap_pct_median": round(float((np.abs(np.log(full["market_close"] / full["our_close"])) * 100).median()), 3),
        "close_gap_pct_max": round(float((np.abs(np.log(full["market_close"] / full["our_close"])) * 100).max()), 3),
        "all": block(full),
        "by_checkpoint": {c: block(full[full["checkpoint"] == c]) for c in ("Mon", "Tue", "Wed", "Thu")
                          if (full["checkpoint"] == c).any()},
    }
    # rough and quiet halves, split after the fact at the median of each week's largest move
    top = full.groupby("week")["o_centre_err"].max()
    rough = full["week"].map(top) >= top.median()
    res["rough_weeks"], res["quiet_weeks"] = block(full[rough]), block(full[~rough])
    (OUT / "market_test.json").write_text(json.dumps(res, indent=1))
    return res


BLEND_WITH = ("atr_14d", "har", "pool_size", "pool_ladder", "aftershock")


def _our_forecasts() -> pd.DataFrame:
    """Walk-forward forecasts of our methods: the second round and, when they have been run, the later ones."""
    out = pd.read_parquet(OUT / "round2_forecasts.parquet")
    for name in ("pooled_forecasts.parquet", "outside_forecasts.parquet"):
        if (OUT / name).exists():
            more = pd.read_parquet(OUT / name)
            out = pd.concat([out, more[~more["method"].isin(set(out["method"]))]], ignore_index=True)
    return out


def _resampled(ours: pd.Series, theirs: pd.Series, draws: int = 4000) -> dict:
    """How firm a lead is: redraw the weeks with replacement and recompute the ratio of mean scores each time."""
    a, b = ours.to_numpy(), theirs.reindex(ours.index).to_numpy()
    pick = np.random.default_rng(0).integers(0, len(a), size=(draws, len(a)))
    ratio = a[pick].mean(axis=1) / b[pick].mean(axis=1)
    return {"ratio_5th": round(float(np.quantile(ratio, 0.05)), 3), "ratio_95th": round(float(np.quantile(ratio, 0.95)), 3),
            "draws_ahead_pct": round(float((ratio < 1).mean()) * 100, 1)}


def compare_candidates() -> dict | None:
    """Score the second-round methods on the very forecasts the market comparison used."""
    f, c = OUT / "round2_forecasts.parquet", OUT / "market_compare.csv"
    if not (f.exists() and c.exists()):
        return None
    base = pd.read_csv(c)
    r = _our_forecasts()
    label = {96: "Mon", 72: "Tue", 48: "Wed", 24: "Thu"}
    r = r.assign(week=pd.to_datetime(r["week"]).dt.strftime("%Y-%m-%d"), checkpoint=r["H"].map(label))
    cols = [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]

    def stats(lo, hi, close, centre, weeks_col):
        y = np.log(close)
        wis = np.zeros(len(y))
        out = {}
        for L in LEVELS:
            k = int(L * 100)
            out[f"cover{k}"] = round(float(((close >= lo[k]) & (close <= hi[k])).mean()) * 100, 1)
            out[f"width{k}"] = round(float(((hi[k] - lo[k]) / centre).mean()) * 100, 2)
            wis += (1 - L) / 2 * _interval_scores(np.log(lo[k]), np.log(hi[k]), y, L)
        per = wis / len(LEVELS) * 100
        out["score"] = round(float(per.mean()), 4)
        return out, pd.Series(per).groupby(weeks_col.to_numpy()).mean()

    m_stats, m_week = stats({int(L * 100): base[f"m_lo{int(L * 100)}"].to_numpy() for L in LEVELS},
                            {int(L * 100): base[f"m_hi{int(L * 100)}"].to_numpy() for L in LEVELS},
                            base["market_close"].to_numpy(), base["market_median"].to_numpy(), base["week"])
    out = {"forecasts": int(len(base)), "weeks": int(base["week"].nunique()), "market": m_stats, "methods": {}}
    for name, g in r.groupby("method"):
        j = base[["week", "checkpoint", "price", "our_close"]].merge(g[["week", "checkpoint"] + cols],
                                                                      on=["week", "checkpoint"], how="left")
        if j[cols].isna().any().any():
            continue
        P = j["price"].to_numpy()
        st, wk = stats({int(L * 100): P * np.exp(j[f"lo{int(L * 100)}"].to_numpy()) for L in LEVELS},
                       {int(L * 100): P * np.exp(j[f"hi{int(L * 100)}"].to_numpy()) for L in LEVELS},
                       j["our_close"].to_numpy(), P, j["week"])
        st["score_over_market"] = round(st["score"] / m_stats["score"], 3)
        st["weeks_better_than_market"] = int((wk < m_week).sum())
        st["resampled"] = _resampled(wk, m_week)
        out["methods"][name] = st
    res = json.loads((OUT / "market_test.json").read_text())
    res["candidates"] = out
    (OUT / "market_test.json").write_text(json.dumps(res, indent=1))
    return out


def combine() -> dict | None:
    """Blend each of our methods with the market: the plain average of the two, bound by bound.

    The weights are fixed at one half each and nothing is fitted, so the
    blend's score on these weeks is an honest reading, though of few weeks.
    A blend beats both of its members when their misses fall in different weeks.
    """
    f, c = OUT / "round2_forecasts.parquet", OUT / "market_compare.csv"
    if not (f.exists() and c.exists()):
        return None
    base = pd.read_csv(c)
    r = _our_forecasts()
    label = {96: "Mon", 72: "Tue", 48: "Wed", 24: "Thu"}
    r = r.assign(week=pd.to_datetime(r["week"]).dt.strftime("%Y-%m-%d"), checkpoint=r["H"].map(label))
    cols = [f"{a}{int(L * 100)}" for L in LEVELS for a in ("lo", "hi")]
    close = base["our_close"].to_numpy()
    y = np.log(close)

    def stats(lo, hi):
        wis = np.zeros(len(y))
        out = {}
        for L in LEVELS:
            k = int(L * 100)
            out[f"cover{k}"] = round(float(((y >= lo[k]) & (y <= hi[k])).mean()) * 100, 1)
            out[f"width{k}"] = round(float((np.exp(hi[k]) - np.exp(lo[k])).mean() / close.mean()) * 100, 2)
            wis += (1 - L) / 2 * _interval_scores(lo[k], hi[k], y, L)
        per = pd.Series(wis / len(LEVELS) * 100)
        out["score"] = round(float(per.mean()), 4)
        return out, per.groupby(base["week"].to_numpy()).mean()

    m_lo = {int(L * 100): np.log(base[f"m_lo{int(L * 100)}"].to_numpy()) for L in LEVELS}
    m_hi = {int(L * 100): np.log(base[f"m_hi{int(L * 100)}"].to_numpy()) for L in LEVELS}
    m_stats, m_week = stats(m_lo, m_hi)
    out = {"forecasts": int(len(base)), "weeks": int(base["week"].nunique()), "market": m_stats, "blends": {}}
    for name in [n for n in BLEND_WITH if n in set(r["method"])]:
        g = r[r["method"] == name]
        j = base[["week", "checkpoint", "price"]].merge(g[["week", "checkpoint"] + cols], on=["week", "checkpoint"], how="left")
        if j[cols].isna().any().any():
            continue
        lp = np.log(j["price"].to_numpy())
        o_lo = {int(L * 100): lp + j[f"lo{int(L * 100)}"].to_numpy() for L in LEVELS}
        o_hi = {int(L * 100): lp + j[f"hi{int(L * 100)}"].to_numpy() for L in LEVELS}
        own, own_week = stats(o_lo, o_hi)
        both, both_week = stats({k: (o_lo[k] + m_lo[k]) / 2 for k in o_lo}, {k: (o_hi[k] + m_hi[k]) / 2 for k in o_hi})
        out["blends"][name] = {
            "alone": own, "blend": both,
            "blend_over_market": round(both["score"] / m_stats["score"], 3),
            "blend_over_alone": round(both["score"] / own["score"], 3),
            "weeks_blend_better_than_market": int((both_week < m_week).sum()),
            "weeks_blend_better_than_alone": int((both_week < own_week).sum()),
            "resampled": _resampled(both_week, m_week),
        }
    res = json.loads((OUT / "market_test.json").read_text())
    res["combined"] = out
    (OUT / "market_test.json").write_text(json.dumps(res, indent=1))
    return out


if __name__ == "__main__":
    if "--combine" in sys.argv:
        print(json.dumps(combine(), indent=1))
    elif "--candidates" in sys.argv:
        print(json.dumps(compare_candidates(), indent=1))
    else:
        if "--no-download" not in sys.argv:
            download()
        print(json.dumps(compare(), indent=1))
