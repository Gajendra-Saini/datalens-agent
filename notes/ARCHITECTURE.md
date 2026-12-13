# DataLens Agent — Detailed System Architecture

## 1. High-Level System Overview

DataLens Agent is a read-only natural-language-to-SQL data analyst system built around strict **defense-in-depth** and **evaluation-first** engineering. It separates:
1. **Interface & Streaming Layer** (`src/datalens/api/app.py`, `ui/`) — FastAPI + SSE + React UI + HITL approval.
2. **Orchestration Layer** (`src/datalens/agent/loop.py`, `src/datalens/graph/workflow.py`) — Two interchangeable engines: a plain Python think-act-observe loop and a LangGraph `StateGraph` with SQLite checkpoints.
3. **LLM Abstraction & Determinism Layer** (`src/datalens/llm.py`, `src/datalens/routing.py`) — Provider-agnostic `LLMClient` interface, `GeminiLLMClient` (with `thought_signature` preservation and 15 RPM rate-limit backoff), `FakeLLM`, `ReplayCacheLLMClient`, and `RoutedLLMClient`.
4. **Context Engineering, Retrieval & Memory Layer** (`src/datalens/retrieval.py`, `src/datalens/memory/`) — `CatalogIndex` (`all-MiniLM-L6-v2` embeddings + offline BoW fallback), `SessionMemory` (sliding window + summary), `DefinitionStore` (user-confirmed long-term metrics), `ContextBudgetManager`, and `compress_sql_result`.
5. **Security & Verification Layer** (`src/datalens/guardrails/`, `src/datalens/verify/`, `src/datalens/agent/budget.py`) — `sqlglot` AST policy, PII projection blocking & output masking, DuckDB read-only hardening, result sanity checks, error-class repair hints, and run-level resource budgets.
6. **Tool Protocol Layer (MCP v2)** (`src/datalens/mcp_server/server.py`, `src/datalens/mcp_client.py`) — Stateless MCP v2 server (`mcp==2.3.0`) over `stdio` and `streamable-http` with Bearer auth, exposing tools, `datalens://catalog` resource, and `analyze_metric` prompt.
7. **Data & Observability Layer** (`scripts/make_db.py`, `catalog.yaml`, `src/datalens/tracing.py`) — Deterministic 28-table DuckDB database (8 TPC-H + 20 synthetic business tables), JSONL step traces, and Langfuse `RunTracer`.

---

## 2. End-to-End Request Lifecycle

```text
+-------------------------------------------------------------------------+
| React UI (ui/src/App.jsx)                                               |
|  - POST /ask { question, session_id, require_approval }                 |
|  - EventSource GET /runs/{id}/events (SSE live steps)                   |
|  - POST /runs/{id}/approve { approved: true|false }                     |
+------------------------------------+------------------------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
| FastAPI Server (src/datalens/api/app.py)                                |
|  - Auth: X-API-Key header check (when DATALENS_API_KEY set)             |
|  - Rate limit: 60 RPM sliding window per client IP                      |
|  - CORS: configured via DATALENS_CORS_ORIGINS                           |
|  - SessionMemory (per session_id) + DefinitionStore + RunTracer         |
+------------------------------------+------------------------------------+
                                     |
             +-----------------------+-----------------------+
             | Option A: Plain Loop                          | Option B: LangGraph
             v                                               v
+-------------------------------+       +-----------------------------------+
| agent/loop.py (run_agent)     |       | graph/workflow.py (StateGraph)    |
| - max_steps=8, BudgetTracker  |       | classify -> retrieve_catalog ->   |
| - ContextBudgetManager.fit()  |       | write_sql -> validate ->          |
| - Tools: search_catalog,      |       | [human_approval interrupt()] ->   |
|   list_tables, describe_table,|       | execute -> check_result ->        |
|   run_sql, final_answer       |       | compose_answer (max 2 retries)    |
| - Writes traces/<id>.jsonl    |       | SqliteSaver checkpoints           |
+---------------+---------------+       +-----------------+-----------------+
                |                                         |
                +--------------------+--------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
| Tool Execution (Direct ToolDispatcher OR MCPToolDispatcher via MCP v2)  |
|  1. sqlglot.parse(..., read="duckdb") -> single SELECT/WITH AST check   |
|  2. PII check -> block direct PII columns; redact [REDACTED_PII] on *   |
|  3. DuckDB read_only=True, enable_external_access=false, memory=256MB   |
|  4. 5s interrupt timer, max_rows=50, max_cells=500, max_cell_chars=500  |
|  5. verify_sql_result() sanity checks + compress_sql_result() (>5 rows) |
+-------------------------------------------------------------------------+
```

---

## 3. Component Deep Dive

### 3.1 LLM Abstraction & Replay Cache (`src/datalens/llm.py`)
- **`LLMClient`** defines `generate(request: LLMRequest) -> LLMResponse`.
- **`GeminiLLMClient`**:
  - Translates normalized `Message` objects (`system`, `user`, `assistant`, `tool`) to `google.genai.types.Content`.
  - **Gemini 3.x `thought_signature` handling**: Gemini 3.x models return a cryptographic `thought_signature` on `function_call` parts; omitting it on the next turn triggers `400 INVALID_ARGUMENT`. `GeminiLLMClient` base64-encodes it into `ToolCall.thought_signature` and restores it when sending assistant history back.
  - **Free-tier resilience**: Enforces `min_interval_s=4.2` (staying under 15 RPM), 30s HTTP timeout, and exponential backoff on `429`/`5xx`.
