# Market risk report

Updated after the US close of 2026-12-31. Rules: [scorecard/PROTOCOL.md](../../scorecard/PROTOCOL.md).

For anyone who wants to avoid large losses. This page says how risky eight markets look over the next 10 trading days and shows how often it has been right. It does not say whether prices will rise or fall, and nothing here is advice to buy or sell.

## Risk right now

| Market | Risk level | Size of moves expected | Likely range for the next 10 trading days |
|---|---|---|---|
| S&P 500 | Normal | 0.9x usual | -2.5% to +3.5% |
| Nasdaq Composite | Normal | 0.9x usual | -3.9% to +5.2% |
| Gold | Normal | 1.2x usual | -4.3% to +6.8% |
| Silver | **High** | 1.3x usual | -9.9% to +13.9% |
| Crude oil | Normal | 1.1x usual | -10.0% to +10.8% |
| Copper | **High** | 1.4x usual | -7.2% to +9.8% |
| US dollar index | Normal | 0.9x usual | -1.4% to +1.5% |
| 10-year Treasury yield | Normal | 0.9x usual | -0.21 pts to +0.24 pts |

- **Low, Normal, High** compares the size of moves expected with what has been usual for that market over the last five years. High is above 1.25 times usual, Low is below 0.8 times.
- **High means larger moves in both directions.** It does not mean prices will fall, so it is not a signal to sell.
- **The range** should contain the actual move 8 times in 10. A range that reaches further on one side reflects how the last few years went, not a view on direction.
- When a market is High, falls of the size shown in the next table have been common. If a fall like that would hurt you, be careful with new money there and avoid decisions made in a hurry.

## What each level has meant

What followed each level since 2008-01-09, judged only on what was known each day (about 4,765 days per market). Each figure is the fall that was exceeded in 1 fortnight out of 10, measured at the lowest close of the 10 days. For the 10-year yield it is the move in either direction.

| Market | After Low | After Normal | After High | Ended higher after a High reading |
|---|---|---|---|---|
| S&P 500 | -2.9% | -4.4% | -6.6% | 61% |
| Nasdaq Composite | -3.5% | -5.6% | -7.8% | 61% |
| Gold | -3.9% | -4.0% | -6.5% | 53% |
| Silver | -7.1% | -7.7% | -11.5% | 55% |
| Crude oil | -7.3% | -9.7% | -15.5% | 54% |
| Copper | -5.7% | -6.4% | -8.9% | 57% |
| US dollar index | -1.5% | -2.0% | -2.8% | 48% |
| 10-year Treasury yield | ±0.22 pts | ±0.25 pts | ±0.35 pts | 53% |

Where the Low and High figures are close, the level has not separated calm from rough periods well for that market.

## Report card

### Live record

Started 2026-12-10. Forecast days recorded: 15. Scored so far: 5. Missed: 0.

| Method | Days scored | Typical miss | Error vs naive | Inside the 80% range |
|---|---|---|---|---|
| Naive (same as the last 10 days) | 5 | 19% | 1.00 | 80% |
| Average (same as the last five years) | 5 | 33% | 1.65 | 70% |
| Simple linear model | 5 | 16% | 0.85 | 85% |
| NHITS (neural) | 5 | 24% | 1.26 | 70% |
| NBEATSx (neural) | 5 | 25% | 1.28 | 65% |
| PatchTST (neural) | 5 | 20% | 1.03 | 78% |
| Blend (simple + neural) | 5 | 18% | 0.97 | 75% |

Typical miss: how far the forecast of the daily move size was from what happened. Error vs naive: below 1.00 means better than assuming the next 10 days look like the last 10.

Method in use: **Simple linear model**, since 2026-12-10.

### Backtest

The same methods run over 2022-01-03 to 2026-11-25. The neural models used here had seen no data after 2021-12-31. This was computed after the fact, so it counts for less than the live record.

| Method | Days scored | Typical miss | Error vs naive | Inside the 80% range |
|---|---|---|---|---|
| Naive (same as the last 10 days) | 1230 | 37% | 1.00 | 79% |
| Average (same as the last five years) | 1230 | 41% | 1.09 | 85% |
| Simple linear model | 1230 | 29% | 0.81 | 80% |
| NHITS (neural) | 1230 | 35% | 0.95 | 80% |
| NBEATSx (neural) | 1230 | 38% | 1.02 | 80% |
| PatchTST (neural) | 1230 | 31% | 0.86 | 79% |
| Blend (simple + neural) | 1230 | 29% | 0.82 | 80% |

