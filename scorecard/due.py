"""Is there a finished US session that the report has not covered yet?

    python -m scorecard.due        # prints due=true or due=false

GitHub starts scheduled jobs late, by anything from minutes to most of a day,
so the daily job is started every hour. This check lets every start but one
finish within seconds: there is work to do only when a session has closed
since the report was last written. Any doubt counts as work to do, because a
needless full run costs minutes and a skipped one can cost a day of record.
"""
from __future__ import annotations

import sys
from datetime import datetime

import pandas as pd

from . import config as C
from . import data, report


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
    print(f"Latest finished session: {latest}. Report covers: {covered}. Work to do: {due}.", file=sys.stderr)
    print(f"due={'true' if due else 'false'}")


if __name__ == "__main__":
    main()
