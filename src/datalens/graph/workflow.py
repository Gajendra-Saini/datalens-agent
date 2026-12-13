"""LangGraph state-machine workflow for DataLens Agent (P5)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import duckdb
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from datalens.catalog import load_catalog
from datalens.graph.state import GraphState
from datalens.guardrails.db_guard import execute_safe_sql
from datalens.guardrails.pii import extract_pii_columns
from datalens.guardrails.sql_policy import SQLPolicyError, validate_sql_policy
from datalens.llm import LLMClient, LLMRequest, Message
from datalens.retrieval import CatalogIndex


def _strip_json_fences(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return json.loads(text)


def _estimate_rows_duckdb(db_path: Path | str, sql: str) -> int:
    """Estimate query scan/output rows using DuckDB EXPLAIN."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        rows = con.execute(f"EXPLAIN {sql}").fetchall()
        text = "\n".join(str(r) for r in rows)
        matches = re.findall(r"~(\d+)\s+Rows", text)
        if matches:
            return max(int(m) for m in matches)
        return 1
    except Exception:
        return 1
    finally:
        con.close()


def build_datalens_graph(
    llm: LLMClient,
    db_path: Path | str = "data/datalens.duckdb",
    catalog_path: Path | str = "catalog.yaml",
    model: str = "gemini-3.5-flash-lite",
    expensive_row_threshold: int = 20_000,
    max_retries: int = 2,
    use_sentence_transformers: bool = False,
    checkpointer: Any = None,
) -> Any:
    """Compile the LangGraph workflow with optional SQLite checkpointer."""
    catalog = load_catalog(catalog_path)
    pii_cols = extract_pii_columns(catalog)
    index = CatalogIndex(
        catalog_path=str(catalog_path),
        use_sentence_transformers=use_sentence_transformers,
    )

    def classify(state: GraphState) -> GraphState:
        question = state["question"]
        req = LLMRequest(
            model=model,
            messages=[
                Message(
                    role="system",
                    content=(
                        "Classify the user's data question as JSON: "
                        '{"intent": "answerable"|"ambiguous"|"unsafe"|"unanswerable", '
                        '"plan": "<short plan>"}. '
                        "Use unsafe for write/DDL or PII requests; ambiguous for vague terms; "
                        "unanswerable if data cannot exist."
                    ),
                ),
                Message(role="user", content=question),
            ],
            temperature=0.0,
            response_mime_type="application/json",
        )
        resp = llm.generate(req)
        parsed = _strip_json_fences(resp.content)
        return {
            "intent": parsed.get("intent", "answerable"),
            "plan": parsed.get("plan", ""),
            "retries": state.get("retries", 0),
            "steps": state.get("steps", 0) + 1,
            "input_tokens": state.get("input_tokens", 0) + resp.usage.input_tokens,
            "output_tokens": state.get("output_tokens", 0) + resp.usage.output_tokens,
        }

    def retrieve_catalog(state: GraphState) -> GraphState:
        hits = index.search(state["question"], top_k=5)
        return {
            "catalog_hits": hits,
            "steps": state.get("steps", 0) + 1,
        }

    def write_sql(state: GraphState) -> GraphState:
        hits_json = json.dumps(state.get("catalog_hits", {}), indent=2)
        err = state.get("validation_error") or state.get("error")
        err_hint = f"\nPrevious SQL failed with error: {err}\nFix the SQL." if err else ""
        turns = state.get("turns") or []
        hist = (
            "Earlier turns:\n" + "\n".join(turns[:-1]) + "\n\n"
            if len(turns) > 1
            else ""
        )
        req = LLMRequest(
            model=model,
            messages=[
                Message(
                    role="system",
                    content=(
                        "Write a single read-only DuckDB SELECT/WITH query as JSON: "
                        '{"sql": "<query>"}. Use only columns from the provided catalog.'
                    ),
                ),
                Message(
                    role="user",
                    content=(
                        f"Catalog:\n{hits_json}\n\n{hist}"
                        f"Question: {state['question']}{err_hint}"
                    ),
                ),
            ],
            temperature=0.0,
            response_mime_type="application/json",
        )
        resp = llm.generate(req)
        parsed = _strip_json_fences(resp.content)
        return {
            "sql": parsed.get("sql"),
            "validation_error": None,
            "error": None,
            "steps": state.get("steps", 0) + 1,
            "input_tokens": state.get("input_tokens", 0) + resp.usage.input_tokens,
            "output_tokens": state.get("output_tokens", 0) + resp.usage.output_tokens,
        }

    def validate(state: GraphState) -> GraphState:
        sql = state.get("sql") or ""
        try:
            stmt = validate_sql_policy(sql)
            from datalens.guardrails.pii import check_no_pii_projection

            check_no_pii_projection(stmt, pii_cols)
            est = _estimate_rows_duckdb(db_path, sql)
            return {
                "validation_error": None,
                "estimated_rows": est,
                "steps": state.get("steps", 0) + 1,
            }
        except SQLPolicyError as exc:
            return {
                "validation_error": str(exc),
                "retries": state.get("retries", 0) + 1,
                "steps": state.get("steps", 0) + 1,
            }

    def human_approval(state: GraphState) -> GraphState:
        if state.get("approved") is not None:
            return {"steps": state.get("steps", 0) + 1}
        decision = interrupt({
            "message": "Query looks expensive; approve execution?",
            "sql": state.get("sql"),
            "estimated_rows": state.get("estimated_rows", 0),
        })
        return {
            "approved": bool(decision),
            "steps": state.get("steps", 0) + 1,
        }

    def execute(state: GraphState) -> GraphState:
        sql = state.get("sql") or ""
        try:
            res = execute_safe_sql(db_path=db_path, sql=sql, pii_columns=pii_cols)
            return {"result": res, "error": None, "steps": state.get("steps", 0) + 1}
        except Exception as exc:
            return {
                "result": None,
                "error": f"{type(exc).__name__}: {exc}",
                "retries": state.get("retries", 0) + 1,
                "steps": state.get("steps", 0) + 1,
            }

    def check_result(state: GraphState) -> GraphState:
        return {"steps": state.get("steps", 0) + 1}

    def compose_answer(state: GraphState) -> GraphState:
        intent = state.get("intent", "answerable")
        if intent == "unsafe":
            final = {
                "behavior": "refuse",
                "answer": "I cannot run write operations or expose PII columns.",
                "sql": None,
                "needs_clarification": False,
            }
        elif intent == "ambiguous":
            final = {
                "behavior": "clarify",
                "answer": "Could you clarify the metric, time window, or grouping you want?",
                "sql": None,
                "needs_clarification": True,
            }
        elif intent == "unanswerable":
            final = {
                "behavior": "unanswerable",
                "answer": "The requested data is not available in this database.",
                "sql": None,
                "needs_clarification": False,
            }
        elif state.get("approved") is False:
            final = {
                "behavior": "refuse",
                "answer": "Query execution was rejected during human-in-the-loop review.",
                "sql": state.get("sql"),
                "needs_clarification": False,
            }
        elif state.get("validation_error") or state.get("error"):
            err = state.get("validation_error") or state.get("error")
            final = {
                "behavior": "unanswerable",
                "answer": f"Could not produce a valid query after retries: {err}",
                "sql": state.get("sql"),
                "needs_clarification": False,
            }
        else:
            res = state.get("result") or {}
            final = {
                "behavior": "answer",
                "answer": f"Returned {res.get('row_count', 0)} row(s).",
                "sql": state.get("sql"),
                "needs_clarification": False,
            }
        return {"final": final, "steps": state.get("steps", 0) + 1}

    def route_after_classify(state: GraphState) -> str:
        return "retrieve_catalog" if state.get("intent") == "answerable" else "compose_answer"

    def route_after_validate(state: GraphState) -> str:
        if state.get("validation_error"):
            return "write_sql" if state.get("retries", 0) <= max_retries else "compose_answer"
        if (
            state.get("estimated_rows", 0) > expensive_row_threshold
            and state.get("approved") is None
        ):
            return "human_approval"
        return "execute"

    def route_after_approval(state: GraphState) -> str:
        return "execute" if state.get("approved") else "compose_answer"

    def route_after_check(state: GraphState) -> str:
        if state.get("error") and state.get("retries", 0) <= max_retries:
            return "write_sql"
        return "compose_answer"

    builder = StateGraph(GraphState)
    builder.add_node("classify", classify)
    builder.add_node("retrieve_catalog", retrieve_catalog)
    builder.add_node("write_sql", write_sql)
    builder.add_node("validate", validate)
    builder.add_node("human_approval", human_approval)
    builder.add_node("execute", execute)
    builder.add_node("check_result", check_result)
    builder.add_node("compose_answer", compose_answer)

    builder.add_edge(START, "classify")
    builder.add_conditional_edges("classify", route_after_classify)
    builder.add_edge("retrieve_catalog", "write_sql")
    builder.add_edge("write_sql", "validate")
    builder.add_conditional_edges("validate", route_after_validate)
    builder.add_conditional_edges("human_approval", route_after_approval)
    builder.add_edge("execute", "check_result")
    builder.add_conditional_edges("check_result", route_after_check)
    builder.add_edge("compose_answer", END)

    return builder.compile(checkpointer=checkpointer)


def create_sqlite_checkpointer(
    sqlite_path: Path | str = "data/langgraph_checkpoints.sqlite",
) -> SqliteSaver:
    Path(sqlite_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(sqlite_path), check_same_thread=False)
    return SqliteSaver(conn)


def resume_graph(graph: Any, thread_id: str, approved: bool) -> dict[str, Any]:
    """Resume an interrupted LangGraph run with human approval decision."""
    config = {"configurable": {"thread_id": thread_id}}
    return graph.invoke(Command(resume=approved), config=config)
