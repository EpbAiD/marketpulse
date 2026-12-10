"""Settings for the daily range scorecard.

Every number here is part of the scoring protocol (see PROTOCOL.md). Changing
one changes what the record means, so a change needs a new protocol version
and a note in the decision log, not a quiet edit.
"""
import os
from pathlib import Path

PROTOCOL_VERSION = 1

# What is forecast: the size of daily moves over the next HORIZON trading days,
# and a range that the total move over those days should fall inside
# COVERAGE of the time.
HORIZON = 10
COVERAGE = 0.80

# kind "return": moves are percentage changes in price.
# kind "change": moves are changes in the level itself (a yield, in points).
ASSETS = {
    "GSPC":   {"ticker": "^GSPC",    "name": "S&P 500",                "kind": "return"},
    "IXIC":   {"ticker": "^IXIC",    "name": "Nasdaq Composite",       "kind": "return"},
    "GOLD":   {"ticker": "GC=F",     "name": "Gold",                   "kind": "return"},
    "SILVER": {"ticker": "SI=F",     "name": "Silver",                 "kind": "return"},
    "OIL":    {"ticker": "CL=F",     "name": "Crude oil",              "kind": "return"},
    "COPPER": {"ticker": "HG=F",     "name": "Copper",                 "kind": "return"},
    "DXY":    {"ticker": "DX-Y.NYB", "name": "US dollar index",        "kind": "return"},
    "TNX":    {"ticker": "^TNX",     "name": "10-year Treasury yield", "kind": "change"},
}
CALENDAR_ASSET = "GSPC"          # a trading day is a day the S&P 500 has a close
VIX_TICKER = "^VIX"
HISTORY_START = "2005-01-01"

# Smallest daily move the logs will accept (0.01% for prices, 0.1bp for yields).
FLOOR = {"return": 1e-4, "change": 1e-3}

# Entrants. The first two are the baselines every other entrant is judged against.
BASELINES = ["naive", "average"]
NEURAL = ["nhits", "nbeatsx", "patchtst"]
ENTRANTS = BASELINES + ["simple"] + NEURAL + ["blend"]
REFERENCE = "naive"              # "error vs naive" is measured against this one

AVERAGE_WINDOW = 1260            # "average" = mean of the last five years
SIMPLE_MIN_TRAIN = 500           # rows the linear model needs before it forecasts

# Neural models
EXOG = ["rv1", "rv22", "rv66", "vix"]
VAL_SIZE = 250                   # most recent days held out to stop training
PREDICT_WINDOW = 80              # history each neural forecast is given
BACKTEST_TRAINED_THROUGH = "2021-12-31"

# Range calibration: the 10% and 90% points of past (move / forecast) ratios.
CALIB_WINDOW = 1000
CALIB_MIN = 250

# Model reviews. Results are compared in blocks of BLOCK forecast days because
# forecasts made on neighbouring days cover almost the same 10 days.
BLOCK = HORIZON
MIN_BLOCKS = 6                   # no decision before this much evidence
MAX_BLOCKS = 12                  # a challenger that has not won by now is retired
ALPHA = 0.025                    # one-sided significance needed to replace a model

# Risk level: the expected move size against what is usual for that market.
# "Usual" is the median typical daily move over the last five years.
RISK_WINDOW = 1260
RISK_MIN = 750
RISK_LOW = 0.80                  # expected moves below 0.8x usual: Low
RISK_HIGH = 1.25                 # expected moves above 1.25x usual: High

# Warning levels shown in the report (they flag, they do not decide).
COVERAGE_BAND = (0.72, 0.88)     # 80% range landing outside this band gets flagged
HEALTH_WINDOW = 60               # forecast days in the "recent" columns

OUT_DIR = Path(os.environ.get("SCORECARD_DIR", "outputs/scorecard"))
