# MarketPulse: Project Overview

One document that explains what the project is, how it works, what the evidence says, and how it got here. It is written for a reader who has not seen the code.

Last updated: 2026-12-14.

The first version of the project is described in [first_version/docs/PROJECT_OVERVIEW_first_system.md](../first_version/docs/PROJECT_OVERVIEW_first_system.md), which is kept as a record.

---

## Contents

1. [What the system does](#what-the-system-does)
2. [Who it is for](#who-it-is-for)
3. [What happens each day](#what-happens-each-day)
4. [What is forecast, and how](#what-is-forecast-and-how)
5. [The evidence](#the-evidence)
6. [How models are replaced](#how-models-are-replaced)
7. [Safeguards](#safeguards)
8. [The first version and the audit](#the-first-version-and-the-audit)
9. [What can and cannot be claimed](#what-can-and-cannot-be-claimed)
10. [Open items and known limits](#open-items-and-known-limits)
11. [Where things are](#where-things-are)

---

## What the system does

After each US market close, MarketPulse publishes a risk report for eight markets: the S&P 500, the Nasdaq Composite, gold, silver, crude oil, copper, the US dollar index and the 10-year Treasury yield.

For each market it gives:

- **The size of moves expected** over the next 10 trading days.
- **A range** the 10-day move should stay inside 8 times out of 10.
- **A risk level** (Low, Normal or High) that compares the expected size of moves with what has been usual for that market.

Every forecast is saved before the outcome is known and scored 10 trading days later against two simple baselines. The scores are published in the same report.

It does not forecast direction. Nothing tested here predicted it.

---

## Who it is for

A cautious person who holds US shares or gold and wants to avoid large losses.

The report answers three questions for that person:

1. **Is it rough right now?** The risk level.
2. **How bad could two weeks be?** The lower end of the range.
3. **How much should I hold if I can only stand to lose so much?** A calculator on the page turns a loss limit the person chooses into a share of their money to keep invested.

It does not tell anyone when to buy or sell, and it does not make money. The evidence below shows it reduces the worst falls at the cost of a little growth.

---

## What happens each day

The job is [`.github/workflows/scorecard.yml`](../.github/workflows/scorecard.yml). GitHub's schedule runs late by anything from minutes to most of a day, so the job keeps its own timer. The run that reports on one close starts a run for the next, which GitHub holds for 23 hours 50 minutes without using a machine. That run then waits the last few minutes until the session is final at 21:15 UTC. An hourly schedule stays as a backup and restarts the timer if it is ever lost. Every start first checks whether a US session has closed that the report does not cover yet, and stops within seconds if not. When there is one:

1. **Test.** Twenty-six unit tests check the scoring arithmetic. If one fails, the job stops before it writes anything.
2. **Load prices.** Daily closes from Yahoo Finance, put on the S&P 500's trading calendar. A bar is used only once its session has certainly ended.
3. **Score.** Every saved forecast whose 10 trading days are now over is scored against the prices.
4. **Review models.** If a block of 10 scored days has completed, the replacement rules are applied.
5. **Forecast.** Every method makes today's forecast for every market. The rows are added to the record.
6. **Report.** The daily report and the evidence tables are rebuilt.
7. **Commit.** The record is committed to the repository. The commit time is the proof that the forecast came before the outcome.

The public page at https://marketpulsedashboard.streamlit.app reads only the committed record.

---

## What is forecast, and how

**The target.** The typical daily move over the next 10 trading days, measured as the root of the mean squared daily move. A standard deviation is not used, because ten days that each fall 1% have a standard deviation of zero and that is not a calm fortnight.

**The methods.** Seven run every day on the same data:

| Method | What it does |
|---|---|
| Naive | Assumes the next 10 days will be like the last 10. Every other method has to beat this. |
| Average | Assumes the next 10 days will be like the average of the last five years. |
| Linear model | A regression on recent move sizes and the VIX, refitted every day on earlier data only. |
| NHITS, NBEATSx, PatchTST | Neural networks, each trained once across all eight markets. |
| Blend | Half the linear model, half the average of the three networks. |

**The range.** A method's forecast of move size is turned into a range using how that method's own past forecasts turned out: the 10% and 90% points of actual move divided by forecast, over its last 1,000 scored forecasts for that market. Only forecasts whose 10 days had already ended are used.

**The risk level.** Expected move size divided by the median for that market over the last five years. Below 0.8 is Low, above 1.25 is High.

**How much to hold.** The loss limit the person chose, divided by the lower end of today's range, capped at 100%. The rest is kept in cash. It is reviewed every two weeks.

The full rules are in [scorecard/PROTOCOL.md](../scorecard/PROTOCOL.md). They were fixed on 2026-12-10, before the first live forecast. A change needs a new version number, and past results are never rescored under new rules.

---

## The evidence

All of it is recomputed by the daily job and stored in [outputs/scorecard/](../outputs/scorecard/).

### Accuracy on past data

The seven methods over 1,230 trading days, 2022-01-03 to 2026-11-25. The neural networks used had seen no data after 2021-12-31. Source: `backtest.parquet`.

| Method | Typical miss | Error against naive | Ranges that held |
|---|---|---|---|
| Naive | 37% | 1.00 | 79% |
| Average | 41% | 1.09 | 85% |
| Linear model | 29% | 0.81 | 80% |
| NHITS | 35% | 0.95 | 80% |
| NBEATSx | 38% | 1.02 | 80% |
| PatchTST | 31% | 0.86 | 79% |
| Blend | 29% | 0.82 | 80% |

The linear model has the lowest error, so it supplies the published figures. By market its error is 0.76 to 0.88 of naive's, and its ranges held between 77% and 83% of the time.

This test was computed after the fact. It counts for less than the live record, and the report always labels it.

### What each risk level has meant

The fall exceeded in 1 two-week period out of 10, measured at the lowest close, by the level at the start. Worked out from 2008-01-09 using only what was known on each day, about 4,750 days per market. Source: `level_evidence.csv`.

| Market | After Low | After Normal | After High | Ended higher after High |
|---|---|---|---|---|
| S&P 500 | -2.9% | -4.3% | -6.6% | 61% |
| Nasdaq Composite | -3.5% | -5.5% | -7.8% | 61% |
| Gold | -3.9% | -4.0% | -6.5% | 53% |
| Silver | -7.1% | -7.7% | -11.6% | 55% |
| Crude oil | -7.3% | -9.7% | -15.5% | 54% |
| Copper | -5.7% | -6.4% | -8.9% | 57% |
| US dollar index | -1.5% | -2.0% | -2.8% | 48% |
| 10-year Treasury yield | 0.22 pts | 0.25 pts | 0.35 pts | 53% |

For the yield the figure is the size of move in either direction.

Two things follow. High readings were followed by falls about twice as deep as Low readings. And markets still ended higher more often than lower after a High reading, which is why High is never presented as a reason to sell.

### What the loss-limit rule did

US share fund with dividends, cash earning the Treasury bill rate, 0.05% trading cost, reviewed every 10 trading days, 2008-04-28 to 2026-12-11. Source: `limit_evidence.csv`, produced by [`scorecard/planner.py`](../scorecard/planner.py).

| Choice | Average share invested | Growth per year | Worst fall | Worst two weeks |
|---|---|---|---|---|
| All in cash | 0% | 1.4% | none | none |
| 2% limit | 66% | 6.5% | -16% | -12% |
| 3% limit | 83% | 9.1% | -21% | -12% |
| 5% limit | 95% | 10.7% | -32% | -16% |
| Fully invested | 100% | 11.1% | -51% | -27% |
| Held 83% without adjusting | 83% | 9.6% | -45% | -23% |

The last row is the fair comparison for the 3% limit. Adjusting cut the worst fall from 45% to 21% and cost half a point of growth a year. The rule reduces losses. It does not add return.

The limit is not a guarantee. A two-week loss went past the chosen limit in 4% to 9% of periods, and the worst case was several times the limit.

### The live record

Started 2026-12-10. Nothing is scored until 10 trading days have passed. Because daily 10-day forecasts overlap, a year of record holds about 25 independent periods per market, so the live record needs months before it supports any conclusion.

---

## How models are replaced

Models are not retrained on a calendar.

- Each neural network has a **version in use** and one **retrained version in testing**. The tested version forecasts every day without being used.
- The two are compared only on forecasts made after the tested version was trained.
- Neighbouring days cover nearly the same 10 days, so results are averaged into blocks of 10 forecast days and the blocks are compared.
- The tested version takes over if it has at least 6 blocks and its error is lower at one-sided p below 0.025.
- At 12 blocks without that, it is dropped and a newer one starts.
- The method that supplies the published figures is chosen by the same test.

Every start, promotion, retirement and switch is written to `decisions.csv` with the numbers behind it.

### New designs for the statistical model

Retraining the same model on newer data did not help (see below), so improvement has to come from different designs. That search is automated.

- Once a week, if a testing place is free, a small open AI model is shown a fixed menu of settings and the results of every design tried so far, and asked for up to three new designs.
- A design is screened on past data. If its error is no higher than that of the design in use, it starts forecasting every day beside it. At most two are in testing.
- It is adopted only under the same block test as any other replacement. Otherwise it is dropped after 120 forecast days.
- If the model is unavailable or its answer cannot be used, the next design from a fixed list is taken, and the log says so.

The AI model only chooses from the menu. It cannot run code, change a file or decide an outcome. It runs in a job that can only read the repository, and a second job treats its answer as plain text, reads only menu settings from it, and scores the design itself.

The model is a small open one that runs on the workflow's own machine. GitHub retired its hosted model service in July 2026, so there is no outside AI service, no key and no cost. It starts in about 80 seconds.

In checks before launch, designs from the fixed list were within a few tenths of a percent of the design in use on past data. Most proposals are therefore expected to be dropped, and the page says so.

**Why not just retrain regularly.** A one-off experiment before launch trained each network on data ending in each year from 2017 to 2025 and scored it on the years after. PatchTST trained through 2017 was as accurate on 2026 as PatchTST trained through 2025. For NHITS the gain from a fresher model was smaller than the difference between two trainings on identical data. That experiment was run from scratch scripts and is not part of the repository's record, so it is context and not a published result. The conclusion it points to is that better forecasts here have to come from different model designs, which is what the testing slot is for.

---

## Safeguards

| Risk | What guards against it |
|---|---|
| Using a price from a session still in progress | A bar is trusted only from 21:15 UTC on its date |
| Saving a forecast after the outcome has started | A forecast is recorded only if saved before 13:30 UTC on the next weekday; otherwise the day is counted as missed |
| Rewriting history | The record is append-only and each day is written once |
| A range that borrows from its own future | Range calibration uses only forecasts whose 10 days had finished; covered by a unit test |
| A scoring bug reaching the record | The unit tests run before the job writes anything |
| A change breaking the daily job | The workflow has a rehearsal mode that runs everything into a temporary folder and commits nothing |
| The holding calculation failing | It runs as a separate step that cannot stop the forecasts from being saved |
| The design layer breaking the daily record | It keeps its own files and runs as its own step; a fault in it cannot stop the forecasts |
| An AI model's answer doing something it should not | The model runs in a job that can only read the repository. Its answer is treated as text, only settings on the menu are read from it, and free text is reduced to plain characters before it is stored |

---

## The first version and the audit

**What it was.** From December 2025 to December 2026 MarketPulse forecast market regimes. It fetched 22 macro and market series each day, built 294 features and selected 31, grouped past days into three regimes with a hidden Markov model, forecast each series 10 days ahead with an ensemble of the same three neural architectures, and used a random forest to label each coming day Bull, Bear or Transitional. Neural training ran on a Kaggle GPU, results were stored in BigQuery, and a daily GitHub Actions job ran the whole thing. Its operational history, including the failures found and fixed, is in the [first overview](../first_version/docs/PROJECT_OVERVIEW_first_system.md).

**What the audit found.** In December 2026 the output was compared with what markets had actually done, using the 264 daily forecast files saved up to that point.

1. **The regimes were interest-rate eras.** Every day of 2026 was labelled Bull, including selloffs of 9% and 12%. All of 2013, when the S&P 500 rose 30%, was labelled Bear. Most of the model's inputs were rate and credit series, and percentage changes in near-zero short rates dominated the split.
2. **The accuracy figure measured agreement, not truth.** The 98.4% was how often the classifier reproduced the hidden Markov model's own labels.
3. **The price forecasts matched a no-change forecast.** Over about 35,000 scored forecasts, model error divided by no-change error was 1.00 to 1.04 at every horizon. Four of 18 daily series beat no-change, and only the VIX by a real margin.
4. **The retraining check could not fail.** Its thresholds were absolute error levels that a flat line passes, so the models from January 2026 were never replaced.
5. **Some forecast files were broken.** 55 of the 264 files, from February to April, were mostly zeros.

**What changed.** A feasibility test then asked what can be forecast in these markets. The size of moves over the next 10 days and a calibrated range could be. Direction and the timing of sharp drops could not. The project was rebuilt around the forecastable target, with the record and the scoring designed first.

**What carried over.** The three neural architectures, the daily automation, and the habit of saving every forecast. The networks were retested on the new target and are reported above next to the baselines they have to beat.

**What was switched off.** The first version's daily job and its training jobs were removed on 2026-12-14. Its code, models, saved forecasts and documents are kept in [first_version/](../first_version/) as a record.

---

## What can and cannot be claimed

**Supported by files in this repository:**

- The size of 10-day moves in these eight markets can be forecast better than a naive baseline. The linear model's error was 0.81 of naive's over 1,230 days the networks had not seen.
- The 80% ranges held close to 80% of the time, overall and by market (77% to 83%).
- The risk level separates calm periods from rough ones for most of the eight markets.
- Adjusting a holding to a loss limit cut the worst fall compared with holding the same average share without adjusting. For a 3% limit the fall went from 45% to 21% and cost about half a point of growth a year. For a 2% limit it went from 37% to 16% and cost 1.5 points. For a 5% limit it went from 49% to 32% at no cost.
- Of the methods tested, a linear model beat three neural networks on this target.
- The scoring is designed so that results cannot be improved after the fact: forecasts are committed before outcomes, rows are never rewritten, and missed days stay missed.
- An AI model proposes a new design for the statistical model each week from a fixed menu, and a fixed statistical test decides whether one is adopted.

**Not supported, and not to be claimed:**

- That it predicts whether markets will rise or fall.
- That it says when to buy or sell.
- That following it makes money or beats holding.
- That the neural networks add accuracy. So far they do not.
- That the AI model has improved the forecasts. No design it proposed has been adopted.
- That the live record shows anything yet. It began on 2026-12-10.
- Any figure from the first version as a measure of market-condition accuracy, including the 98.4% classifier accuracy and the average forecast error.
- That the "how much to hold" figure is advice. It is arithmetic on a limit the reader chooses.

---

## Open items and known limits

- **Late starts.** GitHub starts scheduled jobs late. The first two live runs started about 13 hours after their scheduled time and met the deadline with under two hours to spare. On 2026-12-14 no scheduled job started at all for more than 16 hours. The job therefore no longer relies on the schedule: each run starts a timer for the next close (see "What happens each day"). The timer was tested with a one-minute wait; its first full day is 2026-12-15. A missed day would be counted, not hidden.
- **The live record is days old.** Every accuracy figure above comes from the test on past data.
- **US markets only.** All models were trained and tested on US markets and dollar-priced commodities. The holding figures do not apply to other countries' shares.
- **Data source.** Yahoo Finance, with front-month futures. A contract roll can appear as a price move.
- **Risk levels are uneven.** For gold, Low and Normal readings were followed by almost the same falls.
- **The holding rule assumes cash is available** at the Treasury bill rate and that trades cost 0.05%. Tax is left out.
- **The first version is kept in `first_version/` as a record.** It has not been run from that location.
- **The agent's reach is narrow.** It proposes settings for the statistical model only, from a short menu. Proposing designs for the neural networks is not built.
- **No design has been adopted.** The first proposals began testing in December 2026 and cannot be decided before about 60 forecast days have been scored.

---

## Where things are

| What | Where |
|---|---|
| The rules | [`scorecard/PROTOCOL.md`](../scorecard/PROTOCOL.md) |
| Settings (markets, horizon, thresholds) | [`scorecard/config.py`](../scorecard/config.py) |
| Prices, calendar, model inputs, outcomes | [`scorecard/data.py`](../scorecard/data.py) |
| The seven methods | [`scorecard/entrants.py`](../scorecard/entrants.py) |
| Ranges, scores, comparison test, risk levels | [`scorecard/scoring.py`](../scorecard/scoring.py) |
| Model replacement | [`scorecard/lifecycle.py`](../scorecard/lifecycle.py) |
| The statistical model's settings and the menu | [`scorecard/linear.py`](../scorecard/linear.py) |
| Proposing, screening and testing new designs | [`scorecard/designs.py`](../scorecard/designs.py), state in [`outputs/scorecard/DESIGNS.md`](../outputs/scorecard/DESIGNS.md) |
| Asking the AI model | [`scorecard/agent.py`](../scorecard/agent.py), [`.github/workflows/design-agent.yml`](../.github/workflows/design-agent.yml) |
| The daily job | [`scorecard/run_daily.py`](../scorecard/run_daily.py) |
| The daily report | [`scorecard/report.py`](../scorecard/report.py), written to [`outputs/scorecard/SCORECARD.md`](../outputs/scorecard/SCORECARD.md) |
| The loss-limit rule and its history | [`scorecard/planner.py`](../scorecard/planner.py) |
| The record | [`outputs/scorecard/`](../outputs/scorecard/) |
| The page | [`dashboard/app.py`](../dashboard/app.py) |
| Unit tests | [`tests/test_scorecard.py`](../tests/test_scorecard.py) |
| The scheduled job | [`.github/workflows/scorecard.yml`](../.github/workflows/scorecard.yml) |
| Gold alerts | [`scripts/gold_dip_alerts.py`](../scripts/gold_dip_alerts.py), [setup](GOLD_ALERT_SETUP.md) |
| The first version | [first_version/](../first_version/): [overview](../first_version/docs/PROJECT_OVERVIEW_first_system.md), [technical documentation](../first_version/docs/MARKETPULSE_COMPLETE_TECHNICAL_DOCUMENTATION.md), [backtest findings](../first_version/docs/BACKTEST_FINDINGS.md) |
