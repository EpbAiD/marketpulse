# Gold weekly close: what the back-test shows

Generated 2026-12-20 06:32 UTC from prices through 2026-12-18 21:00 UTC. Every number here comes from `python -m goldweek.backtest`; this file is rebuilt by `python -m goldweek.report`.

## The question

At a given hour of the trading week, what is the narrowest range that the Friday close of spot gold lands inside 50%, 70%, 80% and 90% of the time, when each range is made only from data available at that hour?

## Short answer

- The ranges hold what they state. For the method in use, across 3,722 week-and-checkpoint forecasts from 2008 to 2026, the actual close was inside the 50 / 70 / 80 / 90% range 51.0 / 70.8 / 80.1 / 89.2% of the time; on 2018 onward, which played no part in choosing the method, 51.8 / 70.5 / 79.9 / 89.0%.
- The ranges are not narrow. Average width of the 70% range since 2018, as a share of the price: 4.0% from Mon's close, 3.3% from Tue's close, 2.7% from Wed's close, 1.9% from Thu's close. The weekly close is hard to predict; most of what can be known is how large the move is likely to be, not where it ends.
- Scaling the range by recent volatility is the one thing that helped. It lowers the score by about 3% against a range built from all past weeks alike, and it fixes that range's main fault: too narrow in turbulent weeks, too wide in calm ones.
- The week's trajectory (momentum, session moves, failed highs and lows, matching to similar past weeks) added nothing measurable on top of volatility, and no method predicted the direction of the remaining move.
- Method in use: **latest price; range scaled by the 14-session average true range** (`atr_14d`).

## Data

| | |
|---|---|
| Instrument | XAU/USD spot gold, USD per troy ounce |
| Provider | Dukascopy Bank SA public data feed (its own bid and ask quotes) |
| Price used | Mid, (bid + ask) / 2 |
| Hourly bars | 143,273, from 2003-05-05 to 2026-12-18; hours without quotes are absent, not filled |
| Trading weeks | 1,233 (Sunday 18:00 to Friday 17:00 New York time) |
| Weekly close | Close of the last hourly bar before the weekly shutdown: normally Friday 17:00 New York (21:00 UTC in summer, 22:00 UTC in winter), and Thursday 17:00 when Friday is a market holiday |
| Median bid-ask spread at the hourly close | 0.39 USD (2026: 0.66) |
| 1-minute bars | Bid side, 2003-05-05 to 2015-08-18 only, reduced to 5-minute moves inside each hour. The feed exists to the present, but it began refusing requests partway through the download, and the download was stopped there |

Spot gold has no single exchange close. Another provider's quote at the same second can differ by some cents, so the close here is Dukascopy's and is defined by the rule above.

Not used, and why:

- COMEX futures (for example Yahoo `GC=F`): a different instrument with its own settlement price.
- Daily history before May 2003: Dukascopy has no hourly files before then, its daily file for 2000 (the one earlier year checked) failed a basic consistency check (lows above the open or close), and the other free source tried (Stooq) answers automated downloads with a browser check. No pre-2003 data is used, so nothing here says how the method would have done in the 1970s to 1990s.
- Volume: the feed's volume is Dukascopy's own quoted size, not market volume.
- Scheduled events (payrolls, inflation, Federal Reserve meetings): no reliable time-stamped history of release times was available for free. A first-Friday-of-the-month flag stands in for payrolls week and is labelled as a stand-in.

| Years | Weeks | Median hourly bars per week | Fewest in a week |
|---|---|---|---|
| 2003-2007 | 243 | 119 | 105 |
| 2008-2012 | 261 | 119 | 101 |
| 2013-2017 | 261 | 116 | 88 |
| 2018-2022 | 261 | 115 | 89 |
| 2023-2026 | 207 | 115 | 89 |

Until 2012 the feed shows a quote in every hour of the week, including the 17:00 New York hour and public holidays; from 2013 it shows the daily one-hour break and holiday closures. Both are used as published.

Weeks used. A week is used at a checkpoint if it ran to a Friday close, traded after the checkpoint and had at least 80% of its hours quoted before it. At the Thursday checkpoint that is 1,133 of 1,173 finished weeks with enough earlier history; the 40 left out are mostly weeks with no Friday session (Good Friday, Christmas, New Year), which are tested separately below. The first 208 eligible weeks are used only to fit and calibrate, so scoring runs from 2008-06-27 to 2026-12-18: 936 weeks at Mon, 933 weeks at Tue, 928 weeks at Wed, 925 weeks at Thu.

## How the test was run

- Four checkpoints: the 17:00 New York close on Monday, Tuesday, Wednesday and Thursday (96, 72, 48 and 24 hours before the weekly close). What is forecast is the move from the price at the checkpoint to the Friday close.
- For each week, each method is fitted, scaled and calibrated on earlier weeks only. Trends, volatility and calibration quantiles are all computed from data before the checkpoint. A test in `tests/test_goldweek.py` changes every price after a checkpoint and confirms the inputs do not move.
- Calibration is conformal: a range is widened by the size of the method's own past misses, measured on forecasts that were themselves made walk-forward.
- The scored weeks are split at 2018-01-01. The method is chosen on the earlier part by a rule written before the results were seen; the later part is reported as it came out.
- Score: the weighted interval score, which charges a range for its width and, more heavily, for every miss. Lower is better. It is shown relative to the last-price baseline at the same checkpoint.

## The method in use, by checkpoint

Coverage is the share of weeks in which the close was inside the range. Width is the average width as a share of the price at the checkpoint.

| Checkpoint | Period | Weeks | 50%: coverage | 50%: width | 70%: coverage | 70%: width | 80%: coverage | 80%: width | 90%: coverage | 90%: width |
|---|---|---|---|---|---|---|---|---|---|---|
| Mon | 2008-2017 | 485 | 52.0% | 3.01% | 71.1% | 4.71% | 79.2% | 5.80% | 88.9% | 7.22% |
| Mon | 2018-2026 | 451 | 55.9% | 2.59% | 72.7% | 4.04% | 81.2% | 5.25% | 88.9% | 6.68% |
| Tue | 2008-2017 | 484 | 47.5% | 2.35% | 68.4% | 3.64% | 81.2% | 4.80% | 89.7% | 6.12% |
| Tue | 2018-2026 | 449 | 53.0% | 2.22% | 71.0% | 3.29% | 80.8% | 4.31% | 88.4% | 5.70% |
| Wed | 2008-2017 | 483 | 51.8% | 1.97% | 74.7% | 3.14% | 81.8% | 3.97% | 89.2% | 5.17% |
| Wed | 2018-2026 | 445 | 49.7% | 1.80% | 70.3% | 2.74% | 79.6% | 3.55% | 89.2% | 4.81% |
| Thu | 2008-2017 | 482 | 49.6% | 1.27% | 70.1% | 2.02% | 79.3% | 2.55% | 90.0% | 3.49% |
| Thu | 2018-2026 | 443 | 48.8% | 1.17% | 67.7% | 1.88% | 78.1% | 2.42% | 89.4% | 3.32% |

