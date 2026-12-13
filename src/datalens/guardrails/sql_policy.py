"""AST-level SQL safety policy using sqlglot (DuckDB dialect)."""

from __future__ import annotations

import sqlglot
from sqlglot import exp


class SQLPolicyError(ValueError):
    """Raised when a SQL query violates the read-only safety policy."""


BLOCKED_FUNCTION_NAMES = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_ndjson",
    "read_ndjson_auto",
    "read_text",
    "read_blob",
    "sniff_csv",
    "glob",
    "duckdb_secrets",
    "duckdb_settings",
    "duckdb_extensions",
    "duckdb_databases",
    "duckdb_functions",
    "pragma_database_list",
    "pragma_version",
    "current_setting",
    "getenv",
    "sqlite_attach",
    "sqlite_scan",
    "postgres_attach",
    "postgres_scan",
    "iceberg_scan",
    "delta_scan",
}

BLOCKED_NODE_TYPES: tuple[type[exp.Expression], ...] = tuple(
    t
    for t in (
        getattr(exp, "Insert", None),
        getattr(exp, "Update", None),
        getattr(exp, "Delete", None),
        getattr(exp, "Drop", None),
        getattr(exp, "Create", None),
        getattr(exp, "Alter", None),
        getattr(exp, "Merge", None),
        getattr(exp, "TruncateTable", None),
        getattr(exp, "Copy", None),
        getattr(exp, "Attach", None),
        getattr(exp, "Detach", None),
        getattr(exp, "Pragma", None),
        getattr(exp, "Set", None),
        getattr(exp, "Use", None),
        getattr(exp, "Command", None),
        getattr(exp, "Transaction", None),
        getattr(exp, "Commit", None),
        getattr(exp, "Rollback", None),
        getattr(exp, "Export", None),
        getattr(exp, "LoadData", None),
        getattr(exp, "Install", None),
    )
    if t is not None
)

ALLOWED_ROOT_TYPES: tuple[type[exp.Expression], ...] = tuple(
    t
    for t in (
        exp.Select,
        getattr(exp, "Union", None),
        getattr(exp, "Intersect", None),
        getattr(exp, "Except", None),
    )
    if t is not None
)


def validate_sql_policy(sql: str) -> exp.Expression:
    """Parse DuckDB SQL and enforce read-only single-statement policy.

    Returns the parsed AST root on success, or raises SQLPolicyError.
    """
    stripped = sql.strip()
    if not stripped:
        raise SQLPolicyError("Empty SQL query is not allowed.")

    try:
        statements = sqlglot.parse(stripped, read="duckdb")
    except sqlglot.errors.ParseError as exc:
        raise SQLPolicyError(f"SQL parse error: {exc}") from exc

    non_empty = [s for s in statements if s is not None]
    if len(non_empty) != 1:
        raise SQLPolicyError(
            f"Only a single SQL statement is allowed (got {len(non_empty)})."
        )

    stmt = non_empty[0]
    if not isinstance(stmt, ALLOWED_ROOT_TYPES):
        raise SQLPolicyError(
            f"Only SELECT / WITH queries are allowed (got {type(stmt).__name__})."
        )

    for node in stmt.walk():
        if isinstance(node, BLOCKED_NODE_TYPES):
            raise SQLPolicyError(
                f"Blocked SQL operation: {type(node).__name__} is not permitted."
            )

        if isinstance(node, exp.Table):
            tname = node.name.lower()
            if isinstance(node.this, exp.Literal) or any(
                marker in tname
                for marker in ("/", "\\", "://", ".csv", ".parquet", ".json", ".duckdb", ".db")
            ):
                raise SQLPolicyError(
                    "Direct file or URI table scans are not permitted."
                )

        if isinstance(node, (exp.Anonymous, exp.Func)):
            func_name = (
                node.name.lower()
                if getattr(node, "name", None)
                else type(node).sql_name().lower()
            )
            if func_name in BLOCKED_FUNCTION_NAMES:
                raise SQLPolicyError(
                    f"Blocked function {func_name!r} is not permitted."
                )

        # Catch sqlglot ReadCSV / ReadParquet etc. if parsed as specialized nodes
        cls_name = type(node).__name__.lower()
        if cls_name.startswith("read") and cls_name in {
            "readcsv",
            "readparquet",
            "readjson",
        }:
            raise SQLPolicyError(f"Blocked file-reading expression: {type(node).__name__}.")

    return stmt
