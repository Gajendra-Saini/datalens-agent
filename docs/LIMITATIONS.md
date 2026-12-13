# Limitations

Recorded as we build, phase by phase.

## P0: Foundations and Baseline
- **TPC-H familiarity:** LLMs have seen the TPC-H schema during pretraining. To mitigate this, we include ~20 synthetic business tables (marketing, support, HR, finance, product) and custom business-language questions that do not name tables.
- **Synthetic extra tables:** The 20 non-TPC-H tables are deterministically generated synthetic data, not real production distributions.
- **Small eval set:** ~50 questions total (~35 scored answerable/behavioral questions in dev/holdout). Small differences between runs may be noise; we report exact counts (e.g. `21 of 30`) and run live evals 3 times.
- **Free-tier rate limits:** Live Gemini API calls may be rate-limited; we use a deterministic record/replay cache for repeatable tests and CI.

## P1: Plain Python Agent Loop
- **Step budget on multi-table joins:** `describe_table` inspects one table per call, so 5-table joins (e.g. `q23`) can exhaust the 8-step limit before writing and verifying SQL.
- **Token overhead:** Multi-turn tool calls replay the full message history each step (290k input tokens vs 120k in P0 baseline), motivating P3 context engineering and `search_catalog`.
- **Ambiguous/unanswerable classification:** Without a dedicated classification/guardrail step, safe behavior dropped from `9 of 9` (P0) to `6 of 9` (P1) when the agent spent steps exploring tables before deciding.

## P3: Context Engineering, Retrieval, and Memory
- **Free-tier daily quota (500 RPD):** The P3 ablation run hit the Gemini 500 requests/day free-tier limit after 29 of 33 dev questions (`q43`, `q46`, `q47`, `q48` were not recorded in `eval/cache/`). On the 29 completed questions, `search_catalog` cut total steps from 159 (P1) to 85 and input tokens from 290k to 198k while improving non-followup answerable accuracy to 14 of 21.
