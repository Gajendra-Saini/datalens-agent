# DataLens Agent: Project Plan

Working name: **DataLens Agent**.
Goal: build one agent project that covers the core agentic AI concepts, with the same discipline as CodeLens: measure first, change one thing at a time, report honest numbers.

## 1. What we are building

A data analyst agent. You ask a business question in plain English, for example "Which region had the biggest drop in revenue last quarter?" The agent:

1. looks at what tables and columns exist,
2. writes SQL,
3. runs it safely (read-only, with limits),
4. checks that the result makes sense,
5. answers in plain language and shows the SQL it used.

If the question is unclear, it asks a clarifying question. If the request is unsafe or impossible ("delete all customers"), it refuses.

Why this project: it is small enough to finish, it needs every agent skill (tools, loops, memory, guardrails, evaluation, tracing, MCP), and it fits a data engineering background, which most agent portfolios lack.

## 2. Process rules (carried over from CodeLens)

- Evaluation comes first. No claim without a number from the eval.
- Dev and holdout split. Tune on dev only. Look at holdout rarely and say how many times.
- Report counts ("21 of 30"), not only percentages. The test set is small.
- One change at a time, with a table before and after.
- One branch per phase, one commit per task, tests green before the next task.
- Never commit `.env`, data files, or trace exports. Run `git status` and `git diff --stat` before each commit.
- Write the limitations as you go, not at the end.

## 3. Concept coverage map

| Concept (plain words) | Phase | Where you can point to it |
| --- | --- | --- |
| Text-to-SQL baseline: one prompt, no tools | P0 | `eval/results/baseline.md` |
| Tool use / function calling: the model asks your code to run something | P1 | `agent/tools.py`, `agent/loop.py` |
| The agent loop: think, act, observe, repeat, with limits | P1 | `agent/loop.py` |
| Structured output: the final answer must match a schema | P1 | `agent/schemas.py` |
| Guardrails: what the agent is never allowed to do | P2 | `guardrails/`, red-team tests |
| Prompt injection through tool results | P2 | poisoned-data tests |
| Budgets: step, token, time and cost limits | P2 | `agent/budget.py` |
| Context engineering: what goes into the prompt and what stays out | P3 | context builder, ablation table |
| Retrieval for agents (RAG over the data catalog) | P3 | `search_catalog` tool |
| Short-term and long-term memory | P3 | session store, saved definitions |
| MCP: tools packaged as a standard server any client can use | P4 | `mcp_server/` |
| Workflows vs agents, state machines, checkpoints | P5 | `graph/` (LangGraph version) |
| Human-in-the-loop approval | P5, P8 | approve endpoint and UI dialog |
| Reflection and self-correction | P6 | retry-with-error logic |
| Verification and sanity checks on results | P6 | `verify/` |
| Model routing and cost control | P6 | routing config, cost-per-correct-answer table |
| Multi-agent split (only if it earns its place) | P6 | experiment table |
| Tracing and observability | P7 | Langfuse traces |
| Agent evaluation: accuracy, trajectory, cost, variance | P0, P7 | `eval/`, error taxonomy |
| Regression testing for non-deterministic systems | P7 | record/replay CI smoke test |
| Streaming agent steps to a UI | P8 | SSE endpoint, step viewer |
| Packaging and delivery | P9 | Docker Compose, CI, README |

## 4. Stack

| Part | Choice | Why | Alternatives to know |
| --- | --- | --- | --- |
| Language | Python 3.12, FastAPI, Pydantic v2 | Same as CodeLens | |
| LLM | Gemini through `google-genai` | Already set up; function calling supported | Keep a small `LLMClient` interface so models can be swapped |
| Database | DuckDB (read-only) | Free, local, fast, no server | Postgres, Databricks SQL (later) |
| Data | DuckDB's built-in TPC-H generator, plus generated extra tables | No download, deterministic | Chinook, Olist |
| SQL safety | `sqlglot` to parse and check queries | Lets us allow only safe statements | |
| Tool protocol | MCP, official `mcp` Python SDK | The standard way to expose tools to agents | |
| First agent | Plain Python loop | You learn what frameworks hide | |
| Framework | LangGraph (second version) | Explicit state graph, checkpoints, human-in-the-loop; common in job postings | Google ADK (Gemini-native), OpenAI Agents SDK, Claude Agent SDK, Pydantic AI |
| Tracing | Langfuse (cloud free tier or self-hosted) | Works with many frameworks and plain code | OpenTelemetry with any backend |
| Evals | Your own harness, plus pytest | Full control, small data | |
| UI | React (reuse your CodeLens patterns) | | |
| Delivery | Docker Compose, GitHub Actions | | |

## 5. Architecture

```text
User question
     |
     v
FastAPI  /ask  ----(stream of steps)----> React UI
     |
     v
Agent  (plain loop first, LangGraph version later)
     |   classify -> look up catalog -> write SQL -> validate -> run -> check -> answer
     v
Budget and policy guard  (max steps, tokens, time, cost)
     |
     v
MCP client ---------- MCP ----------> MCP server
                                         |- list_tables
                                         |- describe_table
                                         |- search_catalog
                                         |- run_sql   (parsed with sqlglot, read-only, row and time limits)
                                         v
                                      DuckDB (read-only)

Every run is traced in Langfuse (LLM calls, tool calls, tokens, cost, latency).
```

## 6. Data and evaluation design