With about 450 weeks per row, coverage within roughly 3 to 4 points of its target is what chance alone allows. The weakest cell since 2018 is the 90% range at Tue (88.4%; the chance of a result that low from a correctly calibrated range is 15%).

## Every method, all checkpoints pooled

Score is relative to the last-price baseline (1.000 = same). Selection period is 2008-2017, check period 2018-2026.

| Method | Name | Kind | Score, selection | Score, check | 70% coverage, check | 90% coverage, check | 70% width, check |
|---|---|---|---|---|---|---|---|
| Hourly volatility forecast; calibration weights halve every 5 years | `har_decay` | candidate | 0.966 | 0.972 | 69.4% | 89.3% | 2.88% |
| Hourly volatility forecast; centred on a robust 2-year trend | `har_trend_ts` | candidate | 0.966 | 0.975 | 70.1% | 89.3% | 2.91% |
| Hourly volatility forecast; calibrated on the latest 5 years only | `har_recent5y` | candidate | 0.967 | 0.974 | 68.8% | 89.3% | 2.84% |
| Latest price; range scaled by a volatility forecast built from hourly data | `har` | candidate | 0.968 | 0.972 | 70.5% | 89.3% | 2.94% |
| Latest price; range scaled by the 14-session average true range | `atr_14d` | baseline | 0.971 | 0.987 | 70.5% | 89.0% | 2.99% |
| Hourly volatility forecast; calibrated on past weeks in the same volatility third | `har_regime` | candidate | 0.971 | 0.973 | 69.7% | 89.5% | 2.93% |
| Latest price; range scaled by trailing 20-session hourly volatility | `vol_20d` | baseline | 0.971 | 0.984 | 71.1% | 89.1% | 3.00% |
| Hourly volatility forecast; centred on a 1-year straight-line trend | `har_trend_ols` | candidate | 0.972 | 0.975 | 70.7% | 89.5% | 2.94% |
| Hourly volatility forecast; centred by a ridge regression on the week's trajectory | `har_ridge_centre` | candidate | 0.980 | 0.973 | 69.9% | 89.6% | 2.96% |
| Gradient-boosted quantiles, recent weeks weighted more | `gbm_recency` | candidate | 0.990 | 0.985 | 70.3% | 90.0% | 2.97% |
| Gradient-boosted quantile regression on trajectory features | `gbm_quantile` | candidate | 0.990 | 0.988 | 71.5% | 91.3% | 3.06% |
| Gradient-boosted quantiles on volatility and calendar inputs only | `gbm_no_trajectory` | candidate | 0.991 | 0.985 | 70.0% | 90.9% | 2.98% |
| Path matching with dynamic time warping, same scaling | `path_match_dtw` | candidate | 0.992 | 0.994 | 68.3% | 89.1% | 2.89% |
| Path matching, outcomes scaled by the hourly-data volatility forecast | `path_match_har` | candidate | 0.993 | 0.988 | 69.1% | 89.7% | 2.92% |
| Outcomes of the 60 past weeks whose normalised hourly path is closest | `path_match` | baseline | 0.996 | 1.001 | 70.0% | 89.3% | 3.03% |
| Gradient-boosted quantiles on raw returns, no volatility normalisation | `gbm_raw_returns` | candidate | 0.997 | 0.987 | 72.1% | 91.2% | 3.06% |
| Latest price plus the historical median remaining move | `hist_median` | baseline | 0.999 | 1.002 | 72.7% | 91.2% | 2.99% |
| Latest price plus the historical average remaining move | `hist_mean` | baseline | 0.999 | 1.001 | 72.7% | 91.0% | 3.00% |
| Close equals the latest price; range from all past remaining moves (raw log returns) | `last_price` | baseline | 1.000 | 1.000 | 72.9% | 91.3% | 3.01% |
| Latest price plus a fitted share of the week-to-date move | `momentum` | baseline | 1.003 | 1.002 | 72.8% | 91.1% | 3.00% |
| Penalised linear quantile regression on trajectory features | `lin_quantile` | candidate | 1.037 | 0.983 | 72.0% | 92.1% | 3.10% |

The rule: a candidate replaces the best baseline only if its selection-period score is at least 2% lower and it is ahead in at least 60% of calendar years; candidates within 1% of each other count as tied and the simplest wins. Best baseline: `atr_14d`. Best candidate: `har`, 0.3% lower and ahead in 70% of 10 years. That does not clear the bar, so the baseline `atr_14d` is used.

## What the comparisons say

Scores below are selection / check period.

**Removing the price level.** All methods work on log returns from the checkpoint price, so a week at 1,800 and a week at 3,700 are compared as percentages, and every range is converted back to dollars by multiplying by the checkpoint price.

- Raw log returns, all weeks alike: 1.000 / 1.000.
- Divided by trailing volatility: 20-session hourly volatility 0.971 / 0.984; 14-session average true range 0.971 / 0.987; volatility forecast from hourly data 0.968 / 0.972.
- Centred on a long-term trend instead of the latest price: robust 2-year trend 0.966 / 0.975, 1-year straight line 0.972 / 0.975, against 0.968 / 0.972 with no trend. The trend is too small next to a week's noise to matter.
- The same boosted model on raw returns 0.997 / 0.987 against volatility-normalised returns 0.990 / 0.988.

**Old weeks against recent weeks.**

- All history, equal weight 0.968 / 0.972; latest 5 years only 0.967 / 0.974; weights halving every 5 years 0.966 / 0.972; past weeks from the same volatility third 0.971 / 0.973. Boosted model with recency weights 0.990 / 0.985 against equal 0.990 / 0.988. Nothing is gained by discarding or down-weighting old weeks once moves are expressed relative to volatility.

**The week's trajectory.**

