# Workflow Execution Log

**Started**: 2026-12-09 16:51:53 UTC

---

**[16:51:53]** (0.0min) 📍 **STAGE**: Starting stage: Data Fetching

**[16:52:41]** (0.8min) ℹ️ **INFO**: Starting data fetch (BigQuery: True)

**[16:53:35]** (1.7min) ✅ **SUCCESS**: Data fetch completed (101.7s) - Saved to BigQuery

**[16:53:38]** (1.7min) 📍 **STAGE**: Starting stage: Feature Engineering

**[16:53:38]** (1.7min) ℹ️ **INFO**: Starting feature engineering (BigQuery: True)

**[16:55:48]** (3.9min) ✅ **SUCCESS**: Feature engineering completed (130.4s) - Saved to BigQuery

**[16:55:50]** (4.0min) 📍 **STAGE**: Starting stage: Feature Selection

**[16:55:51]** (4.0min) ℹ️ **INFO**: Starting feature selection (PCA + correlation + mRMR, BigQuery: True)

**[17:01:14]** (9.4min) ✅ **SUCCESS**: Feature selection completed (323.7s) - Selected features saved to BigQuery

**[17:01:17]** (9.4min) 📍 **STAGE**: Starting stage: Regime Clustering (HMM)

**[17:01:17]** (9.4min) ℹ️ **INFO**: Starting HMM clustering (BigQuery: True)

**[17:01:25]** (9.5min) ❌ **ERROR**: HMM clustering FAILED: cannot reindex on an axis with duplicate labels

**[17:01:40]** (9.8min) 📍 **STAGE**: Starting stage: Forecasting

**[17:01:40]** (9.8min) ✅ **SUCCESS**: All forecasting models are fresh - Skipping training

