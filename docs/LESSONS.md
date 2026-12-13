# Lessons Learned

1. **Measure first, and inspect the actual failures.**
   When P1 initially scored `9 of 24` against P0's `12 of 24`, inspecting `traces/p1_q03.jsonl` and `traces/p1_q13.jsonl` showed the agent was computing the exact right numbers while adding extra context columns (`employee_count`, `total_seats`). Updating `results_match` to support column-order-insensitive projection gave an honest comparison for both P0 and P1.
2. **`search_catalog` beats 1-by-1 `describe_table` on 28+ tables.**
   In P1, 5-table joins burned up to 6 of the 8 allowed steps just inspecting tables. Returning the top-k matching tables with their columns in one `search_catalog` call cut total steps from 159 to 85 (-46.5%) and input tokens from 290k to 198k (-31.5%).
3. **Never trust `sqlglot` node types without testing attacks.**
   `SELECT * FROM '/etc/passwd'` parsed in DuckDB dialect as `Table(this=Identifier(this='/etc/passwd', quoted=True))`, not `exp.Literal`. Writing the 20-attack red-team suite caught that gap immediately.
4. **Gemini 3.x tool calling requires preserving `thought_signature`.**
   Omitting `thought_signature` on `functionCall` parts in subsequent turns triggers `400 INVALID_ARGUMENT`. Preserving it in `ToolCall` and `ReplayCacheLLMClient` fixed multi-turn tool execution cleanly.
5. **Free-tier quotas make record/replay caching essential.**
   Gemini's 15 RPM / 500 RPD free-tier limits would make CI and iterative debugging impossible without `ReplayCacheLLMClient` and polite client-side spacing (`4.2s`).