By market, for the method in use (Simple linear model):

| Market | Error vs naive | Inside the 80% range |
|---|---|---|
| S&P 500 | 0.76 | 83% |
| Nasdaq Composite | 0.88 | 82% |
| Gold | 0.83 | 78% |
| Silver | 0.82 | 77% |
| Crude oil | 0.83 | 77% |
| Copper | 0.82 | 79% |
| US dollar index | 0.76 | 80% |
| 10-year Treasury yield | 0.79 | 81% |

## Models

Each neural model has a version in use and a retrained version being tested beside it. The tested version takes over only if it is reliably more accurate over at least 60 forecast days. If it has not managed that after 120, it is dropped and a newer one starts.

| Model | In use (trained through) | In testing (trained through) | Days compared | So far |
|---|---|---|---|---|
| NHITS (neural) | 2021-12-31 | 2026-12-10 | 5 | error +0.5% vs the version in use |
| NBEATSx (neural) | 2021-12-31 | 2026-12-10 | 5 | error +12.9% vs the version in use |
| PatchTST (neural) | 2021-12-31 | 2026-12-10 | 5 | error -7.7% vs the version in use |

New designs proposed for the statistical model, and how each is doing, are listed in [DESIGNS.md](DESIGNS.md).

## Warnings

None.

## Decision log

Every change of model or method, with the evidence it rested on.

| Date | Subject | Decision | Evidence |
|---|---|---|---|
| 2026-12-24 | design | reject d009 | proposed by AI model (qwen2.5:7b); on past data its error was 0.0% lower than the design in use; Uses move sizes over the last 1, 5, 22, 66, 252 days; the VIX; the 5-day change in the VIX. |
| 2026-12-24 | design | reject d008 | proposed by AI model (qwen2.5:7b); on past data its error was 1.3% higher than the design in use; Uses move sizes over the last 10, 22, 66, 252 days; the 5-day change in the VIX; how unsettled the other markets are. |
| 2026-12-24 | design | reject d007 | proposed by AI model (qwen2.5:7b); on past data its error was 2.6% higher than the design in use; Uses move sizes over the last 1, 5, 10, 22, 66, 132 days; how unsettled the other markets are. Weights held back (strength 0.01). |
| 2026-12-18 | design | reject d006 | proposed by AI model (qwen2.5:7b); on past data its error was 1.4% higher than the design in use; Uses move sizes over the last 1, 5, 10, 22, 66, 132, 252 days; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.01). |
| 2026-12-18 | design | reject d005 | proposed by AI model (qwen2.5:7b); on past data its error was 5.2% higher than the design in use; Uses move sizes over the last 1, 5, 22, 66 days; how unsettled the other markets are. Fitted on the last 10 years only. |
| 2026-12-18 | design | reject d004 | proposed by AI model (qwen2.5:7b); on past data its error was 0.6% higher than the design in use; Uses move sizes over the last 1, 10, 22, 66, 252 days; the VIX; how unsettled the other markets are. Weights held back (strength 0.01). |
| 2026-12-14 | design | reject d003 | proposed by AI model (qwen2.5:7b); on past data its error was 5.0% higher than the design in use; Uses move sizes over the last 1, 5, 22, 252 days; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.01). Fitted on the last 5 years only. |
| 2026-12-14 | design | reject d002 | proposed by AI model (qwen2.5:7b); on past data its error was 1.9% higher than the design in use; Uses move sizes over the last 1, 22, 66, 252 days; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.1). |
| 2026-12-14 | design | reject d001 | proposed by AI model (qwen2.5:7b); on past data its error was 5.0% higher than the design in use; Uses move sizes over the last 5, 10, 66, 132 days; the VIX; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.01). Fitted on the last 5 years only. |
| 2026-12-14 | protocol | version 2 | adds weekly proposals of new designs for the statistical model, tested beside it under the existing replacement test; no earlier rule changed |
| 2026-12-10 | patchtst | start testing 2026-12-10 | retrained on data through 2026-12-10; runs beside 2021-12-31 |
| 2026-12-10 | nbeatsx | start testing 2026-12-10 | retrained on data through 2026-12-10; runs beside 2021-12-31 |
| 2026-12-10 | nhits | start testing 2026-12-10 | retrained on data through 2026-12-10; runs beside 2021-12-31 |
| 2026-12-10 | patchtst | champion 2021-12-31 | first version; backtest error 0.858 of naive's |
| 2026-12-10 | nbeatsx | champion 2021-12-31 | first version; backtest error 1.015 of naive's |
