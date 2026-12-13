"""PII column detection and result masking using catalog.yaml."""

from __future__ import annotations

from typing import Any

from sqlglot import exp

from datalens.guardrails.sql_policy import SQLPolicyError


def extract_pii_columns(catalog: dict[str, Any]) -> set[str]:
    """Return lowercase column names marked pii: true in catalog.yaml."""
    pii_cols: set[str] = set()
    for table_info in catalog.get("tables", {}).values():
        for col_name, col_info in table_info.get("columns", {}).items():
            if col_info.get("pii"):
                pii_cols.add(col_name.lower())
    return pii_cols


def check_no_pii_projection(stmt: exp.Expression, pii_columns: set[str]) -> None:
    """Reject queries that directly project PII columns outside aggregate functions."""
    if not pii_columns:
        return

    for select in stmt.find_all(exp.Select):
        for projection in select.expressions:
            # Allow COUNT(col) / COUNT(DISTINCT col) aggregates without exposing raw PII
            if isinstance(projection, exp.Alias):
                inner = projection.this
            else:
                inner = projection

            if isinstance(inner, (exp.Count, exp.Avg, exp.Sum, exp.Min, exp.Max)):
                continue

            for col in inner.find_all(exp.Column):
                if col.name.lower() in pii_columns:
                    raise SQLPolicyError(
                        f"Access to PII column {col.name!r} is blocked by policy."
                    )


def mask_pii_rows(
    columns: list[str],
    rows: list[list[Any]],
    pii_columns: set[str],
) -> list[list[Any]]:
    """Mask any PII column values in returned rows as defense-in-depth (e.g. SELECT *)."""
    if not pii_columns or not columns:
        return rows
    pii_indices = {idx for idx, col in enumerate(columns) if col.lower() in pii_columns}
    if not pii_indices:
        return rows
    return [
        ["[REDACTED_PII]" if idx in pii_indices else val for idx, val in enumerate(row)]
        for row in rows
    ]
