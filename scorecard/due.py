"""Is there a finished US session that the report has not covered yet?

    python -m scorecard.due        # prints due=true or due=false, and wait=<seconds> or wait=

GitHub starts scheduled jobs late, by anything from minutes to most of a day,
so the daily job is started every hour. This check lets every start but one
finish within seconds: there is work to do only when a session has closed
since the report was last written. Any doubt counts as work to do, because a
needless full run costs minutes and a skipped one can cost a day of record.

A start that arrives in the hour before today's session becomes final is told
to wait for that moment, so the report comes out as soon as it can.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

import pandas as pd

from . import config as C
from . import data, report


FINAL_AT = (21, 15)        # a session's prices are trusted from 21:15 UTC on its date (data.last_final_session)
WAIT_WITHIN = 3600         # a start this close to that moment waits for it


def seconds_until_final(now_utc: datetime) -> int | None:
    """How long to wait for today's session to count as finished, if that is under an hour away.

    None on weekends and at any other time. On a US holiday the wait is
    wasted and the job then finds nothing new, which is harmless.
    """
    if now_utc.weekday() >= 5:
        return None
    final = now_utc.replace(hour=FINAL_AT[0], minute=FINAL_AT[1], second=0, microsecond=0)
    gap = (final - now_utc).total_seconds()
    return int(gap) + 45 if 0 < gap <= WAIT_WITHIN else None


def is_due(latest_session: str | None, covered: str | None) -> bool:
    """True unless the report is known to cover the latest finished session."""
    if not latest_session or not covered:
        return True
    return covered < latest_session


def latest_finished_session(now_utc: datetime | None = None) -> str:
    closes = data._download(C.ASSETS[C.CALENDAR_ASSET]["ticker"])
    final = pd.Timestamp(data.last_final_session(now_utc))
    return closes.loc[:final].index[-1].strftime("%Y-%m-%d")


def main() -> None:
    path = C.OUT_DIR / "SCORECARD.md"
    covered = report.covered_through(path.read_text()) if path.exists() else None
    try:
        latest = latest_finished_session()
    except Exception as exc:  # no prices: let the full job try, it reports failures properly
        print(f"Could not check prices ({exc}); running the full job.", file=sys.stderr)
        latest = None
    due = is_due(latest, covered)
    wait = None if due else seconds_until_final(datetime.now(timezone.utc))
    print(f"Latest finished session: {latest}. Report covers: {covered}. Work to do: {due}. "
          f"Wait for today's close: {wait or 'no'}.", file=sys.stderr)
    print(f"due={'true' if due else 'false'}")
    print(f"wait={wait or ''}")


if __name__ == "__main__":
    main()