- Boosted model with every trajectory feature 0.990 / 0.988; the same model with volatility and calendar inputs only 0.991 / 0.985.
- Penalised linear quantile regression on the trajectory features 1.037 / 0.983.
- Matching to the 60 most similar past weeks: plain 0.996 / 1.001, with the volatility forecast 0.993 / 0.988, with dynamic time warping 0.992 / 0.994.
- Centre shifted by week-to-date momentum 1.003 / 1.002; by a ridge regression on the trajectory 0.980 / 0.973 against 0.968 / 0.972 unshifted.

**Direction.** The close ended above the checkpoint price in 54.9% of scored forecasts. Share of forecasts whose centre pointed the right way: week-to-date momentum 54.7%; ridge regression on the trajectory 54.6%; boosted model 53.5%; path matching 53.7%. None beats always saying "up" (54.9%).

**Finer data (partial test).** 1-minute bars were obtained only through 2015-08-18, so this is a side test on 1,462 forecasts from 2008-06-27 to 2015-08-07, all inside the selection period, and the 5-minute method did not take part in the selection. Score against the last-price baseline on those weeks: volatility forecast from 5-minute moves 0.966, from hourly bars 0.971, average true range 0.972. 70% coverage: 69.0%, 71.8% and 70.8%. Whether finer data helps after 2015 is untested.

## Different market conditions

All checkpoints pooled, 2008-2026. Conditions are judged from data before each forecast, except the last row, which is picked after the fact.

| Condition | Forecasts | 70% coverage | 90% coverage | 70% width | Last-price baseline: 70% coverage | Baseline 70% width | Score vs baseline |
|---|---|---|---|---|---|---|---|
| high volatility | 1479 | 73.6% | 92.2% | 4.35% | 64.9% | 3.28% | 0.990 |
| low volatility | 2243 | 68.9% | 87.3% | 2.43% | 80.7% | 3.28% | 0.968 |
| rising trend | 2414 | 71.8% | 89.6% | 3.21% | 74.8% | 3.25% | 0.982 |
| falling trend | 1308 | 69.0% | 88.6% | 3.17% | 73.8% | 3.33% | 0.974 |
| correction (10%+ below 1y high) | 1260 | 68.5% | 90.0% | 3.74% | 69.0% | 3.35% | 0.975 |
| largest 10% of weekly moves | 374 | 35.8% | 65.0% | 4.16% | 30.7% | 3.31% | 0.947 |

The method in use removes most of the last-price baseline's fault but not all of it: its 70% range held 73.6% in turbulent weeks and 68.9% in calm ones, so it still runs slightly wide when markets are rough and slightly narrow when they are quiet.

In the weeks with the largest moves the 70% range held 36% of the time and the 90% range 65%. That is what a range is: the weeks it misses are, by definition, the large ones. No method here saw those weeks coming.

## Next week's close

The same question one week further out: from a given hour of this week, what range holds the close of the following week? The method was not chosen again. The one in use for this week's close was applied with a longer time to run (the hours left in this week plus the sessions of the next) and tested walk-forward. A forecast of next week's close is calibrated only on earlier forecasts whose week had already closed when it was made, so the newest one, still open, is never used.

| Made at the close of | Period | Weeks | 50%: coverage | 50%: width | 70%: coverage | 70%: width | 80%: coverage | 80%: width | 90%: coverage | 90%: width |
|---|---|---|---|---|---|---|---|---|---|---|
| Mon | 2008-2026 | 934 | 52.9% | 4.34% | 69.7% | 6.61% | 80.2% | 8.18% | 89.1% | 10.63% |
| Mon | 2018 onward | 450 | 54.7% | 3.97% | 72.0% | 6.28% | 82.2% | 7.79% | 90.0% | 10.18% |
| Tue | 2008-2026 | 931 | 53.8% | 4.24% | 70.5% | 6.18% | 79.1% | 7.56% | 89.3% | 9.93% |
| Tue | 2018 onward | 448 | 56.0% | 3.88% | 70.5% | 5.80% | 79.9% | 7.29% | 91.1% | 9.61% |
| Wed | 2008-2026 | 926 | 50.3% | 3.66% | 71.8% | 5.87% | 79.6% | 7.25% | 88.4% | 9.20% |
| Wed | 2018 onward | 444 | 52.0% | 3.48% | 72.5% | 5.53% | 79.7% | 6.96% | 89.9% | 9.01% |
| Thu | 2008-2026 | 923 | 50.7% | 3.44% | 71.5% | 5.29% | 81.1% | 6.64% | 90.1% | 8.79% |
| Thu | 2018 onward | 442 | 54.8% | 3.31% | 74.2% | 5.01% | 81.7% | 6.30% | 91.0% | 8.42% |
| Fri | 2008-2026 | 939 | 50.7% | 2.98% | 71.6% | 4.73% | 81.0% | 6.02% | 89.8% | 7.96% |
| Fri | 2018 onward | 451 | 53.2% | 2.80% | 72.9% | 4.48% | 81.2% | 5.71% | 89.8% | 7.58% |

- The ranges hold what they state: pooled over the five rows, 51.7 / 71.0 / 80.2 / 89.3% for the 50 / 70 / 80 / 90% ranges across 4,653 forecasts.
- They are wide. A 70% range for a close one full week ahead, made at Friday's close, averaged 4.5% of the price since 2018, and the 90% range 7.6%.
- Volatility scaling matters less at this distance. Score against the plain last-price range: 0.983 over all years and 0.989 since 2018 (20-session volatility: 0.981 and 0.989). The plain range covers more than it states (74.9% for its 70% range) at about the same average width.
- The same slight fault as for this week's close: the 70% range held 75.7% in turbulent stretches and 68.0% in calm ones.
- Direction: the following week's close was above the price at the checkpoint in 54.4% of forecasts, which is gold's drift over these years. Nothing from the current week was tested as a signal for next week.

### Weeks that end on Thursday

When Friday is a market holiday (Good Friday; 25 December or 1 January on a Friday; 24 December on a Friday) the week ends with Thursday's session and that last quote is its close. Until 2012 the feed shows quotes through such Fridays and those weeks are treated as normal; from 2013 it stops on Thursday, which leaves 19 weeks. That is too few to calibrate on, so a Thursday week gets the range of normal weeks at the same number of hours before the close, scaled by its own session range. How that did:

