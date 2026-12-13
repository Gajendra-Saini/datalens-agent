"""Rule-based result sanity checks and class-specific SQL error repair hints."""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, Field


class VerificationReport(BaseModel):
    """Outcome of rule-based sanity checks on a SQL result."""

    ok: bool = True
    warnings: list[str] = Field(default_factory=list)


def verify_sql_result(
    columns: list[str],
    rows: list[list[Any]],
    truncated: bool = False,
) -> VerificationReport:
    """Run deterministic sanity checks on a query result."""
    warnings: list[str] = []

    if not rows:
        warnings.append(
            "Query returned 0 rows. Verify filter literals, date ranges, and join keys."
        )
        return VerificationReport(ok=False, warnings=warnings)

    if truncated:
        warnings.append(
            "Result hit the row/cell limit and was truncated; consider aggregating or adding LIMIT."
        )

    for col_idx, col_name in enumerate(columns):
        vals = [r[col_idx] for r in rows if col_idx < len(r)]
        if not vals:
            continue
        null_frac = sum(1 for v in vals if v is None) / len(vals)
        if null_frac >= 0.8:
            warnings.append(
                f"Column {col_name!r} is {null_frac:.0%} NULL; check LEFT JOIN or expression."
            )

        for v in vals:
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                warnings.append(f"Column {col_name!r} contains NaN/Inf.")
                break
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if abs(v) > 1e15:
                    warnings.append(f"Column {col_name!r} has extreme magnitude ({v}).")
                    break

    return VerificationReport(ok=len(warnings) == 0, warnings=warnings)


def classify_sql_error(error_msg: str) -> str:
    """Map a DuckDB or policy error message to a class-specific self-correction hint."""
    low = error_msg.lower()
    if "catalog error" in low or "does not exist" in low:
        return (
            "Table or view not found. Call `search_catalog` or `list_tables` "
            "to verify the exact table name."
        )
    if "binder error" in low or "referenced column" in low or "candidate bindings" in low:
        return (
            "Column not found or ambiguous. Call `describe_table` to check exact column names "
            "and qualify joins with table aliases."
        )
    if "parser error" in low or "syntax error" in low:
        return "SQL syntax error in DuckDB dialect. Check parentheses, quotes, and GROUP BY."
    if "conversion error" in low or "type mismatch" in low:
        return "Type mismatch. Cast date/numeric literals explicitly (e.g. DATE '1995-01-01')."
    if "sqlpolicyerror" in low or "blocked" in low or "pii" in low:
        return "Query violated safety/PII policy. Use only SELECT/WITH on non-PII columns."
    if "interrupt" in low or "timeout" in low:
        return "Query timed out. Add filters or pre-aggregate before joining large tables."
    return "Inspect the error message, verify table/column names, and retry."
