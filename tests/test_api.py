"""Unit and integration tests for the P8 FastAPI server (SSE, HITL, auth, health)."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from datalens.api.app import create_app
from datalens.llm import FakeLLM, LLMResponse, ToolCall


def test_health_and_ready_endpoints() -> None:
    app = create_app(llm=FakeLLM([]), db_path="data/datalens.duckdb", catalog_path="catalog.yaml")
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200


def test_api_key_auth_enforced() -> None:
    app = create_app(llm=FakeLLM([]), api_key="top-secret")
    client = TestClient(app)
    assert client.post("/ask", json={"question": "How many orders?"}).status_code == 401
    assert (
        client.post(
            "/ask",
            json={"question": "How many orders?"},
            headers={"X-API-Key": "top-secret"},
        ).status_code
        == 200
    )


def test_ask_sse_stream_and_run_result() -> None:
    llm = FakeLLM([
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c1",
                    name="run_sql",
                    arguments={"sql": "SELECT COUNT(*) AS n FROM orders"},
                )
            ]
        ),
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c2",
                    name="final_answer",
                    arguments={
                        "behavior": "answer",
                        "answer": "15,000 orders.",
                        "sql": "SELECT COUNT(*) AS n FROM orders",
                    },
                )
            ]
        ),
    ])
    app = create_app(llm=llm, db_path="data/datalens.duckdb", catalog_path="catalog.yaml")
    client = TestClient(app)

    ask_resp = client.post("/ask", json={"question": "How many orders?"})
    assert ask_resp.status_code == 200
    run_id = ask_resp.json()["run_id"]

    with client.stream("GET", f"/runs/{run_id}/events") as stream:
        body = "".join(stream.iter_text())
    assert '"event": "done"' in body

    run_data = client.get(f"/runs/{run_id}").json()
    assert run_data["status"] == "completed"
    assert run_data["final"]["behavior"] == "answer"
    assert run_data["rows"] == [[15000]]


def test_hitl_approve_and_reject() -> None:
    app = create_app(llm=FakeLLM([]), db_path="data/datalens.duckdb", catalog_path="catalog.yaml")
    client = TestClient(app)

    ask_resp = client.post("/ask", json={"question": "Run big query", "require_approval": True})
    run_id = ask_resp.json()["run_id"]

    # Give background thread a moment to enter awaiting_approval
    for _ in range(20):
        state = client.get(f"/runs/{run_id}").json()
        if state["pending_approval"]:
            break
        time.sleep(0.05)
    assert state["pending_approval"] is True

    client.post(f"/runs/{run_id}/approve", json={"approved": False})
    for _ in range(20):
        state = client.get(f"/runs/{run_id}").json()
        if state["status"] == "rejected":
            break
        time.sleep(0.05)
    assert state["status"] == "rejected"
    assert state["final"]["behavior"] == "refuse"
