# Gold weekly close

A range forecast for where spot gold (XAU/USD) closes at the end of this week and at the end of next week, made from prices so far and scored against what happened.

It forecasts a range, not a price and not a direction. The back-test found no method that predicts the direction of the rest of the week.

## Run it

```
python -m goldweek.data                 # download or refresh the hourly history (about 10 minutes the first time)
python -m goldweek.fine                 # optional: 1-minute history, about an hour, only needed for the 5-minute test
python -m goldweek.backtest             # walk-forward test of every method; chooses the method by the fixed rule
python -m goldweek.backtest --next-only # only the next-week, Thursday-week and fixed-band tests (seconds)
python -m goldweek.implied              # optional: download the options-implied volatility history from Cboe
python -m goldweek.backtest --implied-only  # test implied volatility against the method in use (seconds)
python -m goldweek.events               # rebuild the calendar of jobs reports, inflation reports and Fed decisions (about once a year)
python -m goldweek.backtest --round2-only   # test the second round of candidates: events, stock-market volatility, size model
python -m goldweek.backtest --near-only     # test the final hours before a close
python -m goldweek.market --candidates  # score the second-round methods on the forecasts shared with the prediction market
python -m goldweek.markets              # third round: download hourly history for about 55 other markets (first run about 85 minutes)
python -m goldweek.pooled               # third round: train on all markets, test on gold (about 5 minutes; --rebuild starts from the price files)
python -m goldweek.after                # fourth round: the gap from an incident to the close, and events already released as inputs (about 2 minutes)
python -m goldweek.outside              # third round: aftershock model and a pretrained model (--no-model skips the pretrained one)
python -m goldweek.market --combine     # blend each method with the prediction market
python -m goldweek.market               # optional: compare with a public prediction market on the same close (first download about 5 minutes)
python -m goldweek.report               # writes outputs/goldweek/REPORT.md
python -m goldweek.forecast             # this week's and next week's forecast, printed and written to outputs/goldweek/LATEST.md
python -m goldweek.forecast --record    # the same, and append it to the record
python tests/test_goldweek.py           # checks, no network needed
```

The back-test needs `scikit-learn` and `lightgbm`; the forecast and the record need only `numpy`, `pandas`, `pyarrow`, `scipy` and `requests`.

## When it runs

On GitHub the forecast for this week's close and next week's close is remade every trading day, Monday to Friday, after the 17:00 New York close. The outcomes are written once the week has closed. GitHub often starts scheduled jobs a few hours late; a late start uses the latest completed hour, and the page states the hour it used.

If the price feed refuses the download, the job stops and writes nothing that day.

## Definitions

- **Price.** Dukascopy Bank's spot XAU/USD quotes, USD per troy ounce, mid of bid and ask. Not futures.
- **Week.** Sunday 18:00 to Friday 17:00, New York time.
- **Weekly close.** The last mid quote before the weekly shutdown, taken as the close of the last hourly bar of the week. Normally that is Friday 17:00 New York (21:00 UTC in summer, 22:00 UTC in winter).
- **Weeks that end on Thursday.** When Friday is a market holiday the week ends with Thursday's session and that last quote is the weekly close. The holidays are fixed by the calendar: Good Friday, 25 December or 1 January on a Friday, and 24 December on a Friday. Such a week is still labelled by its Friday date in the files.
- **Checkpoint.** A whole number of hours before that close. The standard four are the 17:00 New York closes of Monday, Tuesday, Wednesday and Thursday. The live forecast uses the latest completed hour, whatever it is, and reports the back-test for that same hour of the week.
- **Range.** A lower and upper price for the weekly close at 50%, 70%, 80% and 90%. The 70% range is the primary one.
- **Next week's range.** The same method with a longer time to run: from the latest price to the close of the following week. It is given alongside this week's range, and on its own once the week has closed.
- **Fixed band.** The same forecast read the other way round: for a set distance either side of the current price (0.5%, 1%, 2%, 3%), the probability that the close lands inside it. Checked in the back-test by comparing the stated probability with how often it happened.
- **Held.** The share of past weeks in which the actual close was inside the range the method gave at that hour, each range made only from earlier data.
- **Final day.** A forecast made with fewer than 24 hours left is calibrated on the latest two years of weeks instead of all history, because the all-history ranges proved too narrow there (`near_close_test.json`). Its record rows carry the method name `atr_recent2y`.

## Rules of the record

- `outputs/goldweek/ledger.csv` is only appended to. A forecast row is written once and never changed. The commit that adds it is the proof of when it existed.
- Each row carries the time it was written and the data cutoff it used. Only rows written within two hours of their cutoff count in the live record; a row written later is a replay and is kept but not counted.
- Outcomes go to `ledger_scores.csv` after the week has closed. Misses are kept like hits.
- Weeks that end on Thursday are forecast with the ranges of normal weeks at the same number of hours before the close. There are too few of them to calibrate separately; `next_week.json` holds how those ranges did on the ones in the history.
- Next-week rows are marked `next-` in the `checkpoint` column and carry the week they forecast in `week`. They are scored separately from same-week rows.
- A next-week forecast is calibrated only on past forecasts whose week had already closed when it was made.
- The method is the one named in `outputs/goldweek/selection.json` (`in_use`). It changes only by rerunning the back-test and the same selection rule, and the record keeps the method name on every row. The implied-volatility methods are judged by that same rule on the weeks their data covers.

## What is in the code

| File | Purpose |
|---|---|
| `data.py` | Download and cache hourly prices |
| `fine.py` | Optional 1-minute download, reduced to 5-minute moves per hour |
| `implied.py` | Optional options-implied volatility (Cboe GVZ) download and lookup |
| `events.py`, `events.csv` | Calendar of scheduled US events (jobs report, inflation report, Fed decisions), used by the second-round candidates only |
| `market.py` | Optional comparison with a public prediction market (Kalshi weekly gold contracts); not used in the forecast |
| `markets.py` | Hourly prices for other liquid markets from the same feed, used only to train the many-market models |
| `pooled.py` | Third-round candidates trained on all markets and tested on gold: size model, ladder of yes/no questions, path signature, state of the other markets |
| `after.py` | Fourth round: measures the gap from a scheduled release or sudden move to the week's close, and tests the released events as inputs |
| `outside.py` | Third-round candidates from other fields: a shock-and-aftershock model and a pretrained general model (Chronos-Bolt); the pretrained model needs `pip install --no-deps --target data/goldweek/pretrained/lib chronos-forecasting==1.4.1` |
| `weeks.py` | Week calendar, checkpoints, trajectory features |
| `models.py` | Baselines and candidate methods, with conformal calibration |
| `backtest.py` | Walk-forward tests (this week, next week, Thursday weeks), scores, selection rule |
| `forecast.py` | This week's and next week's forecast, and the record |
| `report.py` | Builds the back-test report |

Results are in `outputs/goldweek/REPORT.md`.