| Forecast | Weeks | Forecasts | Inside 50% | Inside 70% | Inside 80% | Inside 90% |
|---|---|---|---|---|---|---|
| Close of a Thursday week, made Mon to Wed | 19 | 57 | 27 | 39 | 45 | 50 |
| Next week's close, when next week ends on Thursday | 17 | 85 | 41 | 62 | 72 | 77 |
| Next week's close, made from a Thursday week | 19 | 76 | 46 | 59 | 66 | 70 |

The counts are close to what the stated coverage implies, but with this few weeks a real difference from normal weeks could not be seen. Forecasts within one week share most of their outcome, so the number of independent cases is the number of weeks, not the number of forecasts.

## Options-implied volatility

Can the ranges be made narrower without losing coverage by using the options market's own volatility figure for gold? The figure is the Cboe Gold ETF Volatility Index, one closing value per US trading day from Cboe's history file, 2009-09-18 to 2026-12-18. A forecast uses the latest value dated before the day of its data cutoff, so it never needs a value that might not be published yet. Because the figure starts in 2009, its methods are first scored on 2013-10-04; every method below is compared on those same 2,630 forecasts, 842 of them before 2018.

| Method | Name | Score before 2018 | Score 2018 on | 70%: coverage 2018 on | 70%: width | 90%: coverage 2018 on | 90%: width |
|---|---|---|---|---|---|---|---|
| As gvz, using the cutoff day's own implied-volatility close (comparison only) | `gvz_sameday` | 0.956 | 0.966 | 68.3% | 2.79% | 88.5% | 4.73% |
| Latest price; range scaled by options-implied volatility | `gvz` | 0.957 | 0.968 | 68.3% | 2.80% | 88.4% | 4.71% |
| Latest price; range scaled by the average of the session range and implied volatility | `atr_gvz` | 0.961 | 0.973 | 68.6% | 2.86% | 89.3% | 4.93% |
| Hourly volatility forecast with implied volatility as an added input | `har_gvz` | 0.961 | 0.966 | 69.0% | 2.86% | 89.5% | 5.01% |
| Latest price; range scaled by a volatility forecast built from hourly data | `har` | 0.965 | 0.972 | 70.5% | 2.94% | 89.3% | 5.05% |
| Latest price; range scaled by trailing 20-session hourly volatility | `vol_20d` | 0.965 | 0.984 | 71.1% | 3.00% | 89.1% | 5.09% |
| Latest price; range scaled by the 14-session average true range | `atr_14d` | 0.967 | 0.987 | 70.5% | 2.99% | 89.0% | 5.14% |
| Close equals the latest price; range from all past remaining moves (raw log returns) | `last_price` | 1.000 | 1.000 | 72.9% | 3.01% | 91.3% | 5.43% |

The rule is the main one. The best implied-volatility method, `gvz`, scores 1.0% lower than the method in use on the weeks before 2018 and is ahead in 80% of 5 calendar years. The bar is 2%, so `atr_14d` stays in use. Since 2018 its 70% range averaged 2.80% of the price against 2.99%, about 6% narrower, and held 68.3% against 70.5%; its 90% range held 88.4% against 89.0%. Part of the narrowing is paid for in coverage.

Using the cutoff day's own closing value instead of the previous day's changes the score from 0.957 to 0.956 before 2018 and from 0.968 to 0.966 after, so the one-day delay costs almost nothing.

## Fixed bands: the probability for a chosen distance

The ranges answer "how wide for 70%?". The same history answers the reverse: for a set distance either side of the current price, what is the probability that the close lands inside it? The forecast page gives this for 0.5%, 1%, 2% and 3% either side, for this week's and next week's close. It is not a narrower forecast; it is the same one with the width fixed and the probability as the output.

The check is whether stated probabilities came true. Across 33,500 statements (2008 to 2026, the standard checkpoints, four distances, both closes), each made only from earlier data, the stated probability averaged 53.2% and the close landed inside 54.5% of the time; since 2018, 55.1% and 57.1%. By the probability stated:

| Stated | Statements | Average stated | Happened | Happened, 2018 on |
|---|---|---|---|---|
| 0-10% | 764 | 7.8% | 11.4% | 14.8% |
| 10-20% | 4,495 | 15.6% | 18.4% | 19.9% |
| 20-30% | 4,287 | 24.7% | 27.0% | 29.0% |
| 30-40% | 3,708 | 34.9% | 38.6% | 39.2% |
| 40-50% | 3,002 | 44.7% | 48.1% | 49.3% |
| 50-60% | 3,080 | 54.9% | 57.6% | 56.9% |
| 60-70% | 2,816 | 65.1% | 67.8% | 67.9% |
| 70-80% | 3,283 | 75.1% | 74.3% | 75.6% |
| 80-90% | 3,264 | 85.0% | 83.0% | 82.3% |
| 90-100% | 4,801 | 95.7% | 93.5% | 94.0% |

The largest gap in any bracket is 3.7 points. Low probabilities run a little low and high ones a little high, the same slight fault as in the ranges: too wide in rough markets, too narrow in calm ones. Statements from the same week overlap, so these counts overstate the number of independent cases.

## A public prediction market on the same close

Kalshi, a US prediction market, lists contracts each week on whether gold will be above a given price at 17:00 New York on Friday, at prices 20 dollars apart. A contract's price is the market's probability of that outcome, so the set of prices at one moment gives the market's own 50 / 70 / 80 / 90% ranges for the close. They are read here at the same moments as our checkpoints, from the middle of the best bid and offer, and scored the same way as ours. The market's closing value and ours differ by 0.01% at the median and 0.06% at most, so both forecast the same number.

40 finished weeks have prices, 2026-03-13 to 2026-12-18, and 37 of them settle at the Friday 17:00 close. Of the 144 checkpoint forecasts in those weeks, 122 had enough contracts quoted within 0.20 of each other to read all four ranges (33 weeks). Ours are the walk-forward forecasts of the method in use for the same weeks and checkpoints.

|  | 50%: coverage | 50%: width | 70%: coverage | 70%: width | 80%: coverage | 80%: width | 90%: coverage | 90%: width | Score | Centre error |
|---|---|---|---|---|---|---|---|---|---|---|
| Prediction market | 49.2% | 2.75% | 62.3% | 4.24% | 66.4% | 5.33% | 82.0% | 7.32% | 1.149 | 2.01% |
| Method in use | 48.4% | 3.02% | 62.3% | 4.69% | 74.6% | 6.09% | 86.1% | 8.14% | 1.163 | 1.98% |

