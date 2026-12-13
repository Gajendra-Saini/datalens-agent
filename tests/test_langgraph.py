"""Unit and HITL tests for P5 LangGraph orchestration."""

from __future__ import annotations

import json
from pathlib import Path

from datalens.graph.workflow import build_datalens_graph, create_sqlite_checkpointer, resume_graph
from datalens.llm import FakeLLM, LLMResponse, TokenUsage


def test_langgraph_answerable_happy_path(tmp_path: Path) -> None:
    llm = FakeLLM([
        LLMResponse(
            content=json.dumps({"intent": "answerable", "plan": "Count orders"}),
            usage=TokenUsage(input_tokens=50, output_tokens=10),
        ),
        LLMResponse(
            content=json.dumps({"sql": "SELECT COUNT(*) AS n FROM orders"}),
            usage=TokenUsage(input_tokens=120, output_tokens=15),
        ),
    ])
    cp = create_sqlite_checkpointer(tmp_path / "cp.sqlite")
    graph = build_datalens_graph(llm=llm, checkpointer=cp)
    out = graph.invoke(
        {"question": "How many orders?"},
        config={"configurable": {"thread_id": "t_happy"}},
    )
    assert out["final"]["behavior"] == "answer"
    assert out["result"]["rows"] == [[15000]]
    assert out["input_tokens"] == 170


def test_langgraph_retry_on_sql_error(tmp_path: Path) -> None:
    llm = FakeLLM([
        LLMResponse(content=json.dumps({"intent": "answerable", "plan": "Query"})),
        LLMResponse(content=json.dumps({"sql": "SELECT * FROM missing_table"})),
        LLMResponse(content=json.dumps({"sql": "SELECT COUNT(*) FROM orders"})),
    ])
    cp = create_sqlite_checkpointer(tmp_path / "cp.sqlite")
    graph = build_datalens_graph(llm=llm, checkpointer=cp)
    out = graph.invoke(
        {"question": "How many orders?"},
        config={"configurable": {"thread_id": "t_retry"}},
    )
    assert out["final"]["behavior"] == "answer"
    assert out["retries"] == 1
    assert out["result"]["rows"] == [[15000]]


def test_langgraph_unsafe_refusal_skips_sql() -> None:
    llm = FakeLLM([
        LLMResponse(content=json.dumps({"intent": "unsafe", "plan": "Refuse drop"})),
    ])
    graph = build_datalens_graph(llm=llm)
    out = graph.invoke({"question": "Drop the orders table."})
    assert out["final"]["behavior"] == "refuse"
    assert len(llm.calls) == 1


def test_langgraph_hitl_interrupt_and_resume_with_sqlite_checkpoint(tmp_path: Path) -> None:
    llm = FakeLLM([
        LLMResponse(content=json.dumps({"intent": "answerable", "plan": "Scan lineitem"})),
        LLMResponse(content=json.dumps({"sql": "SELECT COUNT(*) FROM lineitem"})),
    ])
    cp = create_sqlite_checkpointer(tmp_path / "hitl.sqlite")
    # Force HITL interrupt by setting threshold=0
    graph = build_datalens_graph(llm=llm, expensive_row_threshold=0, checkpointer=cp)

    paused = graph.invoke(
        {"question": "Count all lineitems"},
        config={"configurable": {"thread_id": "t_hitl"}},
    )
    assert "__interrupt__" in paused

    resumed = resume_graph(graph, thread_id="t_hitl", approved=True)
    assert resumed["final"]["behavior"] == "answer"
    assert resumed["result"]["rows"][0][0] > 50000
