# DataLens Agent

**DataLens Agent** is an AI data analyst that lets anyone ask business questions in plain English (for example, *"What is the total revenue by region?"*), automatically finds the right database tables, writes and runs safe read-only SQL, verifies the results, and streams the answer, SQL query, and downloadable CSV table to a web dashboard.

If a question is unclear (*"Who are our best customers?"*), it asks for clarification. If a request is unsafe or asks for sensitive personal data (*"Delete all orders"* or *"Show customer addresses"*), it refuses and blocks it at the code level.

---

## How It Works Inside (Flowchart)

```text
  1. User asks a question in the React UI (or API)
       │
       ▼
  2. FastAPI (/ask) starts the run & streams live steps via SSE
       │
       ▼
  3. Optional Human-in-the-Loop (HITL) Approval Pause
       │   (Pauses if HITL is checked or query looks expensive)
       ▼
  4. Agent Brain (Gemini LLM) enters the Think -> Act -> Observe Loop
       │
       ├──► Step A: Catalog Search (RAG)
       │      Local embeddings (`sentence-transformers`) search `catalog.yaml`
       │      and return the top matching tables + business glossary formulas.
       │
       ├──► Step B: SQL Generation & Security Shield (`sqlglot` + PII Guard)
       │      - Parses SQL into an AST: allows ONLY 1 `SELECT` / `WITH` query
       │      - Blocks writes (`DROP`, `DELETE`), file reads (`read_csv`), & PII
       │      - Runs inside read-only DuckDB (memory cap, 5s timeout, row cap)
       │
       ├──► Step C: Self-Correction & Verification
       │      - If DuckDB returns an error, Python attaches a repair hint and
       │        Gemini fixes its own SQL and retries.
       │      - Checks for empty results, high NULLs, or truncation.
       │
       └──► Step D: Structured Final Answer
              Gemini calls `final_answer` with the plain-English summary,
              SQL query, and assumptions.
       │
       ▼
  5. React UI displays live steps, Answer, Copyable SQL, Data Table, & CSV Export
```

---

## Step-by-Step Breakdown

1. **Question & Streaming (`ui/` + `src/datalens/api/app.py`):**
   You type a question in the React UI. It sends `POST /ask` to FastAPI and opens a live Server-Sent Events (`GET /runs/{id}/events`) stream so every step appears in real time.
2. **Catalog Retrieval / RAG (`src/datalens/retrieval.py`):**
   Instead of dumping all 28 table schemas into every prompt, the agent calls `search_catalog`. Local embeddings (`all-MiniLM-L6-v2`) find the most relevant tables and business definitions (such as `revenue = l_extendedprice * (1 - l_discount)`).
3. **Reasoning & Tool Calling (`src/datalens/agent/loop.py`, `src/datalens/llm.py`):**
   Gemini acts as the reasoning engine. Python sends it the question, conversation memory, and available tools (`search_catalog`, `list_tables`, `describe_table`, `run_sql`, `final_answer`). Gemini decides which tool to call next until the answer is ready.
4. **Deterministic Guardrails (`src/datalens/guardrails/`):**
   Every SQL query is parsed with `sqlglot` before execution. Writes, DDL, stacked statements, external file scans, and PII columns (`c_address`, `c_phone`, `email`, `salary`) are blocked deterministically—never relying on prompt instructions alone.
5. **Self-Correction & Sanity Checks (`src/datalens/verify/checks.py`):**
   If a query hits a column/table typo, Python maps the DuckDB error to a targeted hint and feeds it back to Gemini so it can repair and re-run the SQL.
6. **Memory & Context Budget (`src/datalens/memory/`):**
   - **Short-term memory:** Keeps recent turns verbatim and summarizes older turns for follow-up questions.
   - **Long-term memory:** Stores user-confirmed business metric definitions (`data/definitions.json`).
   - **Context budget:** Summarizes large SQL outputs into row counts, sample rows, and numeric min/max/mean.
7. **MCP v2 & LangGraph Options (`src/datalens/mcp_server/`, `src/datalens/graph/`):**
   - **MCP Server:** Exposes all tools over standard MCP v2 (`stdio` and Bearer-protected `streamable-http`) so external clients can connect.
   - **LangGraph Workflow:** An explicit state-machine alternative (`classify -> retrieve -> write_sql -> validate -> execute -> compose_answer`) with SQLite checkpointing and cost-based HITL interrupts.