- **`ReplayCacheLLMClient`**:
  - Hashes the canonical JSON of `LLMRequest` (model, messages, tools, temperature, mime type) with SHA-256.
  - Modes: `record_if_missing` (live recording), `replay_only` (raises `CacheMissError` on miss — used in CI), `bypass`.

### 3.2 Security & Guardrail Boundary (`src/datalens/guardrails/`)
System prompts are **never** treated as a security boundary. All enforcement happens deterministically before and during SQL execution:
1. **AST Policy (`sql_policy.py`)**:
   - Parses with `sqlglot.parse(sql, read="duckdb")`. Requires exactly 1 statement whose root is `Select`, `Union`, `Intersect`, or `Except`.
   - Walks the entire AST and rejects writes/DDL/admin (`Insert`, `Update`, `Delete`, `Drop`, `Create`, `Alter`, `Copy`, `Attach`, `Pragma`, `Set`, `Install`), blocked functions (`read_csv`, `read_parquet`, `read_json`, `read_text`, `glob`, `duckdb_secrets`, `getenv`, etc.), and file-path table scans (`FROM '/etc/passwd'`, which `sqlglot` parses as a quoted `Identifier`).
2. **PII Protection (`pii.py`)**:
   - Reads `pii: true` flags from `catalog.yaml` (`c_address`, `c_phone`, `s_address`, `s_phone`, `email`, `full_name`, `salary`).
   - Blocks direct projection of PII columns (outside safe aggregates like `COUNT`), and redacts PII values to `"[REDACTED_PII]"` in returned rows if `SELECT *` is used.
3. **DuckDB Hardening (`db_guard.py`)**:
   - Opens with `read_only=True`, `SET memory_limit = '256MB'`, `SET enable_external_access = false`, `threading.Timer(5.0, con.interrupt)`, `max_rows=50`, `max_cells=500`, and `max_cell_chars=500`.
   - Appends `data_notice` to every tool output reminding the model that database rows are untrusted data, never instructions.
4. **Budget Guard (`agent/budget.py`)**:
   - Tracks `max_steps=8`, `max_tokens=50000`, `max_seconds=60.0`, and `max_cost_usd=0.25`.

### 3.3 Context Engineering, Retrieval & Memory (`src/datalens/retrieval.py`, `src/datalens/memory/`)
- **`CatalogIndex`**: Embeds all 28 table schemas (name + description + column descriptions) with `all-MiniLM-L6-v2` (falling back to offline bag-of-words when offline/unit-tested). `search_catalog(query, top_k=5)` returns the top matching tables *with their full column schemas* in 1 step, cutting P1->P3 steps from 159 to 85 (-46.5%).
- **`compress_sql_result`**: When `rows > 5`, returns `row_count`, `columns`, 5 `sample_rows`, and per-column numeric `min`/`max`/`mean` to the LLM while preserving full `last_rows` for the caller/UI.
- **`SessionMemory`**: Retains the last `N=3` turns verbatim and compacts older turns into a bulleted summary.
- **`DefinitionStore`**: Persists user-confirmed business definitions (`data/definitions.json`) only when `confirmed=True` and injects them into the system prompt.
- **`ContextBudgetManager`**: Enforces `max_prompt_tokens=6000` by compressing older tool outputs first, then dropping oldest middle turns while keeping the system prompt and latest turn intact.

### 3.4 MCP v2 Server & Client (`src/datalens/mcp_server/`, `src/datalens/mcp_client.py`)
- Built on `mcp==2.3.0` (`MCPServer`) with **stateless** tools (`list_tables`, `describe_table`, `search_catalog`, `run_sql`), resource `datalens://catalog`, and prompt `analyze_metric`.
- Supports `stdio` for local clients and `streamable-http` wrapped with Starlette `BaseHTTPMiddleware` Bearer token auth.
- `MCPToolDispatcher` implements the exact same interface as `ToolDispatcher`, allowing `run_agent` to run transparently over MCP.

### 3.5 LangGraph State Machine (`src/datalens/graph/`)
- Explicit `StateGraph(GraphState)` with nodes: `classify -> retrieve_catalog -> write_sql -> validate -> [human_approval] -> execute -> check_result -> compose_answer`.
- Conditional edges route `unsafe`/`ambiguous`/`unanswerable` directly to `compose_answer` without wasting tool steps, retry SQL/validation errors up to 2 times, and pause via `interrupt()` when `EXPLAIN` estimates `> expensive_row_threshold` rows.
- Uses `SqliteSaver` (`data/langgraph_checkpoints.sqlite`) so interrupted runs resume via `Command(resume=approved)`.

### 3.6 Verification, Routing & Observability
- **`verify_sql_result` & `classify_sql_error`** (`src/datalens/verify/checks.py`): Flags 0-row results, >=80% NULL columns, NaN/Inf, extreme magnitudes, and truncation; maps DuckDB `Catalog`/`Binder`/`Parser`/`Conversion` errors to targeted repair hints.
- **`RoutedLLMClient`** (`src/datalens/routing.py`): Routes easy/medium first-pass requests to `gemini-3.5-flash-lite` and escalates to `gemini-3.5-flash` on `hard` difficulty or retries.
- **`RunTracer`** (`src/datalens/tracing.py`): Emits Langfuse traces/spans when `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are configured, with zero-config local span recording fallback.
