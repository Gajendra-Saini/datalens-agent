"""State schema for the LangGraph DataLens workflow."""

from __future__ import annotations

from typing import Any, Literal, TypedDict


class GraphState(TypedDict, total=False):
    question: str
    turns: list[str]
    intent: Literal["answerable", "ambiguous", "unsafe", "unanswerable"]
    plan: str
    catalog_hits: dict[str, Any]
    sql: str | None
    validation_error: str | None
    estimated_rows: int
    approved: bool | None
    result: dict[str, Any] | None
    error: str | None
    retries: int
    steps: int
    input_tokens: int
    output_tokens: int
    final: dict[str, Any]
