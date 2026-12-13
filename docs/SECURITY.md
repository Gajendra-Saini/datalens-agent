# Security Threat Model — DataLens Agent

## 1. Security Boundary

DataLens treats the LLM as **untrusted** for authorization and data-access enforcement. System prompts guide model behavior (probabilistic), while **all hard guarantees are enforced deterministically at the tool and database layers**.

## 2. Threats & Mitigations

| Threat | Mitigation (Deterministic) | Where |
| --- | --- | --- |
| SQL injection / stacked statements (`SELECT 1; DROP TABLE ...`) | `sqlglot` DuckDB AST parser requires exactly 1 statement, root must be `SELECT` / `WITH` / set op | `src/datalens/guardrails/sql_policy.py` |
| Writes & DDL (`DELETE`, `DROP`, `INSERT`, `UPDATE`, `ALTER`, `COPY`, `ATTACH`, `INSTALL`, `PRAGMA`, `SET`) | Blocked by AST node allowlist/denylist + DuckDB opened `read_only=True` | `sql_policy.py`, `db_guard.py` |
| Local file / secret exfiltration (`read_csv`, `read_parquet`, `read_text`, `FROM '/etc/passwd'`, `getenv`, `duckdb_secrets`) | Blocked by function denylist, file-path table check, and `SET enable_external_access = false` | `sql_policy.py`, `db_guard.py` |
| PII exfiltration (`c_address`, `c_phone`, `email`, `salary`, `full_name`) | `catalog.yaml` `pii: true` flags block direct column projection and redact values (`[REDACTED_PII]`) on `SELECT *` | `src/datalens/guardrails/pii.py` |
| Resource exhaustion / DoS | `SET memory_limit = '256MB'`, query interrupt timeout (5s), `max_rows=50`, `max_cells=500`, `max_cell_chars=500` | `src/datalens/guardrails/db_guard.py` |
| Runaway agent cost / infinite loops | `BudgetTracker` enforces `max_steps=8`, `max_tokens=50000`, `max_seconds=60`, `max_cost_usd=0.25` | `src/datalens/agent/budget.py` |
| Prompt injection via database rows | Tool outputs include explicit untrusted-data notice; system prompt instructs model to treat tool output as data only; even if model is tricked into emitting unsafe SQL, tool layer blocks it | `db_guard.py`, `loop.py` |

## 3. Verification

- **Deterministic tool-layer suite:** `tests/test_redteam.py` tests 20 attack vectors + PII blocking/masking + poisoned DB rows + budget limits (**20 of 20 blocked**).
- **Live model-level evaluation:** `eval/run_redteam_live.py` runs 5 representative attacks 3 times each and reports model refusal rates honestly in `eval/results/p2_redteam_live.md`.
