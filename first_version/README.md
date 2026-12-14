# The first version of MarketPulse (retired)

Everything in this folder belongs to the first version of the project: a market-regime forecaster that labelled each coming day Bull, Bear or Transitional. It ran every day from December 2025 until 2026-12-14 and was then switched off.

It is kept as a record of what was built, and so the audit that retired it can be checked. Nothing here runs any more, and nothing outside this folder depends on it.

The current system is described in the [main README](../README.md).

## Why it was retired

In December 2026 its output was compared with what markets had actually done.

- The regimes tracked interest-rate eras, not market conditions. Every day of 2026 was labelled Bull, including selloffs of 9% and 12%.
- The 98.4% accuracy figure was a classifier agreeing with the model's own labels, not with the market.
- The price forecasts were no more accurate than assuming no change.
- The check that should have triggered retraining used thresholds a flat line passes.

The full account is in the [project overview](../docs/PROJECT_OVERVIEW.md#the-first-version-and-the-audit).

## What is here

| Path | What it holds |
|---|---|
| `data_agent/` | Fetching the 22 series, feature engineering and selection, storage backends |
| `clustering_agent/` | Hidden Markov model regime clustering |
| `classification_agent/` | Random forest regime classifier |
| `forecasting_agent/` | Neural forecast ensembles, one per series |
| `orchestrator/` | The LangGraph pipeline and the model-age checker |
| `cloud_run/`, `kaggle/` | GPU training |
| `configs/` | Its settings |
| `scripts/` | Its diagnostics, backtests and BigQuery setup |
| `outputs/` | Its trained models and the 270 daily forecast files it saved |
| `docs/` | Its documentation, including the first project overview and the backtest findings |
| `dashboard_pages/` | Pages of its dashboard |
| `DAILY_PREDICTIONS.md` | Its daily log of regime calls |

## Running it

The folder mirrors the old layout of the repository, so the code expects to be run from inside it. It needs BigQuery credentials and the packages in `requirements_github_actions.txt`. It has not been run from this location.
