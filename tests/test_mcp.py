"""Contract and end-to-end tests for the DataLens MCP v2 server and client."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from starlette.testclient import TestClient

from datalens.agent.loop import run_agent
from datalens.llm import FakeLLM, LLMResponse, ToolCall
from datalens.mcp_client import MCPToolDispatcher
from datalens.mcp_server.server import create_http_app, create_mcp_server


def test_mcp_server_contract_tools_resource_prompt() -> None:
    server = create_mcp_server(db_path="data/datalens.duckdb", catalog_path="catalog.yaml")

    async def _check() -> None:
        tools = await server.list_tools()
        tool_names = {t.name for t in tools}
        assert tool_names == {"list_tables", "describe_table", "search_catalog", "run_sql"}
        for t in tools:
            assert t.input_schema is not None
            assert t.description

        resources = await server.list_resources()
        assert any(str(r.uri) == "datalens://catalog" for r in resources)

        res_contents = await server.read_resource("datalens://catalog")
        assert "lineitem" in str(res_contents[0].content)

        prompts = await server.list_prompts()
        assert any(p.name == "analyze_metric" for p in prompts)
        prompt_res = await server.get_prompt("analyze_metric", {"metric_name": "revenue"})
        assert "revenue" in str(prompt_res.messages[0].content)

        # Stateless tool calls
        sql_res = await server.call_tool("run_sql", {"sql": "SELECT COUNT(*) AS n FROM orders"})
        payload = json.loads(sql_res.content[0].text)
        assert payload["rows"] == [[15000]]

        # Policy enforced inside MCP server
        bad_res = await server.call_tool("run_sql", {"sql": "DROP TABLE orders"})
        bad_payload = json.loads(bad_res.content[0].text)
        assert "error" in bad_payload

    asyncio.run(_check())


def test_mcp_http_bearer_auth_enforced() -> None:
    app = create_http_app(
        db_path="data/datalens.duckdb",
        catalog_path="catalog.yaml",
        bearer_token="secret-token-123",
    )
    client = TestClient(app)
    resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert resp.status_code == 401


def test_agent_runs_end_to_end_via_mcp_stdio(tmp_path: Path) -> None:
    disp = MCPToolDispatcher(db_path="data/datalens.duckdb", catalog_path="catalog.yaml")
    llm = FakeLLM([
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id="c1",
                    name="search_catalog",
                    arguments={"query": "total orders", "top_k": 3},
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
                        "answer": "There are 15,000 orders.",
                        "sql": "SELECT COUNT(*) FROM orders",
                    },
                )
            ]
        ),
    ])
    res = run_agent(
        llm=llm,
        question="How many total orders are in the database?",
        dispatcher=disp,  # type: ignore[arg-type]
        traces_dir=tmp_path,
        run_id="mcp_e2e",
    )
    assert res.final.behavior == "answer"
    assert res.last_rows == [[15000]]
    assert res.steps == 3