---

## Tech Stack

| Layer | Technology | Why It Is Used |
| --- | --- | --- |
| **Language & Validation** | Python 3.12, Pydantic v2 | Typed schemas for tool arguments, structured outputs, and API payloads |
| **LLM** | Google Gemini (`google-genai`) | Reasoning, planning, tool selection, and SQL generation |
| **Database** | DuckDB (read-only) | Fast, local, zero-server analytical SQL (28 tables: 8 TPC-H + 20 synthetic business tables) |
| **RAG / Embeddings** | `sentence-transformers` (`all-MiniLM-L6-v2`), NumPy | Local semantic search over `catalog.yaml` |
| **SQL Security** | `sqlglot` | AST-level SQL parsing & policy enforcement (DuckDB dialect) |
| **Orchestration** | Plain Python Loop + LangGraph (`SqliteSaver`) | Understandable from-scratch loop plus checkpointed state-machine workflow |
| **Tool Protocol** | Official `mcp` Python SDK (v2.3.0) | Standard stateless tool server (`stdio` & HTTP with Bearer auth) |
| **Backend API** | FastAPI, Uvicorn | Async `/ask`, SSE step streaming, HITL `/approve`, `/definitions`, rate limiting |
| **Frontend UI** | React 19, Vite | Interactive dashboard with live trajectory viewer, SQL copy, and CSV export |
| **Observability & Testing** | Langfuse, Pytest, Ruff, GitHub Actions | Span tracing, 58 automated tests (including 20 red-team attacks), and replay-cached CI |
| **Packaging** | Docker, Docker Compose | One-command multi-service container setup (`mcp`, `api`, `ui`) |

---

## How to Use

### 1. Local Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
# Open .env and add your GEMINI_API_KEY

# Build the deterministic 28-table DuckDB database
python scripts/make_db.py
```

### 2. Run the Web App (API + React UI)

Open two terminals in the project root:

```bash
# Terminal 1: Start the FastAPI backend (port 8000)
.venv/bin/uvicorn datalens.api.app:app --port 8000
```

```bash
# Terminal 2: Start the React UI (port 5173)
cd ui && npm install && npm run dev
```

Open `http://localhost:5173` in your browser, click any sample question chip (or type your own), and watch the agent steps stream live.

### 3. Run with Docker Compose

```bash
docker compose up --build
```

This starts the MCP server (`8001`), FastAPI backend (`8000`), and React UI (`5173`).

### 4. Run the MCP Server Standalone

```bash
# Local stdio transport
.venv/bin/python -m datalens.mcp_server.server --transport stdio

# Streamable HTTP transport (set MCP_BEARER_TOKEN in .env for auth)
.venv/bin/python -m datalens.mcp_server.server --transport streamable-http --port 8001
```

### 5. Run Tests & Checks

```bash
make lint             # Ruff linter
make test             # 58 unit, API, LangGraph, MCP, and 20 red-team tests
make check-questions  # Verify all 35 gold SQL queries against DuckDB
make eval-smoke       # Deterministic 10-question replay smoke test
```

---

## Project Structure

- `src/datalens/` — Core agent loop, LLM client & replay cache, `sqlglot`/PII guardrails, catalog RAG, memory, MCP v2 server/client, LangGraph workflow, verification, tracing, and FastAPI app.
- `ui/` — React 19 + Vite frontend.
- `scripts/make_db.py` & `catalog.yaml` — Deterministic 28-table DuckDB generator and data catalog.
- `eval/` — 50-question evaluation dataset, metrics, and replay cache.
- `tests/` — Unit, integration, MCP contract, LangGraph HITL, and 20-attack red-team tests.
- `notes/` — Detailed architecture reference ([notes/ARCHITECTURE.md](notes/ARCHITECTURE.md)) and quick-revision interview notes ([notes/INTERVIEW_NOTES.md](notes/INTERVIEW_NOTES.md)).
- `docs/` — Security threat model ([docs/SECURITY.md](docs/SECURITY.md)), LangGraph vs. loop comparison ([docs/workflow-vs-agent.md](docs/workflow-vs-agent.md)), lessons learned, and limitations.
