# MarketPulse

[![Daily risk report](https://github.com/EpbAiD/marketpulse/actions/workflows/scorecard.yml/badge.svg)](https://github.com/EpbAiD/marketpulse/actions/workflows/scorecard.yml)

A daily market risk report that is scored in public.

After each US market close, MarketPulse says how large the moves in eight markets are likely to be over the next 10 trading days, and gives a range the move should stay inside 8 times out of 10. Every forecast is saved before the outcome is known. Ten trading days later it is scored against what happened, next to two simple baselines, and the result is published whether it is good or bad.

It is for people who want to avoid large losses. It does not predict whether prices will rise or fall, and it does not say when to buy or sell.

- **Live page:** https://marketpulsedashboard.streamlit.app
- **Today's report:** [outputs/scorecard/SCORECARD.md](outputs/scorecard/SCORECARD.md)
- **The rules it is scored by:** [scorecard/PROTOCOL.md](scorecard/PROTOCOL.md)
- **Longer write-up:** [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md)

![The risk page](assets/dashboard.png)

---

## What the report says

It covers the S&P 500, the Nasdaq Composite, gold, silver, crude oil, copper, the US dollar index and the 10-year Treasury yield.

| Part | What it tells you |
|---|---|
| Risk level | Low, Normal or High: the size of moves expected, compared with what has been usual for that market over the last five years |
| Likely range | Where the 10-day move should land 8 times out of 10 |
| How much to hold | You choose the loss you can live with in a bad two weeks. The page works out what share of your money that allows you to keep in US shares, or in US shares and gold |
| What each level has meant | The falls that followed Low, Normal and High readings since 2008 |
| Has it been right? | Every past range drawn against what then happened, misses included |

High risk means larger moves in both directions. After a High reading the S&P 500 still ended the next two weeks higher 61% of the time, so the level is never a signal to sell.

---

## What the evidence supports

Every figure in this section is produced by code in this repository and stored in [outputs/scorecard/](outputs/scorecard/).

### The size of moves can be forecast. Direction cannot.

Seven methods were run over 1,230 trading days from January 2022 to November 2026. The neural networks had seen no data after 2021. Error is shown against the simplest baseline, which assumes the next 10 days will look like the last 10.

| Method | Error against the baseline | Ranges that held (target 80%) |
|---|---|---|
| Baseline: same as the last 10 days | 1.00 | 79% |
| Baseline: five-year average | 1.09 | 85% |
| Linear model on recent move sizes and the VIX | 0.81 | 80% |
| NHITS (neural network) | 0.95 | 80% |
| NBEATSx (neural network) | 1.02 | 80% |
| PatchTST (neural network) | 0.86 | 79% |
| Blend of the linear model and the three networks | 0.82 | 80% |

The linear model supplies the published figures because it had the lowest error. The neural networks do not beat it. They stay in the daily comparison, and one takes over only if it beats the method in use on forecasts saved in advance.

No method tested here predicted direction, so direction is not forecast.

### The risk level separates calm periods from rough ones

The fall that was exceeded in 1 two-week period out of 10, by the level shown at the start of the period. Judged from 2008 using only what was known on each day.

| Market | After Low | After Normal | After High |
|---|---|---|---|
| S&P 500 | -2.9% | -4.3% | -6.6% |
| Nasdaq Composite | -3.5% | -5.5% | -7.8% |
| Gold | -3.9% | -4.0% | -6.5% |
| Crude oil | -7.3% | -9.7% | -15.5% |

The separation is clearer for some markets than others. For gold, Low and Normal are almost the same. The [daily report](outputs/scorecard/SCORECARD.md) shows all eight markets.

### Holding less when risk is high cuts the worst falls. It does not add growth.

The rule: keep invested the share of your money that puts a bad two weeks inside the loss you chose, keep the rest in cash, and review every two weeks. Tested on a US share fund from April 2008 to December 2026, with dividends, trading costs and interest on cash counted and tax left out.

| What the person did | Average share invested | Growth per year | Worst fall | Worst two weeks |
|---|---|---|---|---|
| Kept it all in cash | 0% | 1.4% | none | none |
| Followed a 2% limit | 66% | 6.5% | -16% | -12% |
| Followed a 3% limit | 83% | 9.1% | -21% | -12% |
| Followed a 5% limit | 95% | 10.7% | -32% | -16% |
| Stayed fully invested | 100% | 11.1% | -51% | -27% |

Someone who simply held 83% all the time, without adjusting, grew 9.6% a year but fell 45% at the worst point. So the adjusting is what cuts the falls, and it costs a little growth.

The limit is not a guarantee. The worst two weeks went well past it in every row. Figures are as of 2026-12-11 and are recomputed daily in [limit_evidence.csv](outputs/scorecard/limit_evidence.csv). The page presents this as a calculator for a limit the reader chooses, not as advice.

---

## How it is kept honest

- **Saved before the outcome.** The daily job commits every method's forecast to [forecasts.csv](outputs/scorecard/forecasts.csv). The commit time is the proof that the forecast came first.
- **Never rewritten.** Rows are only added. A day the job misses is counted as missed and is never filled in afterwards.
- **Baselines beside every method.** A method only counts as useful if it beats "the same as the last 10 days".
- **The test on past data is labelled as such** and kept apart from the live record. The live record started on 2026-12-10. A forecast can only be checked after its 10 trading days, and it will take months before the live results mean much.
- **Models are replaced on evidence, not on a calendar.** Each neural network has a version in use and a retrained version forecasting beside it. The retrained one takes over only if it is reliably more accurate over at least 60 forecast days. After 120 days without that it is dropped. The published method is chosen by the same test.
- **New designs are proposed by an AI model and decided by the rules.** Once a week a small open AI model, running on the workflow's own machine, proposes new settings for the statistical model from a fixed menu. A proposal is screened on past data, then forecasts beside the design in use, and is adopted only if it passes the same test as every other replacement. The model cannot change code or decide anything. Progress is in [DESIGNS.md](outputs/scorecard/DESIGNS.md).
- **Every decision is logged** with the numbers it rested on, in [decisions.csv](outputs/scorecard/decisions.csv).
- **The arithmetic is tested before every run.** Twenty-six unit tests, including checks that no input or range uses data from after the forecast day, run first. If one fails, the job stops before it writes anything.

---

## Known limits

- Ten-day forecasts made daily overlap, so a year of record holds only about 25 independent periods per market. Differences between methods take months to confirm.
- It covers US markets and commodities priced in US dollars. The holding figures do not apply to the shares of other countries.
- Prices come from Yahoo Finance. Futures use the front contract, so a contract roll can show up as a move.
- GitHub's own schedule starts jobs hours late, so the daily job keeps its own timer: the run for one close starts a timer for the next, which GitHub holds without using a machine. The hourly schedule is only a backup. A forecast that is still not saved before the next session can open is counted as missed.
- The designs the AI model can choose from differ little from one another, so most proposals are expected to be dropped. No design has been adopted so far.
- Ranges are wrong about 2 times in 10 by design.
- Nothing here is investment advice.

---

## Gold dip alerts

A separate part of the project sends an email when gold falls by set amounts from its 20-day high, with how rare a fall of that size has been. It runs daily and does not depend on the risk report. Setup and the alert tiers are in [docs/GOLD_ALERT_SETUP.md](docs/GOLD_ALERT_SETUP.md).

---

## The first version, and why it was retired

From December 2025 to December 2026 MarketPulse was a market-regime forecaster. It took 22 macro and market series, grouped past days into regimes with a hidden Markov model, forecast each series 10 days ahead with a neural ensemble, and labelled each coming day Bull, Bear or Transitional.

In December 2026 it was checked against what markets had actually done:

- **The regimes tracked interest-rate eras, not market conditions.** Every day of 2026 was labelled Bull, including two selloffs of 9% and 12%. All of 2013, a year the S&P 500 rose 30%, was labelled Bear.
- **The 98.4% accuracy figure measured the wrong thing.** It was how often a classifier agreed with the model's own labels, not how often the labels matched the market.
- **The price forecasts were no better than assuming no change.** Over about 35,000 scored forecasts the error was 1.00 to 1.04 times that of a no-change forecast. Only the VIX forecast beat it by a real margin.
- **The retraining check could not fail.** Its error thresholds were ones a flat line passes, so models trained in January 2026 were never replaced.

The daily job of that version was switched off on 2026-12-14. Its code, models, saved forecasts and documents are kept in [first_version/](first_version/) as a record. The same three neural architectures were carried into the new system and tested again on a target that can be forecast, with the results shown above.

---

## Run it yourself

```bash
# Python 3.11
pip install torch==2.6.0 --index-url https://download.pytorch.org/whl/cpu
pip install -r scorecard/requirements.txt

# The scoring arithmetic
python -m pytest tests/test_scorecard.py -q

# A full daily run into a scratch folder, leaving the real record alone.
# The first run trains the neural networks on CPU and takes about 15 minutes.
SCORECARD_DIR=/tmp/marketpulse_record SCORECARD_ALLOW_LATE=true python -m scorecard.run_daily

# The page, reading the committed record
pip install -r requirements.txt
streamlit run dashboard/app.py
```

---

## Repository layout

```
scorecard/              the daily job: data, methods, scoring, model replacement, report
  PROTOCOL.md           the rules, fixed before the first live forecast
outputs/scorecard/      the record: forecasts, scores, decisions, models, the daily report
outputs/alerts/         what the alert jobs remember between runs
dashboard/app.py        the public page
tests/                  unit tests for the scoring arithmetic
scripts/                gold and precious-metals alerts
.github/workflows/      the daily job, the weekly design agent, the two alert jobs, tests on every push
docs/                   project overview and alert setup
first_version/          the retired regime forecaster, kept as a record
```

---

## Built with

Python 3.11, pandas, NumPy, SciPy, PyTorch and NeuralForecast (NHITS, NBEATSx, PatchTST), Streamlit, Plotly, pytest and GitHub Actions. The design agent uses a small open model (Qwen 2.5, 7B) run with Ollama inside the workflow. Prices from Yahoo Finance.

---

## Author

**Eeshan Bhanap**

This project is for education and research. Nothing in it is investment advice.
