"""Typed tools and dispatcher for the P1 plain Python agent."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
from pydantic import BaseModel, Field

from datalens.catalog import load_catalog
from datalens.guardrails.db_guard import execute_safe_sql
from datalens.guardrails.pii import extract_pii_columns
from datalens.llm import ToolSpec
from datalens.memory.context_budget import compress_sql_result
from datalens.retrieval import CatalogIndex
from datalens.verify.checks import classify_sql_error, verify_sql_result


class ListTablesArgs(BaseModel):
    """Arguments for list_tables (none required)."""


class DescribeTableArgs(BaseModel):
    table_name: str = Field(..., description="Exact table name to inspect.")


class SearchCatalogArgs(BaseModel):
    query: str = Field(..., description="Natural-language search query for tables and metrics.")
    top_k: int = Field(default=5, ge=1, le=10)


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
        name="search_catalog",
        description=(
            "Semantic search over the data catalog. Returns the top matching tables "
            "with their columns, descriptions, PII flags, and business glossary."
        ),
        parameters=SearchCatalogArgs.model_json_schema(),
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
        max_cells: int = 500,
        timeout_s: float = 5.0,
        compress_results: bool = True,
        use_sentence_transformers: bool = False,
    ) -> None:
        self.db_path = Path(db_path)
        self.catalog_path = str(catalog_path)
        self.catalog = load_catalog(catalog_path)
        self.pii_columns = extract_pii_columns(self.catalog)
        self.max_rows = max_rows
        self.max_cells = max_cells
        self.timeout_s = timeout_s
        self.compress_results = compress_results
        self._use_st = use_sentence_transformers
        self._catalog_index: CatalogIndex | None = None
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

    def search_catalog(self, query: str, top_k: int = 5) -> dict[str, Any]:
        if self._catalog_index is None:
            self._catalog_index = CatalogIndex(
                catalog_path=self.catalog_path,
                use_sentence_transformers=self._use_st,
            )
        return self._catalog_index.search(query=query, top_k=top_k)

    def run_sql(self, sql: str) -> dict[str, Any]:
        result = execute_safe_sql(
            db_path=self.db_path,
            sql=sql,
            pii_columns=self.pii_columns,
            max_rows=self.max_rows,
            max_cells=self.max_cells,
            timeout_s=self.timeout_s,
        )
        self.last_columns = result["columns"]
        self.last_rows = result["rows"]
        v_report = verify_sql_result(
            columns=result["columns"],
            rows=result["rows"],
            truncated=result["truncated"],
        )
        if self.compress_results and len(result["rows"]) > 5:
            out = compress_sql_result(
                columns=result["columns"],
                rows=result["rows"],
                sample_size=5,
                total_row_count=result["row_count"],
            )
            out["verification_warnings"] = v_report.warnings
            return out
        result["verification_warnings"] = v_report.warnings
        return result

    def dispatch(self, name: str, arguments: dict[str, Any]) -> str:
        """Validate arguments, run the tool, and return JSON observation string."""
        try:
            if name == "list_tables":
                ListTablesArgs.model_validate(arguments)
                return json.dumps(self.list_tables())
            if name == "describe_table":
                args = DescribeTableArgs.model_validate(arguments)
                return json.dumps(self.describe_table(args.table_name))
            if name == "search_catalog":
                args = SearchCatalogArgs.model_validate(arguments)
                return json.dumps(self.search_catalog(args.query, top_k=args.top_k))
            if name == "run_sql":
                args = RunSqlArgs.model_validate(arguments)
                return json.dumps(self.run_sql(args.sql))
            return json.dumps({"error": f"Unknown tool {name!r}."})
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            return json.dumps({"error": msg, "hint": classify_sql_error(msg)})


def _json_safe(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    return str(val)
