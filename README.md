# DataLens Agent

An AI-powered data analyst that translates plain-English business questions into safe, read-only DuckDB SQL queries, verifies the results, and streams execution steps and tabular data to a React web interface.

## Overview

DataLens Agent connects Google Gemini to a local 28-table DuckDB analytical warehouse (8 TPC-H tables + 20 synthetic marketing, support, HR, product, and finance tables). Rather than relying on prompt instructions alone for safety, every generated query is validated at the AST level before execution, sensitive columns are redacted, and execution is bounded by step, token, memory, and timeout limits.

### Key Features

- **Natural-Language Analytics:** Converts plain-English questions and multi-turn follow-ups into DuckDB SQL, returning a summary, the executed SQL, and a CSV-exportable result table.
- **Catalog RAG (`search_catalog`):** Uses local `sentence-transformers` embeddings over `catalog.yaml` to retrieve relevant table schemas and business glossary formulas on demand.
- **Deterministic SQL & PII Guardrails:** Parses every query with `sqlglot` (DuckDB dialect) to allow only single `SELECT`/`WITH` statements, blocks writes and external file reads, and blocks or redacts columns tagged `pii: true`.
- **Self-Correction & Verification:** Maps DuckDB errors to targeted repair hints for automatic retry and runs sanity checks on query results (empty results, high NULL ratios, truncation).
- **Dual Orchestration:** Includes both a plain Python agent loop and a LangGraph `StateGraph` with SQLite checkpointing and Human-in-the-Loop (HITL) approval.
- **MCP v2 Server & Client:** Exposes database tools, catalog resources, and metric prompts over standard MCP (`stdio` and Bearer-authenticated `streamable-http`).
- **Real-Time Web UI:** FastAPI backend with Server-Sent Events (SSE) step streaming and a React 19 dashboard with live trajectory inspection, HITL approval controls, SQL copy, and CSV download.

---

## Architecture

```text
React UI (ui/)
     │  POST /ask  |  SSE GET /runs/{id}/events  |  POST /runs/{id}/approve
     ▼
FastAPI Server (src/datalens/api/app.py)
     │  Auth (X-API-Key), rate limiting, SessionMemory, DefinitionStore, RunTracer
     ▼
Agent Engine
     ├── Plain Python Loop (src/datalens/agent/loop.py)
     └── LangGraph StateGraph + SqliteSaver (src/datalens/graph/workflow.py)
     │
     ▼
Guardrails & Budget Layer
     ├── BudgetTracker (max steps, tokens, wall-clock seconds, cost)
     ├── sqlglot AST Policy + PII Redaction (src/datalens/guardrails/)
     └── Result Verification & Error Hints (src/datalens/verify/checks.py)
     │
     ▼
Tools / MCP v2 Server (src/datalens/mcp_server/server.py)
     ├── search_catalog  (sentence-transformers + catalog.yaml)
     ├── list_tables / describe_table
     └── run_sql ──► DuckDB (read-only, 256MB cap, 5s timeout, 50-row limit)
```

---

## Tech Stack

- **Backend & Schemas:** Python 3.12, FastAPI, Uvicorn, Pydantic v2
- **LLM & Caching:** Google Gemini (`google-genai`), SHA-256 disk-backed record/replay cache
- **Database & SQL Safety:** DuckDB, `sqlglot`
- **Retrieval & Orchestration:** `sentence-transformers` (`all-MiniLM-L6-v2`), NumPy, LangGraph, `langgraph-checkpoint-sqlite`
- **Protocol & Observability:** Model Context Protocol (`mcp==2.3.0`), Langfuse
- **Frontend:** React 19, Vite
- **Quality & Deployment:** Pytest, Ruff, GitHub Actions, Docker, Docker Compose

---

## Getting Started

### Prerequisites

- Python 3.12+
- Node.js 20+ (for the React UI)
- A Google Gemini API key

### 1. Installation

```bash
git clone https://github.com/Gajendra-Saini/datalens-agent.git
cd datalens-agent

python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Configuration

```bash
cp .env.example .env
```

Edit `.env` and set your `GEMINI_API_KEY`:

```env
GEMINI_API_KEY=your-gemini-api-key-here
GEMINI_MODEL=gemini-3.5-flash-lite
DATALENS_DB_PATH=data/datalens.duckdb
DATALENS_CATALOG_PATH=catalog.yaml
```

### 3. Build the Database

Generate the deterministic 28-table DuckDB database:

```bash
python scripts/make_db.py
```

### 4. Run Locally

Start the FastAPI backend and React frontend in two terminals:

```bash
# Terminal 1: API server (http://localhost:8000)
.venv/bin/uvicorn datalens.api.app:app --port 8000
```

```bash
# Terminal 2: React UI (http://localhost:5173)
cd ui
npm install
npm run dev
```

Open `http://localhost:5173` in your browser.

### 5. Run with Docker Compose

```bash
docker compose up --build
```

Services started:
- **MCP Server:** `http://localhost:8001`
- **FastAPI Backend:** `http://localhost:8000`
- **React UI:** `http://localhost:5173`

---

## MCP Server Usage

DataLens exposes its tools (`list_tables`, `describe_table`, `search_catalog`, `run_sql`), catalog resource (`datalens://catalog`), and prompt template (`analyze_metric`) as a stateless MCP v2 server:

```bash
# Local stdio transport
.venv/bin/python -m datalens.mcp_server.server --transport stdio

# Streamable HTTP transport (set MCP_BEARER_TOKEN in .env for bearer auth)
.venv/bin/python -m datalens.mcp_server.server --transport streamable-http --port 8001
```

---

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `POST` | `/ask` | Submit a question (`question`, optional `session_id`, `require_approval`); returns `run_id` |
| `GET` | `/runs/{run_id}/events` | Stream live agent steps via Server-Sent Events (SSE) |
| `GET` | `/runs/{run_id}` | Fetch run status, final answer, SQL, and result rows |
| `POST` | `/runs/{run_id}/approve` | Approve or reject a paused HITL run (`{"approved": true\|false}`) |
| `GET` | `/definitions` | List saved business metric definitions |
| `POST` | `/definitions` | Save a confirmed business metric definition |
| `GET` | `/health` | Liveness check |
| `GET` | `/ready` | Readiness check (verifies DuckDB and `catalog.yaml`) |

---

## Testing & Quality Checks

```bash
make lint             # Run Ruff linter
make test             # Run full test suite (unit, API, LangGraph, MCP, 20 red-team attacks)
make check-questions  # Validate all 35 gold SQL queries in eval/questions.jsonl
make eval-smoke       # Run deterministic 10-question replay smoke evaluation
```

---

## Repository Layout

```text
├── catalog.yaml           # Table/column metadata, business glossary, and PII flags
├── docker-compose.yml     # Multi-service container setup (mcp, api, ui)
├── docs/                  # Security threat model, LangGraph vs. loop notes, limitations
├── eval/                  # 50-question evaluation dataset, metrics, and replay cache
├── scripts/make_db.py     # Deterministic DuckDB database generator
├── src/datalens/          # Core package (agent, graph, guardrails, mcp_server, memory, api)
├── tests/                 # Pytest suite including 20-attack red-team tests
└── ui/                    # React + Vite frontend
```

## Documentation

- [Security Threat Model](docs/SECURITY.md)
- [Workflow vs. Agent Comparison](docs/workflow-vs-agent.md)
- [Known Limitations](docs/LIMITATIONS.md)
- [Project Plan](PLAN.md)
