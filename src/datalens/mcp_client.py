"""MCP v2 client wrapper that exposes DataLens MCP tools to the agent loop."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class MCPToolDispatcher:
    """Dispatches agent tool calls through an MCP server (stdio or streamable HTTP)."""

    def __init__(
        self,
        db_path: Path | str = "data/datalens.duckdb",
        catalog_path: Path | str = "catalog.yaml",
        python_executable: str | None = None,
        http_url: str | None = None,
        bearer_token: str | None = None,
        use_sentence_transformers: bool = False,
    ) -> None:
        self.db_path = str(db_path)
        self.catalog_path = str(catalog_path)
        self.python_executable = python_executable or sys.executable
        self.http_url = http_url
        self.bearer_token = bearer_token
        self.use_sentence_transformers = use_sentence_transformers
        self.last_rows: list[list[Any]] = []
        self.last_columns: list[str] = []

    async def _call_stdio(self, name: str, arguments: dict[str, Any]) -> str:
        params = StdioServerParameters(
            command=self.python_executable,
            args=["-m", "datalens.mcp_server.server", "--transport", "stdio"],
            env={
                "DATALENS_DB_PATH": self.db_path,
                "DATALENS_CATALOG_PATH": self.catalog_path,
                "DATALENS_USE_ST": "1" if self.use_sentence_transformers else "0",
                "HF_HUB_OFFLINE": "1",
            },
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments=arguments)
                return _extract_text(result)

    async def _call_http(self, name: str, arguments: dict[str, Any]) -> str:
        import httpx
        from mcp.client.streamable_http import streamable_http_client

        headers = {}
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"

        async with httpx.AsyncClient(headers=headers, timeout=30.0) as client:
            async with streamable_http_client(self.http_url or "", http_client=client) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments=arguments)
                    return _extract_text(result)

    def dispatch(self, name: str, arguments: dict[str, Any]) -> str:
        """Invoke an MCP tool and return the JSON observation string."""
        try:
            coro = (
                self._call_http(name, arguments)
                if self.http_url
                else self._call_stdio(name, arguments)
            )
            obs = asyncio.run(coro)
            if name == "run_sql":
                try:
                    parsed = json.loads(obs)
                    if isinstance(parsed, dict) and "rows" in parsed:
                        self.last_columns = parsed.get("columns", [])
                        self.last_rows = parsed.get("rows", [])
                    elif isinstance(parsed, dict) and "sample_rows" in parsed:
                        self.last_columns = parsed.get("columns", [])
                        self.last_rows = parsed.get("sample_rows", [])
                except json.JSONDecodeError:
                    pass
            return obs
        except Exception as exc:
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})


def _extract_text(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
    return "\n".join(parts) if parts else json.dumps({"error": "Empty MCP tool response"})
