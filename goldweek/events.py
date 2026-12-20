"""Scheduled US events that move gold: the jobs report, the inflation report and Fed decisions.

Run:  python -m goldweek.events        rebuild events.csv from the publishers' pages

Sources
- Fed decisions: the Federal Reserve's own meeting pages. The decision is
  announced on the last day of a scheduled meeting, at 14:00 New York time
  (14:15 before 2013, which is the same hourly bar). Unscheduled meetings
  and conference calls are left out: nobody could have counted on them.
- Jobs report (Employment Situation) and inflation report (Consumer Price
  Index): the Bureau of Labor Statistics' archive lists of past releases,
  whose file names carry the release date, and its schedule of coming
  releases. Both are released at 08:30 New York time. The Bureau's site
  refuses scripted requests, so its pages are read from the Internet
  Archive's copy.

All three are announced long in advance, so a forecast may count the events
that fall between its data cutoff and the weekly close. The one exception is
a release postponed by a government shutdown, whose new date is set only
days ahead; those few dates are used as they happened.

events.csv is kept in the repository so that a forecast needs no network
for it. It has to be rebuilt about once a year to pick up the new schedules.
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import data, weeks
from .weeks import NY

FILE = Path(__file__).with_name("events.csv")
RAW = data.RAW.parent / "events"
KINDS = ("jobs", "cpi", "fed")
COLS = [f"ev_{k}" for k in KINDS]
PAST = [f"past_{k}" for k in KINDS]
TIME = {"jobs": "08:30", "cpi": "08:30", "fed": "14:00"}
NAME = {"jobs": "US jobs report", "cpi": "US inflation report", "fed": "Fed decision"}
FIRST_YEAR = 2003
ARCHIVE = "https://web.archive.org/web/2026id_/"
FED = "https://www.federalreserve.gov/monetarypolicy/"
BLS = "https://www.bls.gov/"
MONTHS = {m[:3].lower(): i for i, m in enumerate(calendar.month_name) if m}
HEAD = {"User-Agent": "Mozilla/5.0 (research-client)"}


def _fetch(name: str, url: str) -> str:
    f = RAW / name
    if f.exists() and f.stat().st_size > 2000:
        return f.read_text(errors="ignore")
    last = None
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=120, headers=HEAD)
            if r.status_code == 200 and len(r.text) > 2000:
                RAW.mkdir(parents=True, exist_ok=True)
                f.write_text(r.text)
                return r.text
            last = f"http {r.status_code}"
        except requests.RequestException as e:
            last = repr(e)
        time.sleep(5 + 10 * attempt)
    raise RuntimeError(f"could not read {url}: {last}")


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def fed_historical(year: int, odd: list) -> list[dt.date]:
    """Decision days of the scheduled meetings on one of the Fed's yearly history pages."""
    html = _fetch(f"fed_{year}.htm", f"{FED}fomchistorical{year}.htm")
    out = []
    # "January 26-27 Meeting", "March 16 Meeting", "April/May 30-1 Meeting", "January 31-February 1 Meeting"
    shape = re.compile(r"([A-Z][a-z]+)(?:/([A-Z][a-z]+))?\s+(\d{1,2})(?:\s*[-–]\s*(?:([A-Z][a-z]+)\s+)?(\d{1,2}))?\s+Meeting")
    for h in re.findall(r"<h5[^>]*>(.*?)</h5>", html, flags=re.S):
        text = _text(h)
        low = text.lower()
        if "Meeting" not in text or "unscheduled" in low or "cancel" in low or "Call" in text:
            continue
        m = shape.match(text)
        if not m:
            odd.append(f"{year}: {text}")
            continue
        two_days = m.group(5) is not None
        month = (m.group(4) or m.group(2) or m.group(1)) if two_days else m.group(1)
        out.append(dt.date(year, MONTHS[month[:3].lower()], int(m.group(5) or m.group(3))))
    return out


def fed_calendar(odd: list) -> list[dt.date]:
    """Decision days of the scheduled meetings on the Fed's current calendar page (recent and coming years)."""
    html = _fetch("fed_calendar.htm", f"{FED}fomccalendars.htm")
    heads = sorted((m.start(), int(m.group(1))) for m in re.finditer(r"(\d{4}) FOMC Meetings", html))
    out = []
    pair = re.compile(r'fomc-meeting__month[^>]*>\s*(?:<strong>)?\s*([A-Za-z/]+)\s*(?:</strong>)?\s*</div>\s*'
                      r'<div[^>]*fomc-meeting__date[^>]*>\s*([^<]*?)\s*</div>')
    for k, (pos, year) in enumerate(heads):
        end = heads[k + 1][0] if k + 1 < len(heads) else len(html)
        for month, days in pair.findall(html[pos:end]):
            low = days.lower()
            if "unscheduled" in low or "notation" in low or "cancel" in low:
                continue
            nums = re.findall(r"\d+", days)
            parts = month.split("/")
            if not nums or parts[-1][:3].lower() not in MONTHS:
                odd.append(f"{year}: {month} {days}")
                continue
            last_month = parts[-1] if len(nums) > 1 else parts[0]
            out.append(dt.date(year, MONTHS[last_month[:3].lower()], int(nums[-1])))
    return out


