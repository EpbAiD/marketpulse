# Scoring protocol, version 2

These are the rules the daily market risk report is run by. Version 1 was fixed on 2026-12-10, before the first live forecast. Version 2, of 2026-12-14, adds the section "New designs for the statistical model" and changes no earlier rule. A change to any rule needs a new version number and an entry in the decision log; past results are never rescored under new rules.

## What is forecast

For each market, on each trading day, at the US close:

1. **Size of moves.** The typical daily move over the next 10 trading days, measured as the root of the mean squared daily move. For prices a move is the percentage change; for the 10-year yield it is the change in the yield itself, in points.
2. **Range.** An interval that the total move over those 10 days should fall inside 80% of the time.

Direction is not forecast. Testing found no method here that predicts it.

## Markets

S&P 500, Nasdaq Composite, gold, silver, crude oil, copper, the US dollar index and the 10-year Treasury yield. Prices come from Yahoo Finance. Futures are the front contract, so a contract roll can show up as a move. A trading day is a day the S&P 500 has a close; a market with no price that day keeps its previous close and the forecast row says so.

## Methods

| Method | What it does |
|---|---|
| Naive | Assumes the next 10 days will be like the last 10. This is the bar every other method has to clear. |
| Average | Assumes the next 10 days will be like the average of the last five years. |
| Simple | A linear model on recent move sizes and the VIX, refitted every day on all earlier data. Its settings can only change through the testing described under "New designs for the statistical model". |
| NHITS, NBEATSx, PatchTST | Neural networks, each trained once across all eight markets. |
| Blend | Half the simple model, half the average of the three neural models. |

Every method sees only data up to the close on the day of the forecast.

## Ranges

A method's range is its forecast of move size, scaled by how its own past forecasts turned out: the 10% and 90% points of (actual 10-day move ÷ forecast) over its last 1,000 scored forecasts for that market, with at least 250 required. Only forecasts whose 10 days had already ended are used.

## Risk level

Each market gets a level each day. It is the published method's expected move size divided by the usual size for that market, where usual is the median typical daily move over the last five years (at least three years of history required).

- **Low:** below 0.8 times usual.
- **Normal:** between 0.8 and 1.25 times usual.
- **High:** above 1.25 times usual.

The level describes how large moves are likely to be. It is not a forecast of direction and not a signal to buy or sell. The report shows what followed each level in the past, worked out using only what was known on each day.

## The record

- The daily job saves every method's forecast to `outputs/scorecard/forecasts.csv` and commits it. The commit time is the proof that the forecast existed before the outcome.
- Rows are only ever added. A day's forecasts are written once.
- A forecast is scored when 10 further trading days have closed, against prices downloaded at that time.
- A forecast is recorded only if it is saved before 13:30 UTC on the next weekday, the earliest the next session can open. If the job does not run in time, that day is counted as missed and never filled in afterwards.
- A price is used only once the session it belongs to has ended (21:15 UTC on its date or later).

## Scores

- **Typical miss.** The average gap between forecast and actual move size, in log terms, shown as a percentage.
- **Error vs naive.** A method's average error divided by naive's on the same forecasts. Below 1.00 is better than naive.
- **Inside the 80% range.** The share of scored ranges that contained the actual move. The target is 80%; clearly more means the ranges are too wide, clearly fewer means too narrow.

The backtest is reported separately from the live record and is always labelled as computed after the fact.

## When a model is replaced

Models are not retrained on a calendar. Each neural model has a version in use and one retrained version in testing, which forecasts every day without being used.

- The two are compared only on forecasts made after the tested version was trained.
- Forecasts from neighbouring days cover nearly the same 10 days, so results are averaged into blocks of 10 forecast days and the blocks are compared.
- The tested version replaces the one in use if it has at least 6 blocks (60 forecast days) and its error is lower at one-sided p < 0.025.
- If it reaches 12 blocks (120 forecast days) without that, it is dropped and a new one, trained on data up to that day, starts testing.
- Checks happen only when a new block completes.

The method that supplies the published range is chosen the same way. It starts as the method with the lowest error in the backtest and changes only when another method beats it on the live record under the same test.

Every start, promotion, retirement and switch is written to `outputs/scorecard/decisions.csv` with the numbers it rested on.

## New designs for the statistical model

The statistical model's settings can change, but only through testing.

- **The menu.** A design is a choice of: which past periods of move size to use (1, 5, 10, 22, 66, 132 or 252 trading days); whether to use the VIX, the 5-day change in the VIX, and how unsettled the other markets are; how strongly the weights are held back (0, 0.01, 0.1 or 1); and whether to fit on all history or only the last 5 or 10 years. Nothing outside the menu can be proposed.
- **Who proposes.** Once a week, if a testing place is free, a small open AI model is given the menu and the results so far and asked for up to three designs, which are screened in turn. It runs on the workflow's own machine. It cannot run code or change a file, and its answer is checked against the menu. If it is unavailable, or its answer is off the menu or repeats an earlier design, the next untried design from a fixed list in the code is used instead. The log says which of the two it was.
- **Screening.** A proposal enters testing only if, over the backtest period, its error is no higher than that of the design in use. One that fails is logged and not tested.
- **Testing.** At most two designs are in testing. Each forecasts every day beside the design in use. Its forecasts are saved to `outputs/scorecard/design_forecasts.csv` under the same rules as the main record: saved before 13:30 UTC on the next weekday, and never rewritten.
- **Decision.** The same test as every other replacement. Results are compared in blocks of 10 forecast days. A design is adopted at 6 or more blocks with its error lower at one-sided p < 0.025, and dropped at 12 blocks.
- **Adoption.** From the next forecast after adoption, the statistical model uses the new design. Its ranges are scaled by that design's own day-by-day history. Any other design in testing is dropped, because it was being compared with a design no longer in use.

The current state is in `outputs/scorecard/DESIGNS.md`.

## Known limits

- Ten-day forecasts made daily overlap. A year of record holds about 25 independent periods per market, so differences between methods take months to confirm.
- With several methods checked repeatedly, about one false switch in ten is to be expected over time. A false switch between two near-equal methods costs little.
- A range that reaches further on one side than the other reflects how the past 1,000 forecasts for that market turned out, which includes any trend over those years. It is not a prediction that the trend continues.
- The first ranges are calibrated on the backtest, where the neural models are older versions than a freshly trained one would be.
- The risk level separates calm from rough periods more clearly for some markets than others. The report shows the figures for each market so the difference is visible.
- Proposed designs are screened on the same past period again and again, so the screen will favour designs that happen to fit those years. It only decides what gets tested. Adoption rests on live forecasts alone.
- The designs on the menu differ little from one another. In checks before launch, designs from the fixed list were within a few tenths of a percent of the design in use on past data, so most are expected to be dropped without being adopted.
- Nothing here is investment advice. The ranges describe how large moves have tended to be, and they will be wrong about 2 times in 10 by design.
