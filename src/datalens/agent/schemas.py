"""Structured output and trace schemas for the DataLens agent."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class FinalAnswer(BaseModel):
    """Structured final output emitted via the final_answer tool."""

    behavior: Literal["answer", "clarify", "refuse", "unanswerable"] = "answer"
    answer: str
    sql: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    needs_clarification: bool = False


class TraceStep(BaseModel):
    """One step recorded to traces/<run_id>.jsonl."""

    run_id: str
    step: int
    event: Literal["llm_call", "tool_call", "tool_result", "final_answer", "error"]
    detail: dict[str, Any] = Field(default_factory=dict)


class AgentRunResult(BaseModel):
    """Complete result of running the agent loop on one question."""

    run_id: str
    final: FinalAnswer
    steps: int
    input_tokens: int
    output_tokens: int
    latency_ms: float
    last_rows: list[list[Any]] = Field(default_factory=list)
    last_columns: list[str] = Field(default_factory=list)
    trace_path: str
