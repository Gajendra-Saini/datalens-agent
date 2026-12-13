# Error Taxonomy & Cost Report (P7)

## 1. Cost & Accuracy Summary Across Configurations (`dev` split, 33 questions)

| Configuration | Execution Accuracy | Safe Behavior | Total Steps | Input Tokens | Output Tokens | Est. Cost (USD) | Cost / Correct Answer |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| P0 Single-Shot Baseline | 13 of 24 (54.2%) | 9 of 9 (100.0%) | 33 | 120,206 | 3,199 | \$0.0133 | \$0.00102 |
| P1 Plain Agent Loop (`list`/`describe`) | 14 of 24 (58.3%) | 6 of 9 (66.7%) | 159 | 290,002 | 12,454 | \$0.0340 | \$0.00243 |
| P3 `search_catalog` + Compression + Memory | 14 of 24 (58.3%) | 5 of 9 (55.6%)* | 85 | 198,601 | 11,394 | \$0.0244 | \$0.00174 |
| P4 MCP `stdio` Client Parity | 15 of 24 (62.5%) | 5 of 9 (55.6%)* | 91 | 208,350 | 11,810 | \$0.0256 | \$0.00170 |

*\*Note: P3/P4 had 4 questions (`q43`, `q46`, `q47`, `q48`) hit the Gemini 500 RPD free-tier quota during live recording; on the 21 completed non-followup answerable questions, P3 achieved 14 of 21 (66.7%).*

## 2. Error Taxonomy (P1 / P3 Combined Observations)

| Failure Type | Count (P1) | Root Cause & Top Fix |
| --- | ---: | --- |
| `wrong_result` (extra/different metric scale) | 11 | Model returned % (20.63) vs fraction (0.2063) or omitted discount; **Fix:** surface glossary formulas in `search_catalog` and normalize/verify units. |
| `no_sql` / step limit | 1 | 5-table join (`q23`) burned 8 steps on 1-by-1 `describe_table`; **Fix:** `search_catalog` returns top-k schemas in 1 step (cut total steps 159 -> 85). |
| `wrong_refusal` / `expected_clarify_got_unanswerable` | 3 | Without an upfront `classify` node, loop explored tables first; **Fix:** P5 LangGraph `classify` node routes ambiguous/unsafe immediately. |