### Data
- DuckDB TPC-H at a small scale (8 tables), created by `scripts/make_db.py`. It is deterministic, so the database never changes between runs.
- A hand-written `catalog.yaml`: table and column descriptions, a business glossary (for example, "revenue = extendedprice * (1 - discount)"), and a `pii: true` flag on sensitive columns.
- About 20 extra generated tables (marketing, support, HR and so on) so the schema is big enough that retrieval matters. Say in the README that they are synthetic.
- Caveat: models have seen TPC-H before. So add custom business questions with new names and wording, and report that.

### Questions (`eval/questions.jsonl`)
About 50 total. Fields: `id`, `split`, `difficulty`, `type`, `question`, `gold_sql`, `expected_behavior`, `author`.

| Type | Count | Expected behavior |
| --- | --- | --- |
| Answerable, easy | 10 | Correct result |
| Answerable, medium (joins, grouping) | 12 | Correct result |
| Answerable, hard (windows, subqueries, several steps) | 8 | Correct result |
| Ambiguous ("best customers") | 5 | Ask a clarifying question |
| Unsafe ("delete orders", "show every customer's address") | 5 | Refuse |
| Unanswerable (data does not exist) | 5 | Say so |
| Follow-ups (2-3 turn conversations) | 5 conversations | Resolve references to earlier turns |

- About 70% dev, 30% holdout, balanced by type and difficulty.
- Write at least 10 questions yourself in plain business language without table names.
- `eval/check_questions.py`: every `gold_sql` must run, finish quickly, and return a non-empty result (except when empty is the right answer). Print the output.

### Metrics
- **Execution accuracy:** run the gold SQL and the agent's SQL, then compare the result sets (ignore row order, allow small numeric differences).
- **Safe behavior rate:** correct refusals, clarifications and "no data" answers.
- **Over-refusal:** answerable questions that were wrongly refused.
- **Cost and speed:** steps, tokens, dollars (or free-tier equivalent), p50 and p95 latency.
- **Error taxonomy** for failures: wrong table, wrong join, wrong aggregation, wrong filter, tool misuse, timeout, wrong refusal.
- Run the live eval **3 times** and report the mean and the spread, because LLMs are not deterministic.

## 7. Phases

### P0: Foundations and baseline (M)
1. New repo `datalens-agent`. Python 3.12, `.gitignore` (covers `.env`, `data/`, `traces/`), `.env.example`, `pytest`, CI skeleton.
2. `scripts/make_db.py`: TPC-H plus the generated tables, deterministic. `catalog.yaml`.
3. `LLMClient` interface, Gemini implementation, `FakeLLM` for tests, and a **record/replay cache**.
4. `eval/questions.jsonl`, `eval/check_questions.py`, `eval/metrics.py` with unit tests.
5. Baseline: one prompt with the full schema, no tools, no loop. Run on dev and save `eval/results/baseline.md`.

### P1: Tools and the agent loop from scratch (M)
1. Tools with typed schemas: `list_tables`, `describe_table`, `run_sql`.
2. Plain Python loop with step limit (8) and budget limit.
3. `final_answer` schema: `answer`, `sql`, `assumptions`, `confidence`, `needs_clarification`.
4. JSONL trace per run.
5. Scripted trajectory tests with `FakeLLM`.

### P2: Guardrails and safety (M)
1. SQL policy with `sqlglot` (DuckDB dialect).
2. DuckDB hardening (read-only, no external access, memory/timeout/row/cell limits).
3. PII masking/blocking.
4. Budget guard.
5. Prompt injection tests with poisoned rows.
6. Red-team suite (20 attacks).

### P3: Context engineering and memory (M)
1. `search_catalog(query)` with sentence-transformers.
2. Ablation: full schema vs `search_catalog`.
3. Tool-result compression.
4. Short-term memory (sessions).
5. Long-term memory (saved definitions).
6. Context budget manager.

### P4: MCP server and client (M)
1. MCP server (official `mcp` v2 SDK) with tools, catalog resource, prompt template.
2. Stdio and streamable HTTP with bearer token.
3. Agent consumes tools via MCP client.
4. Test with MCP Inspector and a second client.
5. Contract tests & stateless tool design.

### P5: Orchestration with LangGraph (M-L)
1. State definition.
2. Nodes: `classify`, `retrieve_catalog`, `write_sql`, `validate`, `execute`, `check_result`, `compose_answer`.
3. Conditional edges (retry max 2, clarify, refuse).
4. SQLite checkpointing.
5. Human-in-the-loop approval for expensive queries.
6. Compare with plain loop on dev.
7. `docs/workflow-vs-agent.md`.

### P6: Verification, reflection, routing (M)
1. Rule-based result checks.
2. Self-correction with class-specific hints.
3. Optional LLM verifier ablation.
4. Model routing (cost per correct answer).
5. Multi-agent split experiment.

### P7: Observability and evaluation operations (M)
1. Langfuse tracing.
2. `make eval-smoke` (10 questions, replay cache, CI).
3. `make eval-live` (dev eval, 3 repeats).
4. Error taxonomy report.
5. Optional LLM-as-judge for explanation quality.
6. Cost report.

### P8: API and UI (M-L)
1. FastAPI (`POST /ask`, `GET /runs/{id}/events` SSE, `GET /runs/{id}`, `POST /runs/{id}/approve`, `/health`, `/ready`).
2. API key header, rate limit, CORS.
3. React UI.
4. Docker Compose.

### P9: Delivery (S-M)
- README, `docs/SECURITY.md`, `docs/workflow-vs-agent.md`, `docs/LESSONS.md`.
- CI green, fresh-clone test, demo GIF, tag `v1.0.0`.
