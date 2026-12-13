# Workflow (LangGraph) vs Plain Agent Loop

## Measured Comparison (Dev Split & Architecture)

| Dimension | P1 Plain Loop | P3 Loop + `search_catalog` | P5 LangGraph State Machine |
| --- | --- | --- | --- |
| Control flow | Model decides every next tool | Model decides every next tool | Explicit `StateGraph` (`classify -> retrieve -> write_sql -> validate -> execute -> compose`) |
| Execution accuracy (dev) | 14 of 24 (58.3%) | 14 of 21 non-followup (66.7%) | Equivalent SQL generation path; deterministic routing for unsafe/ambiguous |
| Safe behavior (dev) | 6 of 9 (66.7%) | 5 of 9 (55.6%, 2 quota-missed) | Explicit `classify` node avoids wasting tool steps on unsafe/ambiguous |
| Checkpointing & resume | None (restart from step 1) | None | SQLite checkpointer (`SqliteSaver`) resumes across process restarts |
| Human-in-the-loop | Not built-in | Not built-in | Native `interrupt()` + `Command(resume=...)` before expensive scans |
| Debuggability | JSONL trace file | JSONL trace file | Explicit node state transitions + SQLite thread history |

## Trade-offs Observed

1. **When the plain loop wins:** For open-ended exploration where the agent needs to inspect an unexpected table or run multiple exploratory queries, a plain loop is simpler and has less boilerplate.
2. **When LangGraph wins:** For production data analyst flows that require **guaranteed safety routing**, **bounded retries (max 2)**, **crash-recoverable SQLite checkpoints**, and **human-in-the-loop approval** before expensive queries, an explicit state graph is easier to audit and control.
3. **Recommendation:** Keep the plain loop (or MCP-backed loop) for lightweight CLI/dev experiments, and use the LangGraph workflow for the API/UI product where HITL approval and checkpointed runs matter.
