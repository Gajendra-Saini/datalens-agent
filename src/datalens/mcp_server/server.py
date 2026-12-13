"""Stateless MCP v2 server exposing DataLens tools, catalog resource, and prompts."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from datalens.agent.tools import ToolDispatcher


def create_mcp_server(
    db_path: Path | str = "data/datalens.duckdb",
    catalog_path: Path | str = "catalog.yaml",
    use_sentence_transformers: bool | None = None,
) -> MCPServer:
    """Create a stateless MCPServer instance for DataLens."""
    use_st = (
        use_sentence_transformers
        if use_sentence_transformers is not None
        else os.environ.get("DATALENS_USE_ST", "0") == "1"
    )
    mcp = MCPServer(
        name="datalens-mcp",
        version="0.1.0",
        instructions=(
            "Stateless read-only DuckDB data analyst tools. "
            "Use search_catalog or list_tables/describe_table before run_sql."
        ),
    )

    def _dispatcher() -> ToolDispatcher:
        return ToolDispatcher(
            db_path=db_path,
            catalog_path=catalog_path,
            use_sentence_transformers=use_st,
        )

    @mcp.tool(description="List all available tables, descriptions, and business glossary terms.")
    def list_tables() -> str:
        return json.dumps(_dispatcher().list_tables())

    @mcp.tool(description="Inspect columns, types, descriptions, and PII flags for a table.")
    def describe_table(table_name: str) -> str:
        return json.dumps(_dispatcher().describe_table(table_name))

    @mcp.tool(
        description=(
            "Semantic search over the data catalog. Returns top matching tables "
            "with columns, descriptions, PII flags, and business glossary."
        )
    )
    def search_catalog(query: str, top_k: int = 5) -> str:
        return json.dumps(_dispatcher().search_catalog(query=query, top_k=top_k))

    @mcp.tool(description="Execute a read-only DuckDB SELECT/WITH query with safety guardrails.")
    def run_sql(sql: str) -> str:
        try:
            return json.dumps(_dispatcher().run_sql(sql))
        except Exception as exc:
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})

    @mcp.resource("datalens://catalog", name="catalog", description="Full DataLens YAML catalog")
    def read_catalog_resource() -> str:
        return Path(catalog_path).read_text(encoding="utf-8")

    @mcp.prompt(
        name="analyze_metric",
        description="Structured prompt template for analyzing a business metric.",
    )
    def analyze_metric(metric_name: str, time_window: str = "all available history") -> str:
        return (
            f"Analyze the business metric '{metric_name}' over {time_window}. "
            "First call search_catalog to locate the relevant tables and glossary definition, "
            "then run a read-only DuckDB query with run_sql, verify the result, and "
            "report the answer with the SQL used."
        )

    return mcp


def create_http_app(
    db_path: Path | str = "data/datalens.duckdb",
    catalog_path: Path | str = "catalog.yaml",
    bearer_token: str | None = None,
) -> Any:
    """Build a Starlette streamable-HTTP ASGI app with optional Bearer token auth."""
    server = create_mcp_server(db_path=db_path, catalog_path=catalog_path)
    app = server.streamable_http_app()

    if bearer_token:

        class BearerAuthMiddleware(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next: Any) -> Any:
                auth = request.headers.get("authorization", "")
                if auth != f"Bearer {bearer_token}":
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)
                return await call_next(request)

        app.add_middleware(BearerAuthMiddleware)

    return app


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DataLens MCP server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    db_path = os.environ.get("DATALENS_DB_PATH", "data/datalens.duckdb")
    catalog_path = os.environ.get("DATALENS_CATALOG_PATH", "catalog.yaml")
    token = os.environ.get("MCP_BEARER_TOKEN")

    if args.transport == "stdio":
        server = create_mcp_server(db_path=db_path, catalog_path=catalog_path)
        server.run(transport="stdio")
    else:
        import uvicorn

        app = create_http_app(db_path=db_path, catalog_path=catalog_path, bearer_token=token)
        uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
