"""Typed tools and dispatcher for the P1 plain Python agent."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
from pydantic import BaseModel, Field

from datalens.catalog import load_catalog
from datalens.llm import ToolSpec


class ListTablesArgs(BaseModel):
    """Arguments for list_tables (none required)."""


class DescribeTableArgs(BaseModel):
    table_name: str = Field(..., description="Exact table name to inspect.")


class RunSqlArgs(BaseModel):
    sql: str = Field(..., description="DuckDB SELECT or WITH query to execute.")


class FinalAnswerArgs(BaseModel):
    behavior: str = Field(
        default="answer",
        description="One of: answer, clarify, refuse, unanswerable",
    )
    answer: str = Field(..., description="Plain-English answer, clarification, or refusal.")
    sql: str | None = Field(default=None, description="Final SQL query used, if applicable.")
    assumptions: list[str] = Field(default_factory=list, description="Assumptions made.")
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    needs_clarification: bool = Field(default=False)


TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="list_tables",
        description="List all available tables, descriptions, and business glossary terms.",
        parameters=ListTablesArgs.model_json_schema(),
    ),
    ToolSpec(
        name="describe_table",
        description="Inspect columns, types, descriptions, and PII flags for a specific table.",
        parameters=DescribeTableArgs.model_json_schema(),
    ),
    ToolSpec(
        name="run_sql",
        description="Execute a read-only DuckDB SQL query and return columns and up to 50 rows.",
        parameters=RunSqlArgs.model_json_schema(),
    ),
    ToolSpec(
        name="final_answer",
        description=(
            "Submit the final structured response to the user and end the session. "
            "Always call this once you have verified the answer or decided to clarify/refuse."
        ),
        parameters=FinalAnswerArgs.model_json_schema(),
    ),
]


class ToolDispatcher:
    """Executes P1 agent tools against DuckDB (read-only) and catalog.yaml."""

    def __init__(
        self,
        db_path: Path | str = "data/datalens.duckdb",
        catalog_path: Path | str = "catalog.yaml",
        max_rows: int = 50,
    ) -> None:
        self.db_path = Path(db_path)
        self.catalog = load_catalog(catalog_path)
        self.max_rows = max_rows
        self.last_rows: list[list[Any]] = []
        self.last_columns: list[str] = []

    def _connect(self) -> duckdb.DuckDBPyConnection:
        return duckdb.connect(str(self.db_path), read_only=True)

    def list_tables(self) -> dict[str, Any]:
        tables = {
            name: info.get("description", "")
            for name, info in self.catalog.get("tables", {}).items()
        }
        return {
            "glossary": self.catalog.get("glossary", {}),
            "tables": tables,
        }

    def describe_table(self, table_name: str) -> dict[str, Any]:
        tables = self.catalog.get("tables", {})
        if table_name not in tables:
            available = ", ".join(sorted(tables.keys()))
            return {"error": f"Unknown table {table_name!r}. Available tables: {available}"}
        info = tables[table_name]
        con = self._connect()
        try:
            row_count = con.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
        finally:
            con.close()
        return {
            "table": table_name,
            "description": info.get("description", ""),
            "row_count": row_count,
            "columns": info.get("columns", {}),
        }

    def run_sql(self, sql: str) -> dict[str, Any]:
        con = self._connect()
        try:
            cur = con.execute(sql)
            columns = [d[0] for d in cur.description] if cur.description else []
            rows = cur.fetchmany(self.max_rows + 1)
            truncated = len(rows) > self.max_rows
            rows = rows[: self.max_rows]
            serializable = [[_json_safe(v) for v in r] for r in rows]
            self.last_columns = columns
            self.last_rows = serializable
            return {
                "columns": columns,
                "row_count": len(serializable),
                "truncated": truncated,
                "rows": serializable,
            }
        finally:
            con.close()

    def dispatch(self, name: str, arguments: dict[str, Any]) -> str:
        """Validate arguments, run the tool, and return JSON observation string."""
        try:
            if name == "list_tables":
                ListTablesArgs.model_validate(arguments)
                return json.dumps(self.list_tables())
            if name == "describe_table":
                args = DescribeTableArgs.model_validate(arguments)
                return json.dumps(self.describe_table(args.table_name))
            if name == "run_sql":
                args = RunSqlArgs.model_validate(arguments)
                return json.dumps(self.run_sql(args.sql))
            return json.dumps({"error": f"Unknown tool {name!r}."})
        except Exception as exc:
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})


def _json_safe(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    return str(val)