The market's 70% range is about 10% narrower than ours and held equally often. Its 80% and 90% ranges held less often than ours. On the score, which charges for width and for misses, the market is 1.2% better over all forecasts, and it scored better in 24 of 33 weeks. Split at the median of each week's largest move, the market leads in the quieter half (0.572 against 0.641) and ours leads slightly in the rougher half (1.636 against 1.672): the market gains a little in most weeks and gives it back in the few weeks with large moves. The middle of the market's range missed the close by 2.01% on average, the latest price by 1.98%, so the market showed no better sense of direction than no change.

This is 33 weeks from one year, and both sides held their ranges less often than stated in it. It is enough to say the two are close and that the market is the narrower of the two in ordinary weeks; it is not enough to rank them. The market's prices are not used in the forecast.

## Second round: scheduled events, stock-market volatility and a model for the size of the move

Three ideas, named before any was run. First, gold moves more around the US jobs report, the US inflation report and Fed decisions, which are scheduled long in advance; the number of each that falls between the data cutoff and the close becomes an input. The dates are the publishers' own (798 dates, 2003 to 2027); unscheduled Fed meetings are left out. Second, the stock market's implied volatility (Cboe VIX), used with a one-day delay. Third, a boosted model trained to predict the size of the remaining move, not its direction, from all of these. Same walk-forward test, same 3,722 forecasts and same rule as the main run. The hourly volatility forecast from the first round is shown for reference.

| Method | Name | Better than the method in use, before 2018 | Years ahead, before 2018 | Better, 2018 on | Years ahead, 2018 on | 70%: coverage 2018 on | 70%: width 2018 on |
|---|---|---|---|---|---|---|---|
| Boosted model trained on the size of the remaining move: volatility, events, stock-market volatility | `gbm_size` | 0.6% | 7 of 10 | 1.5% | 8 of 9 | 70.6% | 2.95% |
| Hourly volatility forecast with scheduled events and stock-market implied volatility | `har_events_vix` | 0.6% | 7 of 10 | 1.6% | 9 of 9 | 70.2% | 2.92% |
| Hourly volatility forecast with the scheduled events still to come as added inputs | `har_events` | 0.5% | 7 of 10 | 1.6% | 9 of 9 | 70.1% | 2.93% |
| Hourly volatility forecast with stock-market implied volatility as an added input | `har_vix` | 0.4% | 7 of 10 | 1.6% | 8 of 9 | 70.4% | 2.92% |
| Session range, adjusted for the scheduled events still to come | `atr_events` | 0.4% | 7 of 10 | 0.8% | 8 of 9 | 70.6% | 2.95% |
| Latest price; range scaled by a volatility forecast built from hourly data | `har` | 0.3% | 7 of 10 | 1.5% | 9 of 9 | 70.5% | 2.94% |
| Latest price; range scaled by the 14-session average true range (in use) | `atr_14d` |  |  |  |  | 70.5% | 2.99% |

Under the rule the candidate is `atr_events`, the simplest of those within 1% of the best: 0.4% better than `atr_14d` before 2018 and ahead in 70% of 10 years. The bar is 2%, so `atr_14d` stays in use. No candidate reaches the bar before 2018. From 2018 on, the candidates built on the hourly volatility forecast are about 1.5% better and ahead in almost every year, but those years are the check, not the choice.

The events do matter. Measured over all weeks, a jobs report still to come goes with a remaining move 24% larger at the Thursday checkpoint and 8% larger at Monday; a Fed decision with 12% at Monday and 17% at Tuesday; an inflation report with 4% at Monday. The score still gains little, because a range that is 10 to 20% too wide or too narrow in one week costs little. Scaling by volatility at all is worth about 3% over one fixed width (the last-price baseline), and each refinement of it is worth a fraction of that.

The same methods on the 122 forecasts shared with the prediction market (33 weeks in 2026). A score against the market below 1 would mean better than the market:

|  | Score | Score against the market | 70%: coverage | 70%: width | 90%: coverage | Weeks ahead of the market |
|---|---|---|---|---|---|---|
| Prediction market | 1.149 | 1.000 | 62.3% | 4.24% | 82.0% |  |
| `har` | 1.149 | 1.000 | 63.9% | 4.38% | 84.4% | 14 of 33 |
| `har_vix` | 1.150 | 1.001 | 62.3% | 4.27% | 83.6% | 16 of 33 |
| `har_events` | 1.156 | 1.006 | 62.3% | 4.39% | 82.8% | 16 of 33 |
| `har_events_vix` | 1.156 | 1.006 | 62.3% | 4.28% | 82.8% | 16 of 33 |
| `gbm_size` | 1.158 | 1.008 | 63.1% | 4.28% | 82.8% | 16 of 33 |
| `atr_14d` | 1.163 | 1.012 | 62.3% | 4.69% | 86.1% | 9 of 33 |
| `atr_events` | 1.163 | 1.012 | 62.3% | 4.31% | 82.8% | 17 of 33 |

The best of this round on these weeks, `har`, scores 1.000 against the market: level with it, not ahead. None of these methods beats the market here, and 33 weeks could not show it if one did.

What this round shows: the market's lead over the method in use is matched by methods already in hand, and nothing in this round goes beyond it. The clean way to choose between them is forward: record each method's ranges and the market's every week, and compare on weeks none of them has seen.

## Third round: many markets, new ways to describe the data, and two methods from other fields

Gold alone gives about 1,100 finished weeks, too few for a flexible model to learn from, whatever its inputs. This round changes what the model is shown and how the outcome is described. Six ideas, named before any was run:

