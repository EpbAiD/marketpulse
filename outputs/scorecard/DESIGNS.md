# New designs for the statistical model

Updated after the US close of 2026-12-30. Rules: [scorecard/PROTOCOL.md](../../scorecard/PROTOCOL.md).

Once a week, if a testing place is free, a small open AI model is asked to propose a new set of settings for the statistical model. It can only choose from a fixed menu. If it is unavailable or its answer cannot be used, the next design from a fixed list is taken. A proposal that is no better than the design in use on past data is turned down. One that passes forecasts every day beside the design in use, and replaces it only if it is reliably more accurate on forecasts saved in advance.

## In use

The first design, in use since the record began. Uses move sizes over the last 1, 5, 10, 22, 66 days; the VIX.

## In testing

None at the moment.

## Tried before

| Design | Proposed | By | What it does | Error on past data, against the design in use | Outcome |
|---|---|---|---|---|---|
| d009 | 2026-12-24 | AI model (qwen2.5:7b) | Uses move sizes over the last 1, 5, 22, 66, 252 days; the VIX; the 5-day change in the VIX. | 0.0% lower | turned down: no better on past data |
| d008 | 2026-12-24 | AI model (qwen2.5:7b) | Uses move sizes over the last 10, 22, 66, 252 days; the 5-day change in the VIX; how unsettled the other markets are. | 1.3% higher | turned down: no better on past data |
| d007 | 2026-12-24 | AI model (qwen2.5:7b) | Uses move sizes over the last 1, 5, 10, 22, 66, 132 days; how unsettled the other markets are. Weights held back (strength 0.01). | 2.6% higher | turned down: no better on past data |
| d006 | 2026-12-18 | AI model (qwen2.5:7b) | Uses move sizes over the last 1, 5, 10, 22, 66, 132, 252 days; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.01). | 1.4% higher | turned down: no better on past data |
| d005 | 2026-12-18 | AI model (qwen2.5:7b) | Uses move sizes over the last 1, 5, 22, 66 days; how unsettled the other markets are. Fitted on the last 10 years only. | 5.2% higher | turned down: no better on past data |
| d004 | 2026-12-18 | AI model (qwen2.5:7b) | Uses move sizes over the last 1, 10, 22, 66, 252 days; the VIX; how unsettled the other markets are. Weights held back (strength 0.01). | 0.6% higher | turned down: no better on past data |
| d003 | 2026-12-14 | AI model (qwen2.5:7b) | Uses move sizes over the last 1, 5, 22, 252 days; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.01). Fitted on the last 5 years only. | 5.0% higher | turned down: no better on past data |
| d002 | 2026-12-14 | AI model (qwen2.5:7b) | Uses move sizes over the last 1, 22, 66, 252 days; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.1). | 1.9% higher | turned down: no better on past data |
| d001 | 2026-12-14 | AI model (qwen2.5:7b) | Uses move sizes over the last 5, 10, 66, 132 days; the VIX; the 5-day change in the VIX; how unsettled the other markets are. Weights held back (strength 0.01). Fitted on the last 5 years only. | 5.0% higher | turned down: no better on past data |
