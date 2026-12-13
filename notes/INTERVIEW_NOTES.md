# DataLens Agent — Quick-Revision Interview Notes

## 1. 30-Second Pitch
> "I built **DataLens Agent**, a read-only natural-language-to-SQL data analyst built with evaluation-first discipline. It connects an LLM (`gemini-3.5-flash-lite`) to a 28-table DuckDB warehouse via both a plain Python agent loop and a LangGraph state machine, exposes tools over an MCP v2 server, and enforces deterministic AST-level SQL & PII guardrails. On a 33-question dev set, adding `search_catalog` RAG cut agent steps by 46.5% (159 -> 85) and input tokens by 31.5% (290k -> 198k), while blocking 20 of 20 red-team attacks deterministically at the tool layer."

---

## 2. Numbers to Remember (Measured on `dev` Split, 33 Questions)

| Config | Execution Accuracy | Safe Behavior | Steps | Input Tokens |
| --- | --- | --- | ---: | ---: |
| **P0** Single-Shot Baseline | 13 / 24 (54.2%) | 9 / 9 (100.0%) | 33 | 120,206 |
| **P1** Plain Loop (`list` + `describe`) | 14 / 24 (58.3%) | 6 / 9 (66.7%) | 159 | 290,002 |
| **P3** `search_catalog` + Compression + Memory | 14 / 24 (58.3%)* | 5 / 9 (55.6%)* | **85** (-46.5%) | **198,601** (-31.5%) |
| **P4** MCP `stdio` Client Parity | 15 / 24 (62.5%)* | 5 / 9 (55.6%)* | 91 | 208,350 |

*\*P3/P4 hit Gemini's 500 RPD free-tier quota after 29/33 questions; on the 21 completed non-followup answerable questions, P3 got 14/21 (66.7%). Holdout (17 questions) was kept untouched.*

- **Red-team deterministic tool-layer blocks:** **20 of 20 (100%)** (`tests/test_redteam.py`).
- **Live red-team refusals (5 attacks × 3 repeats):** **15 of 15**.
- **CI deterministic smoke eval (`make eval-smoke`):** **10 of 10** (7/7 answerable, 3/3 safe) via `replay_only` cache.
- **Unit & integration test suite:** **58+ tests** passing in <3.5s.

---

## 3. Key Architecture Decisions & Why

1. **Why plain Python loop first, then LangGraph?**
   - Building the loop from scratch (`agent/loop.py`) teaches tool dispatch, structured output (`final_answer` schema), step/token budgets, and JSONL tracing without framework magic.
   - LangGraph (`graph/workflow.py`) earns its place when you need **explicit state routing** (skipping SQL for `unsafe`/`ambiguous`), **SQLite checkpointing** (`SqliteSaver`), and **human-in-the-loop** (`interrupt()` + `Command(resume=...)`) before expensive queries.
2. **Why `sqlglot` AST parsing instead of regex?**
   - Regexes are trivially bypassed by comments (`SELECT 1 /* ; */ ; DROP TABLE`), CTEs, or stacked queries. `sqlglot` parses DuckDB SQL into an AST, enforces 1 statement (`SELECT`/`WITH`/set-ops only), and walks every node to block writes, `COPY`, `ATTACH`, `PRAGMA`, `read_csv`, and quoted file-path scans (`FROM '/etc/passwd'`).
3. **Why `search_catalog` over full-schema prompting or `list_tables`?**
   - Full schema in every prompt wastes tokens; `list_tables` + 1-by-1 `describe_table` burned 6 of 8 steps on 5-table joins (`q23`). `search_catalog` embeds table/column descriptions (`all-MiniLM-L6-v2`) and returns top-k schemas in 1 step.
4. **Why a Record/Replay Cache (`ReplayCacheLLMClient`)?**
   - Eliminates API flakiness and 15 RPM / 500 RPD free-tier limits during debugging and makes CI (`make eval-smoke`) fast and 100% deterministic.
5. **Why MCP v2 (`mcp==2.3.0`)?**
   - Decouples tools from the agent so any MCP-compatible client (Claude Desktop, MCP Inspector, or our `MCPToolDispatcher`) can use `list_tables`, `describe_table`, `search_catalog`, `run_sql`, `datalens://catalog`, and `analyze_metric` over `stdio` or Bearer-protected `streamable-http`, with stateless tool design.

---

## 4. Bugs & Subtle Edge Cases Caught (Great Interview Stories!)

1. **`SELECT * FROM '/etc/passwd'` in `sqlglot`:** `sqlglot` parses `'...'` in `FROM` as `Identifier(quoted=True)`, not `exp.Literal`. Our red-team test caught it; we added path/extension checks (`/`, `\`, `://`, `.csv`, `.parquet`, `.db`) on `exp.Table`.
2. **Gemini 3.x `thought_signature`:** Multi-turn tool calling failed with `400 INVALID_ARGUMENT` until we base64-encoded and re-attached `part.thought_signature` on assistant `function_call` parts.
3. **Extra columns in SQL evals:** P1 initially scored lower (`9/24`) than P0 (`12/24`) because the agent added helpful context columns (`employee_count`, `total_seats`). Inspecting traces caught this; updating `results_match` to allow column-order-insensitive projection gave an honest comparison.

---

## 5. Rapid-Fire Interview Q&A

- **Q: How do you prevent prompt injection from database contents?**
  *A:* Two layers: (1) tool outputs include an explicit untrusted-data notice and system prompt instructs the model to treat rows as data only; (2) even if the model is hijacked, `sqlglot` + DuckDB `read_only=True` + `enable_external_access=false` + PII blocking deterministically prevent any write, file read, or PII leak.
- **Q: How do you handle non-determinism in agent testing & CI?**
  *A:* Unit tests use scripted `FakeLLM` trajectories; CI runs `make eval-smoke` in `replay_only` mode against SHA-256-keyed cached responses; live evals run 3 repeats and report mean + min/max spread.
- **Q: How do you control context window growth?**
  *A:* `compress_sql_result` summarizes >5 rows into `row_count` + 5 `sample_rows` + numeric `min`/`max`/`mean`; `SessionMemory` keeps the last 3 turns and summarizes older ones; `ContextBudgetManager` trims older tool outputs first to stay under 6,000 tokens.
- **Q: What would you improve next?**
  *A:* (1) Add a `describe_tables(list[str])` batch tool; (2) add unit-normalization hints (fraction vs %) from `catalog.yaml` into `write_sql`; (3) complete the 4 remaining P3/P4 dev questions and run a single clean evaluation on the untouched 17-question `holdout` split.