1. **Many markets instead of one.** The same free feed carries currencies, silver, oil, copper, gas and share indices. A model is trained on 54 markets at once (199,049 week-and-checkpoint rows, 43 times gold's own), with every input a ratio so that markets of different volatility are comparable, and is then tested on gold alone. A second version is tuned on gold's own weeks with a very small extra model. A forecast for a gold week uses only weeks, in any market, that ended before it.
2. **The outcome as a ladder of yes/no questions.** One classifier answers "will the move, in units of its usual size, end above k?" for 13 values of k. The answers form a whole distribution, so the range may be lopsided or heavy-tailed in one week and not in another, and its middle may sit away from the latest price.
3. **The week's path as a signature.** A fixed-length summary of a path that keeps the order in which moves happened, used in handwriting recognition. The path has three channels: time, the market's own price, and the dollar against seven major currencies, so it records which of the two moved first.
4. **The state of the other markets.** How unsettled the other markets are that week, compared with their own usual, as added inputs.
5. **Aftershocks, from seismology.** An hour whose move is over three times the usual hourly move is a shock. Each shock raises the chance of more for a while, fading fast at first and then slowly, as after an earthquake. The model gives the number of shocks to expect before the close.
6. **A pretrained general model.** `amazon/chronos-bolt-small`, an open model trained by its makers on series from other fields, used as published with no training on gold. It reads the last 512 prices before the checkpoint.

Same walk-forward test, same 3,722 forecasts and same rule. Every method's ranges are calibrated on gold's own past misses, as before.

| Method | Name | Better than the method in use, before 2018 | Years ahead, before 2018 | Better, 2018 on | Years ahead, 2018 on | 70%: coverage 2018 on | 70%: width 2018 on |
|---|---|---|---|---|---|---|---|
| Boosted model for the size of the move, trained on all markets | `pool_size` | 0.8% | 8 of 10 | 2.0% | 8 of 9 | 70.0% | 2.96% |
| The same, then tuned on gold's own weeks | `pool_size_tuned` | 0.8% | 7 of 10 | 2.0% | 9 of 9 | 70.2% | 2.96% |
| Size model trained on all markets, with the path signature (own price and the dollar) as added inputs | `pool_size_sig` | 0.8% | 7 of 10 | 1.9% | 9 of 9 | 70.2% | 2.95% |
| Size model trained on all markets, with the state of the other markets that week as added inputs | `pool_size_world` | 0.6% | 7 of 10 | 2.0% | 8 of 9 | 70.1% | 2.95% |
| Calm-hour variance plus the shocks expected before the close, from a model of shocks and aftershocks | `aftershock` | 0.5% | 7 of 10 | 1.2% | 8 of 9 | 70.5% | 2.96% |
| Hourly volatility forecast with the expected shock rate as an added input | `har_aftershock` | 0.3% | 7 of 10 | 1.5% | 9 of 9 | 70.7% | 2.96% |
| Session range adjusted by the expected shock rate | `atr_aftershock` | 0.1% | 5 of 10 | 0.8% | 8 of 9 | 70.7% | 2.95% |
| Ladder trained on all markets, with the path signature (own price and the dollar) as added inputs | `pool_ladder_sig` | -1.2% | 3 of 10 | 0.7% | 6 of 9 | 71.2% | 3.04% |
| Ladder of yes/no questions (a whole distribution), trained on all markets | `pool_ladder` | -1.2% | 3 of 10 | 0.6% | 6 of 9 | 70.4% | 3.01% |
| Latest price as the centre, width from the pretrained model | `pretrained_width` | -1.5% | 1 of 10 | 0.3% | 6 of 9 | 71.6% | 3.09% |
| The same, then tuned on gold's own weeks | `pool_ladder_tuned` | -1.6% | 4 of 10 | 0.5% | 5 of 9 | 70.2% | 3.03% |
| Quantiles from a general pretrained model (Chronos-Bolt small), used as published | `pretrained` | -4.1% | 1 of 10 | -2.6% | 1 of 9 | 71.6% | 3.22% |
| Latest price; range scaled by the 14-session average true range (in use) | `atr_14d` |  |  |  |  | 70.5% | 2.99% |

Under the rule the candidate is `pool_size`: 0.8% better than `atr_14d` before 2018 and ahead in 80% of 10 years. The bar is 2%, so `atr_14d` stays in use. It is the largest gain of any method tested so far, and from 2018 on it reaches 2.0%, but those years are the check, not the choice, and they have now been looked at in three rounds.

What each idea showed:

- **Many markets: a real but small gain.** The pooled size model is 0.8% better before 2018 and 2.0% better from 2018 on. The same kind of model trained on gold alone (second round) reached 0.6% and 1.5%. Tuning on gold afterwards changed nothing: what the model learns about the size of a remaining move is common to markets, and gold's own weeks add no correction to it.
- **What that model relies on.** Its largest inputs in the latest fit are all volatility measured over a recent stretch, set against the 20-session norm: the last 5 sessions (26%), the latest session (14%), the last 60 sessions (7%), the 20-session level itself (5%), the week so far (5%), each with its share of what the model gains from its inputs. Scheduled events and stock-market volatility follow. No input describing the shape or direction of the week's path is among the first ten.
- **The ladder: no gain.** It is 1.2% worse before 2018 and 0.6% better after. Its middle pointed the right way in 50.9% of 3,722 forecasts, and its error as a point forecast was 1.235% of the price against 1.228% for the latest price. Gold closed higher than the checkpoint price in 54.9% of cases. With 43 times the data and a free shape, the model still found no direction and no lopsidedness worth having.
- **The signature and the other markets' state: no gain.** Added to the size model they give 0.8% and 0.6% before 2018, against 0.8% without them. The order of gold's and the dollar's moves within the week carries nothing more about the close.
- **Aftershocks: real clustering, little new information.** 1.8% of hours are shocks; the fit attributes 35% of them to earlier shocks, with 33% of a shock's effect still to come after a day and 15% after a week. The range built from that alone is 0.5% better before 2018 and 1.2% after, about the same as the hourly volatility forecast: recent volatility already carries the aftershock effect. When the expected shock rate was in its top fifth, the remaining move differed from what the session range implied by -2% to +6%, depending on the checkpoint.
- **The pretrained model: worse.** Used whole it is 4.1% worse before 2018 and 2.6% worse after; taking only its width, 1.5% worse and 0.3% better. On the 414 forecasts made after its weights were fixed, its score is 1.033 times that of the method in use. A general sense of how series behave does not replace a volatility measure made for this market.

Large moves stay the weak point of every method. On the tenth of forecasts after which gold moved most (374 forecasts), the 90% range of the method in use held 38% of the time, the aftershock model's 38% and the pretrained model's 46%. None of them sees those weeks coming.

Against the prediction market, on the 122 shared forecasts (33 weeks in 2026). Below 1 is better than the market. The last column redraws the weeks at random 4,000 times: the range the score falls in nine times in ten, and how often the method comes out ahead.

|  | Score against the market | 70%: coverage | 70%: width | Weeks ahead of the market | If the weeks are redrawn |
|---|---|---|---|---|---|
| Prediction market | 1.000 | 62.3% | 4.24% |  |  |
| `pool_size_sig` | 0.988 | 64.8% | 4.53% | 16 of 33 | 0.96 to 1.03, ahead in 60% |
| `pool_size_tuned` | 0.990 | 64.8% | 4.51% | 15 of 33 | 0.96 to 1.03, ahead in 56% |
| `pool_size` | 0.992 | 64.8% | 4.54% | 15 of 33 | 0.96 to 1.04, ahead in 53% |
| `pool_ladder` | 0.993 | 63.9% | 4.60% | 12 of 33 | 0.97 to 1.03, ahead in 55% |
| `pool_ladder_sig` | 0.995 | 63.9% | 4.67% | 8 of 33 | 0.97 to 1.03, ahead in 52% |
| `aftershock` | 0.999 | 68.0% | 4.82% | 9 of 33 | 0.96 to 1.05, ahead in 42% |
| `pool_size_world` | 0.999 | 64.8% | 4.56% | 13 of 33 | 0.96 to 1.05, ahead in 40% |
| `har_aftershock` | 1.000 | 63.9% | 4.40% | 13 of 33 | 0.96 to 1.05, ahead in 40% |
| `atr_14d` | 1.012 | 62.3% | 4.69% | 9 of 33 | 0.97 to 1.06, ahead in 26% |
| `atr_aftershock` | 1.013 | 61.5% | 4.26% | 16 of 33 | 0.98 to 1.06, ahead in 24% |
| `pool_ladder_tuned` | 1.018 | 63.9% | 4.66% | 10 of 33 | 0.98 to 1.06, ahead in 16% |
| `pretrained_width` | 1.028 | 63.9% | 4.36% | 12 of 33 | 1.00 to 1.07, ahead in 8% |
| `pretrained` | 1.064 | 63.1% | 4.54% | 10 of 33 | 1.02 to 1.13, ahead in 1% |

The many-market models are the first of ours to score below the market: `pool_size` at 0.992, ahead in 15 of 33 weeks. Redrawing the weeks puts that score anywhere from 0.96 to 1.04, ahead in 53% of draws. That is level with the market, not a lead that can be claimed.

A blend with the market, the plain average of the two ranges bound by bound, with nothing fitted. Scores are against the market alone. Here every range, the market's included, is scored against our closing price, so the figures differ slightly from the table above:

| Blended with the market | Alone | Blend | Blend: 70% coverage | Blend: 70% width | Weeks the blend is ahead of the market | If the weeks are redrawn |
|---|---|---|---|---|---|---|
| `atr_14d` | 1.010 | 1.002 | 62.3% | 4.48% | 10 of 33 | 0.98 to 1.03, ahead in 37% |
| `har` | 0.999 | 0.996 | 63.1% | 4.32% | 15 of 33 | 0.98 to 1.02, ahead in 52% |
| `pool_size` | 0.990 | 0.991 | 62.3% | 4.40% | 16 of 33 | 0.97 to 1.01, ahead in 69% |
| `pool_ladder` | 0.992 | 0.993 | 62.3% | 4.43% | 14 of 33 | 0.98 to 1.01, ahead in 71% |
| `aftershock` | 0.997 | 0.995 | 62.3% | 4.56% | 9 of 33 | 0.98 to 1.02, ahead in 55% |

Blending gains almost nothing. A blend beats its members when their misses fall in different weeks; ours and the market's sit around the same price and miss in the same weeks.

What this round shows. Changing how the data is described did not uncover new information: the ladder, the signature, the other markets' state, the aftershock count and the pretrained model all end where a good volatility measure already was. Giving the model far more examples did help, by about 1 to 2% of the score, and brought the range level with the prediction market. The width of the range is set by how much gold moves, and in three rounds nothing has measured that more than a percent or two better than recent volatility does.

## Fourth round: what happens to the close after an incident

News moves the price within minutes, so by the time of a forecast the price already holds it. This round asks what is left: once an incident has happened, how far does the week's close end from the price just after it, and does the first reaction carry on? The earlier rounds gave the methods the events still to come; this one gives them the events already released.

The measurement, 2004 to 2026. For each incident, the gap from the price at the end of its hour to that week's close, as a share of the price. A sudden large move is an hour that moved more than 3 times the usual hourly amount with no scheduled release in it. Ordinary hours are hours at the same time of the week with neither:

| Incident | Cases | Trading hours left (median) | Half the time within | 9 in 10 within | Ordinary hours, 9 in 10 within | Wider than ordinary | First reaction carried on | Undone by the close |
|---|---|---|---|---|---|---|---|---|
| US jobs report | 268 | 8 | 0.45% | 1.32% | 1.19% | 12% | 50.6% | 26.6% |
| US inflation report | 273 | 54 | 0.78% | 2.71% | 2.54% | 5% | 48.7% | 39.9% |
| Fed decision | 182 | 48 | 1.08% | 3.38% | 2.57% | 28% | 55.5% | 30.8% |
| Sudden large move, no scheduled release | 2,371 | 52 | 0.88% | 3.22% | 2.65% | 22% | 50.2% | 27.1% |

"Wider than ordinary" compares the gaps after each is divided by the usual hourly move at the time, measured before the incident. Before and from 2015: US jobs report 13% and 10%; US inflation report 7% and 2%; Fed decision 34% and 24%; Sudden large move, no scheduled release 13% and 30%. "Undone by the close" is the share of cases in which the close ended on the other side of the price that stood before the incident.

So the gap to the close is wider after an incident, not narrower, most of all after a Fed decision. The first reaction says nothing about direction: it carried on to the close about half the time for every kind. The Fed figure rests on 182 decisions and is within what chance gives.

The test. Five methods were given the events already released in the week, under the same rule as before. An input is used only once it has been seen in 20 earlier weeks. Each is set against the same method without the new inputs:

| Method | Set against | Added before 2018 | Added 2018 on | Against the method in use, before 2018 | Against the method in use, 2018 on |
|---|---|---|---|---|---|
| Session range, adjusted for the scheduled events already released this week | `atr_14d` | 0.16% | 0.72% | 0.16% | 0.72% |
| Session range, adjusted for scheduled events both still to come and already released | `atr_14d` | 0.30% | 0.84% | 0.30% | 0.84% |
| Hourly volatility forecast with the events already released this week as added inputs | `har` | -0.00% | 0.00% | 0.33% | 1.54% |
| Hourly volatility forecast with events both still to come and already released | `har` | 0.11% | 0.07% | 0.44% | 1.60% |
| Size model trained on all markets, with the events already released this week as added inputs | `pool_size` | 0.08% | -0.07% | 0.91% | 1.98% |

Rule outcome: the best candidate is `atr_after`, 0.16% better before 2018 against a bar of 2%, ahead in 50% of years. The method in use stays `atr_14d`.

Forecasts made after a Fed decision in the same week (Tue 11, Wed 143, Thu 148), against all other forecasts:

| Method | Forecasts after | 70% range held, after | 90% range held, after | 70% range held, other | 90% range held, other | 70% held after, 2018 on |
|---|---|---|---|---|---|---|
| `atr_14d` | 302 | 65.2% | 85.4% | 71.3% | 89.6% | 60.4% of 139 |
| `atr_after` | 302 | 69.9% | 85.8% | 71.6% | 90.1% | 63.3% of 139 |
| `har` | 302 | 68.5% | 88.1% | 71.7% | 90.0% | 64.0% of 139 |
| `har_after` | 302 | 69.9% | 88.4% | 71.7% | 89.9% | 64.7% of 139 |
| `pool_size` | 302 | 68.5% | 87.4% | 70.8% | 89.9% | 64.0% of 139 |
| `pool_size_after` | 302 | 69.9% | 88.4% | 70.7% | 89.7% | 65.5% of 139 |

What this round shows. The method in use is too narrow after a Fed decision: its 70% range held 65.2% of 302 such forecasts against 71.3% of the others. Given the session range, the remaining move was larger by 17% at the Tue checkpoint (28 weeks), 11% at the Wed checkpoint (172 weeks), 4% at the Thu checkpoint (180 weeks). Telling the method that a decision has been released brings its 70% range back to 69.9% over the whole history, though not its 90% range (85.8%). Such forecasts are about 8% of all forecasts, so the score moves by under 1%. The hourly volatility forecast and the many-market model gain nothing from the new inputs, most likely because the latest session's volatility already tells them. From 2018 on, every method's 70% range held 60 to 66% of the forecasts made after a decision; two forecasts come from each such week, so this rests on about 70 weeks and is not firm. Inflation reports leave no measurable trace by the checkpoints, and a jobs report almost always comes on Friday, after the last checkpoint.

## The final day before a close

Forecasts made in the final hours were too narrow. Calibrated on all past weeks, the 70% range made one to three hours before the close held 61 to 67% of the time. Calibrated on the latest two years only, it holds about as stated, at no cost on the score. The table shows how often the 70% range held:

| Hours before the close | All history, before 2018 | All history, 2018 on | Two years, before 2018 | Two years, 2018 on | Score 2018 on: all history | Score 2018 on: two years |
|---|---|---|---|---|---|---|
| 1 | 67.0% | 63.3% | 70.6% | 69.3% | 0.056 | 0.056 |
| 2 | 61.8% | 63.7% | 70.4% | 71.4% | 0.082 | 0.082 |
| 3 | 61.0% | 63.6% | 68.9% | 72.1% | 0.101 | 0.102 |
| 6 | 72.6% | 67.3% | 71.8% | 73.1% | 0.210 | 0.211 |
| 12 | 72.0% | 72.9% | 69.6% | 73.1% | 0.407 | 0.408 |

A forecast made with fewer than 24 hours left now uses the two-year calibration (`atr_recent2y`). The Monday to Thursday checkpoint forecasts are unchanged. A five-year window repaired only part of the shortfall. Why the full history falls short in the final hours was not investigated.

## Limits

- The ranges are wide. This is a measured property of gold's weekly close, not a setting that can be tightened without losing coverage.
- Coverage is an average over many weeks. It is not a promise for any one week, and misses cluster in turbulent stretches.
- One provider's quotes, from 2003. Weeks without a normal Friday session (40 of 1,173) are outside the main test; the few that end on Thursday are checked separately and too few to calibrate on.
- The next-week ranges use the method chosen for this week's close. No other method was tried for that distance beyond the two shown, so a better one may exist.
- The selection rule's thresholds (2%, 60%, 1%) were set by judgement before the run. A different threshold could pick a different, near-identical method.
- The years from 2018 have now been looked at in four rounds of candidates. They are no longer an untouched check for a method chosen from here on; the live record is.
- The many-market models are a back-test only. The other markets' prices are read for completed months, the dollar pairs to the latest day, and nothing in the weekly job fetches them yet.
- The pretrained model's weights date from November 2024. Whether gold prices were among its makers' training series for earlier weeks was not checked; it scored worse than the method in use in both periods, so the question does not change the result.
- Generalised additive models and random forests were not run. Given that linear, boosted and matching methods found nothing in the trajectory, they were not expected to change the result; that is an expectation, not a test.
- The back-test is computed after the fact. The live record in `ledger.csv` starts in December 2026 and means little until it holds a few dozen scored weeks.

## Files

| File | What it holds |
|---|---|
| `backtest_ledger.csv` | Every walk-forward forecast of the method in use: checkpoint, data cutoff, four ranges in USD, actual close, inside or not |
| `backtest_summary.csv` | Coverage, widths and scores for every method, checkpoint, period and condition |
| `selection.json` | The selection rule, every method's score, the method chosen and the one in use |
| `implied_test.json` | The implied-volatility test: scores, coverage, widths and the rule's outcome |
| `band_test.json` | Fixed-band probabilities: stated against what happened |
| `round2_test.json` | The second round of candidates: scores, coverage, the rule's outcome and the measured effect of each event |
| `pooled_test.json` | Third round, many-market models: markets and rows used, scores, the rule's outcome, the direction check and the largest inputs |
| `outside_test.json` | Third round, aftershock and pretrained models: the fitted aftershock numbers, scores, large-move coverage |
| `after_test.json` | Fourth round: the gap from an incident to the close, the test of the released-events inputs, and coverage after each kind of event |
| `near_close_test.json` | The final hours before a close: coverage with all history and with the latest two years |
| `market_test.json`, `market_compare.csv` | The prediction-market comparison: both sides' ranges, closes and scores |
| `next_week.json`, `next_week_summary.csv` | Coverage, widths and scores of the next-week ranges, and the results for weeks that end on Thursday |
| `next_week_ledger.csv` | Every walk-forward next-week forecast of the method in use, with the actual close |
| `ledger.csv` | Live forecasts for this week's and next week's close, appended once, never edited |
| `ledger_scores.csv` | Outcomes of live forecasts, written after each week closes |
| `LATEST.md` | The current forecast for this week's and next week's close |
