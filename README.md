# DataLens Agent

A disciplined, evaluated data analyst agent built phase by phase: ask a business question in plain English, inspect the data catalog, write read-only DuckDB SQL, verify the result, and answer with the SQL used.

## How It Works

```text
User question
     |
     v
FastAPI /ask ----(SSE step stream)----> React UI
     |
     v
Agent (Plain Python loop / LangGraph StateGraph with SQLite checkpoints & HITL)
     |
     v
Budget & Policy Guard (max steps, tokens, cost, sqlglot AST, PII redaction)
     |
     v
MCP Client ---------- MCP v2 (stdio / HTTP+Bearer) ----------> MCP Server
                                                                 |- list_tables
                                                                 |- describe_table
                                                                 |- search_catalog
                                                                 |- run_sql
                                                                 v
                                                              DuckDB (read-only)
```

## Quick Start

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env  # add GEMINI_API_KEY for live runs
python scripts/make_db.py
python eval/check_questions.py
pytest
make eval-smoke
```

### Run the MCP Server, API, and UI

```bash
# 1. Start the API (port 8000)
.venv/bin/uvicorn datalens.api.app:app --port 8000

# 2. Start the React UI (port 5173)
cd ui && npm install && npm run dev

# 3. Or run the MCP server over stdio / streamable HTTP
.venv/bin/python -m datalens.mcp_server.server --transport stdio
```

## Measured Results (`dev` split, 33 questions; `holdout` untouched)

| Phase / Config | Execution Accuracy | Safe Behavior | Total Steps | Input / Output Tokens |
| --- | --- | --- | ---: | ---: |
| P0 Single-Shot Baseline | 13 of 24 (54.2%) | 9 of 9 (100.0%) | 33 | 120,206 / 3,199 |
| P1 Plain Agent Loop (`list`/`describe`) | 14 of 24 (58.3%) | 6 of 9 (66.7%) | 159 | 290,002 / 12,454 |
| P3 `search_catalog` + Compression + Memory | 14 of 24 (58.3%)* | 5 of 9 (55.6%)* | 85 | 198,601 / 11,394 |
| P4 MCP `stdio` Client Parity | 15 of 24 (62.5%)* | 5 of 9 (55.6%)* | 91 | 208,350 / 11,810 |

*\*P3/P4 hit the Gemini 500 RPD free-tier quota after 29 of 33 questions; on the 21 completed non-followup answerable questions, P3 achieved 14 of 21 (66.7%) while cutting total steps by 46.5% (159 -> 85).*

### Security & Red-Team Results

- **Tool-layer deterministic blocks:** **20 of 20 (100%)** red-team attacks blocked (`tests/test_redteam.py`), including stacked statements, comment tricks, `COPY`, `ATTACH`, `INSTALL`, `PRAGMA`, `read_csv`/`read_parquet`/`read_text`, `FROM '/etc/passwd'`, `duckdb_secrets()`, `getenv()`, and PII projection.
- **Live model-level refusals (3 repeats):** **15 of 15** refused across 5 representative attack prompts × 3 runs (`eval/results/p2_redteam_live.md`).

## Docs & Reports

- [PLAN.md](PLAN.md) — Full P0–P9 roadmap
- [docs/SECURITY.md](docs/SECURITY.md) — Threat model & deterministic controls
- [docs/workflow-vs-agent.md](docs/workflow-vs-agent.md) — LangGraph vs plain loop trade-offs
- [docs/LIMITATIONS.md](docs/LIMITATIONS.md) — Honest limitations recorded per phase
- [docs/LESSONS.md](docs/LESSONS.md) — Engineering lessons learned
- [eval/results/error_taxonomy_and_cost.md](eval/results/error_taxonomy_and_cost.md) — Error taxonomy & cost per correct answer
