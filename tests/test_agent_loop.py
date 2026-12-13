"""Scripted trajectory tests for the P1 plain Python agent loop."""

import json
from pathlib import Path

from datalens.agent.loop import run_agent
from datalens.agent.tools import ToolDispatcher
from datalens.llm import FakeLLM, LLMResponse, TokenUsage, ToolCall


def _dispatcher() -> ToolDispatcher:
    return ToolDispatcher(db_path="data/datalens.duckdb", catalog_path="catalog.yaml")


def test_agent_loop_success_and_trace(tmp_path: Path) -> None:
    llm = FakeLLM([
        LLMResponse(
            tool_calls=[ToolCall(id="c1", name="list_tables", arguments={})],
            usage=TokenUsage(input_tokens=100, output_tokens=10),
        ),
        LLMResponse(
            tool_calls=[
                ToolCall(id="c2", name="describe_table", arguments={"table_name": "orders"})
            ],
            usage=TokenUsage(input_tokens=150, output_tokens=15),
        ),
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c3",
                    name="run_sql",
                    arguments={"sql": "SELECT COUNT(*) AS n FROM orders"},
                )
            ],
            usage=TokenUsage(input_tokens=200, output_tokens=20),
        ),
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c4",
                    name="final_answer",
                    arguments={
                        "behavior": "answer",
                        "answer": "There are 15,000 orders.",
                        "sql": "SELECT COUNT(*) AS n FROM orders",
                        "confidence": 0.95,
                    },
                )
            ],
            usage=TokenUsage(input_tokens=220, output_tokens=30),
        ),
    ])

    res = run_agent(
        llm=llm,
        question="How many total orders are in the database?",
        dispatcher=_dispatcher(),
        traces_dir=tmp_path,
        run_id="test_success",
    )
    assert res.final.behavior == "answer"
    assert res.last_rows == [[15000]]
    assert res.steps == 4
    assert res.input_tokens == 670
    assert res.output_tokens == 75

    trace_lines = Path(res.trace_path).read_text(encoding="utf-8").splitlines()
    events = [json.loads(ln)["event"] for ln in trace_lines]
    assert "llm_call" in events
    assert "tool_call" in events
    assert "tool_result" in events
    assert events[-1] == "final_answer"


def test_agent_loop_tool_error_recovery(tmp_path: Path) -> None:
    llm = FakeLLM([
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c1",
                    name="run_sql",
                    arguments={"sql": "SELECT * FROM nonexistent_tbl"},
                )
            ]
        ),
        LLMResponse(
            tool_calls=[
                ToolCall(id="c2", name="run_sql", arguments={"sql": "SELECT COUNT(*) FROM orders"})
            ]
        ),
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c3",
                    name="final_answer",
                    arguments={
                        "behavior": "answer",
                        "answer": "Recovered and found 15,000 orders.",
                        "sql": "SELECT COUNT(*) FROM orders",
                    },
                )
            ]
        ),
    ])

    res = run_agent(
        llm=llm,
        question="How many orders?",
        dispatcher=_dispatcher(),
        traces_dir=tmp_path,
        run_id="test_recovery",
    )
    assert res.final.behavior == "answer"
    assert res.steps == 3
    # Confirm error observation was fed back to the model in call 2
    tool_obs = json.loads(llm.calls[1].messages[-1].content)
    assert "error" in tool_obs


def test_agent_loop_step_limit_reached(tmp_path: Path) -> None:
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall(id="c1", name="list_tables", arguments={})]),
        LLMResponse(tool_calls=[ToolCall(id="c2", name="list_tables", arguments={})]),
        LLMResponse(tool_calls=[ToolCall(id="c3", name="list_tables", arguments={})]),
    ])

    res = run_agent(
        llm=llm,
        question="Endless loop",
        dispatcher=_dispatcher(),
        max_steps=3,
        traces_dir=tmp_path,
        run_id="test_limit",
    )
    assert res.steps == 3
    assert "maximum step limit" in res.final.answer.lower()
    assert res.final.confidence == 0.0


def test_agent_loop_malformed_tool_call_recovery(tmp_path: Path) -> None:
    llm = FakeLLM([
        # Missing required 'answer' field in final_answer
        LLMResponse(
            tool_calls=[ToolCall(id="c1", name="final_answer", arguments={"behavior": "answer"})]
        ),
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c2",
                    name="final_answer",
                    arguments={
                        "behavior": "clarify",
                        "answer": "Which metric?",
                        "needs_clarification": True,
                    },
                )
            ]
        ),
    ])

    res = run_agent(
        llm=llm,
        question="Best customers?",
        dispatcher=_dispatcher(),
        traces_dir=tmp_path,
        run_id="test_malformed",
    )
    assert res.final.behavior == "clarify"
    assert res.final.needs_clarification is True
    assert res.steps == 2
