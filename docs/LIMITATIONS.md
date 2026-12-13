# Limitations

Recorded as we build, phase by phase.

## P0: Foundations and Baseline
- **TPC-H familiarity:** LLMs have seen the TPC-H schema during pretraining. To mitigate this, we include ~20 synthetic business tables (marketing, support, HR, finance, product) and custom business-language questions that do not name tables.
- **Synthetic extra tables:** The 20 non-TPC-H tables are deterministically generated synthetic data, not real production distributions.
- **Small eval set:** ~50 questions total (~35 scored answerable/behavioral questions in dev/holdout). Small differences between runs may be noise; we report exact counts (e.g. `21 of 30`) and run live evals 3 times.
- **Free-tier rate limits:** Live Gemini API calls may be rate-limited; we use a deterministic record/replay cache for repeatable tests and CI.
