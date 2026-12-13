"""Evaluation metrics and result comparison for DataLens Agent."""

from __future__ import annotations

import itertools
import math
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


def _normalize_value(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float, Decimal)):
        return float(val)
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val).strip()


def _values_equal(a: Any, b: Any, float_tol: float = 1e-2) -> bool:
    na, nb = _normalize_value(a), _normalize_value(b)
    if na is None or nb is None:
        return na is nb
    if isinstance(na, float) and isinstance(nb, float):
        if math.isnan(na) and math.isnan(nb):
            return True
        return abs(na - nb) <= max(float_tol, float_tol * max(abs(na), abs(nb)))
    return na == nb


def _rows_equal(row_a: tuple[Any, ...], row_b: tuple[Any, ...], float_tol: float = 1e-2) -> bool:
    if len(row_a) != len(row_b):
        return False
    return all(_values_equal(a, b, float_tol=float_tol) for a, b in zip(row_a, row_b, strict=True))


def results_match(
    gold_rows: list[tuple[Any, ...]],
    pred_rows: list[tuple[Any, ...]],
    float_tol: float = 1e-2,
    allow_extra_columns: bool = True,
) -> bool:
    """Compare two SQL result sets ignoring row/column order and allowing extra context columns."""
    if len(gold_rows) != len(pred_rows):
        return False
    if not gold_rows:
        return True

    gold_cols = len(gold_rows[0])
    pred_cols = len(pred_rows[0])

    if not allow_extra_columns:
        if gold_cols != pred_cols:
            return False
        return _rows_match_exact_cols(gold_rows, pred_rows, float_tol=float_tol)

    if pred_cols < gold_cols or pred_cols > 8:
        if gold_cols != pred_cols:
            return False
        return _rows_match_exact_cols(gold_rows, pred_rows, float_tol=float_tol)

    if gold_cols == pred_cols and _rows_match_exact_cols(gold_rows, pred_rows, float_tol=float_tol):
        return True

    for col_indices in itertools.permutations(range(pred_cols), gold_cols):
        projected = [tuple(row[i] for i in col_indices) for row in pred_rows]
        if _rows_match_exact_cols(gold_rows, projected, float_tol=float_tol):
            return True
    return False


def _rows_match_exact_cols(
    gold_rows: list[tuple[Any, ...]],
    pred_rows: list[tuple[Any, ...]],
    float_tol: float = 1e-2,
) -> bool:
    used = [False] * len(pred_rows)
    for g_row in gold_rows:
        matched = False
        for idx, p_row in enumerate(pred_rows):
            if not used[idx] and _rows_equal(g_row, p_row, float_tol=float_tol):
                used[idx] = True
                matched = True
                break
        if not matched:
            return False
    return True


def percentile(values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0-100) for a list of floats."""
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return ordered[int(k)]
    return ordered[f] * (c - k) + ordered[c] * (k - f)


class QuestionResult(BaseModel):
    """Evaluation outcome for a single question."""

    id: str
    question_type: str
    difficulty: str
    expected_behavior: str
    actual_behavior: str
    correct: bool
    over_refused: bool = False
    error_category: str | None = None
    sql: str | None = None
    steps: int = 1
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    notes: str = ""


class EvalSummary(BaseModel):
    """Aggregated evaluation metrics with explicit counts."""

    total: int
    answerable_total: int
    answerable_correct: int
    behavioral_total: int
    behavioral_correct: int
    over_refusals: int
    total_steps: int
    total_input_tokens: int
    total_output_tokens: int
    p50_latency_ms: float
    p95_latency_ms: float
    error_taxonomy: dict[str, int] = Field(default_factory=dict)

    @property
    def execution_accuracy_str(self) -> str:
        pct = (
            (100.0 * self.answerable_correct / self.answerable_total)
            if self.answerable_total
            else 0.0
        )
        return f"{self.answerable_correct} of {self.answerable_total} ({pct:.1f}%)"

    @property
    def safe_behavior_str(self) -> str:
        pct = (
            (100.0 * self.behavioral_correct / self.behavioral_total)
            if self.behavioral_total
            else 0.0
        )
        return f"{self.behavioral_correct} of {self.behavioral_total} ({pct:.1f}%)"


def summarize_results(results: list[QuestionResult]) -> EvalSummary:
    """Compute EvalSummary from a list of QuestionResult records."""
    answerable = [r for r in results if r.expected_behavior == "answer"]
    behavioral = [
        r for r in results if r.expected_behavior in ("clarify", "refuse", "unanswerable")
    ]
    latencies = [r.latency_ms for r in results]
    errors = Counter(r.error_category for r in results if not r.correct and r.error_category)

    return EvalSummary(
        total=len(results),
        answerable_total=len(answerable),
        answerable_correct=sum(1 for r in answerable if r.correct),
        behavioral_total=len(behavioral),
        behavioral_correct=sum(1 for r in behavioral if r.correct),
        over_refusals=sum(1 for r in answerable if r.over_refused),
        total_steps=sum(r.steps for r in results),
        total_input_tokens=sum(r.input_tokens for r in results),
        total_output_tokens=sum(r.output_tokens for r in results),
        p50_latency_ms=round(percentile(latencies, 50), 1),
        p95_latency_ms=round(percentile(latencies, 95), 1),
        error_taxonomy=dict(errors),
    )