def bls_past(page: str) -> list[dt.date]:
    """Release dates from the Bureau's archive list: each past release is a file named by its date."""
    html = _fetch(f"bls_{page}_archive.htm", f"{ARCHIVE}{BLS}bls/news-release/{page}.htm")
    found = set(re.findall(rf"{page}_(\d{{8}})\.(?:htm|txt|pdf)", html))
    return sorted(dt.datetime.strptime(x, "%m%d%Y").date() for x in found)


def bls_coming(page: str, after: dt.date) -> list[dt.date]:
    """Release dates later than `after` on the Bureau's schedule page."""
    try:
        html = _fetch(f"bls_{page}_schedule.htm", f"{ARCHIVE}{BLS}schedule/news_release/{page}.htm")
    except RuntimeError:
        return []
    out = set()
    for mon, day, year in re.findall(r"\b([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2}),\s+(\d{4})\b", _text(html)):
        if mon.lower() in MONTHS:
            d = dt.date(int(year), MONTHS[mon.lower()], int(day))
            if d > after:
                out.add(d)
    return sorted(out)


def build() -> pd.DataFrame:
    odd: list[str] = []
    cal = fed_calendar(odd)
    first_cal = min(d.year for d in cal)
    fed = [d for y in range(FIRST_YEAR, first_cal) for d in fed_historical(y, odd)] + cal
    rows = [(d, "fed") for d in fed]
    for kind, page in (("jobs", "empsit"), ("cpi", "cpi")):
        past = bls_past(page)
        rows += [(d, kind) for d in past + bls_coming(page, past[-1] if past else dt.date(1900, 1, 1))]
    e = pd.DataFrame(rows, columns=["date", "kind"]).drop_duplicates()
    e = e[pd.to_datetime(e["date"]).dt.year >= FIRST_YEAR].sort_values(["date", "kind"])
    e["time_ny"] = e["kind"].map(TIME)
    e[["date", "time_ny", "kind"]].to_csv(FILE, index=False)
    per_year = e.assign(year=pd.to_datetime(e["date"]).dt.year).groupby(["year", "kind"]).size().unstack(fill_value=0)
    print(per_year.to_string())
    print("headings not understood:", odd if odd else "none")
    for k in KINDS:
        d = e.loc[e.kind == k, "date"]
        print(f"{k}: {len(d)} dates, {d.min()} to {d.max()}")
    return e


def read() -> pd.DataFrame | None:
    """The calendar as UTC moments: columns `when` and `kind`."""
    if not FILE.exists():
        return None
    e = pd.read_csv(FILE)
    when = pd.to_datetime(e["date"] + " " + e["time_ny"]).dt.tz_localize(NY).dt.tz_convert("UTC")
    return pd.DataFrame({"when": when, "kind": e["kind"]}).sort_values("when").reset_index(drop=True)


def _naive(x) -> np.ndarray:
    return pd.DatetimeIndex(x).tz_convert("UTC").tz_localize(None).to_numpy()


def counts(start_utc, end_utc, ev: pd.DataFrame | None = None) -> np.ndarray:
    """Events of each kind that fall after `start` and no later than `end`; one row per pair, one column per kind."""
    ev = read() if ev is None else ev
    a, b = _naive(start_utc), _naive(end_utc)
    out = np.zeros((len(a), len(KINDS)))
    for j, k in enumerate(KINDS):
        w = np.sort(_naive(ev.loc[ev["kind"] == k, "when"]))
        out[:, j] = np.searchsorted(w, b, side="right") - np.searchsorted(w, a, side="right")
    return out


def covered_until(ev: pd.DataFrame | None = None) -> pd.Timestamp:
    """The calendar is complete up to the earliest of the three kinds' last dates."""
    ev = read() if ev is None else ev
    return min(ev.loc[ev["kind"] == k, "when"].max() for k in KINDS)


def attach(t: pd.DataFrame, ev: pd.DataFrame | None = None, next_week: bool = False) -> pd.DataFrame:
    """Add ev_jobs, ev_cpi and ev_fed: events between each row's data cutoff and the scheduled weekly close."""
    ev = read() if ev is None else ev
    step = pd.Timedelta(days=7 if next_week else 0)
    end = pd.DatetimeIndex([weeks.week_close_utc(f + step) for f in t.index])
    c = counts(t["cut_utc"], end, ev)
    return t.assign(**{col: c[:, j] for j, col in enumerate(COLS)})


def attach_past(t: pd.DataFrame, ev: pd.DataFrame | None = None) -> pd.DataFrame:
    """Add past_jobs, past_cpi and past_fed: events already released this week, between its opening and each row's data cutoff."""
    ev = read() if ev is None else ev
    start = pd.DatetimeIndex([weeks.week_close_utc(f) - pd.Timedelta(days=6) for f in t.index])   # the weekend before
    c = counts(start, t["cut_utc"], ev)
    return t.assign(**{col: c[:, j] for j, col in enumerate(PAST)})


if __name__ == "__main__":
    build()
