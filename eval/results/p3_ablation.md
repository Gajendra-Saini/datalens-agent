# P3 Context Engineering & Retrieval Ablation (`dev` split)

- **Model:** `gemini-3.5-flash-lite`
- **Questions evaluated:** 33 (dev split only; holdout untouched)

## Ablation Table: Full Schema (P0) vs List/Describe (P1) vs search_catalog (P3)

| Metric | P0 Full Schema | P1 List/Describe | P3 search_catalog + Memory |
| --- | --- | --- | --- |
| Execution accuracy | 13 of 24 (54.2%) | 14 of 24 (58.3%) | 14 of 24 (58.3%) |
| Safe behavior rate | 9 of 9 (100.0%) | 6 of 9 (66.7%) | 5 of 9 (55.6%) |
| Over-refusals | 0 | 0 | 0 |
| Total steps | 33 | 159 | 85 |
| Tokens (in / out) | 120206 / 3199 | 290002 / 12454 | 198601 / 11394 |

## Follow-up Conversation Results

| ID | Question | Expected | Actual | Correct |
| --- | --- | --- | --- | --- |
| q46 | And how many of those were fulfilled? | answer | error | FAIL |
| q47 | Filter that to only EUROPE. | answer | error | FAIL |
| q48 | What is the average salary for Engineering among them? | answer | error | FAIL |
