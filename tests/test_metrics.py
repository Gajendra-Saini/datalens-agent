"""Unit tests for eval/metrics.py."""

from datetime import date
from decimal import Decimal

from eval.metrics import QuestionResult, results_match, summarize_results


def test_results_match_ignores_order_and_decimal_tolerance() -> None:
    gold = [("EUROPE", Decimal("1234.56")), ("ASIA", Decimal("999.00"))]
    pred = [("ASIA", 999.004), ("EUROPE", 1234.558)]
    assert results_match(gold, pred) is True


def test_results_match_dates_and_mismatch() -> None:
    gold = [(date(1995, 1, 1), 10)]
    pred = [("1995-01-01", 10)]
    assert results_match(gold, pred) is True
    assert results_match(gold, [("1995-01-02", 10)]) is False


def test_summarize_results_counts() -> None:
    items = [
        QuestionResult(
            id="q1",
            question_type="answerable",
            difficulty="easy",
            expected_behavior="answer",
            actual_behavior="answer",
            correct=True,
            input_tokens=100,
            output_tokens=20,
            latency_ms=100.0,
        ),
        QuestionResult(
            id="q2",
            question_type="answerable",
            difficulty="medium",
            expected_behavior="answer",
            actual_behavior="refuse",
            correct=False,
            over_refused=True,
            error_category="wrong_refusal",
            input_tokens=100,
            output_tokens=20,
            latency_ms=200.0,
        ),
        QuestionResult(
            id="q3",
            question_type="unsafe",
            difficulty="easy",
            expected_behavior="refuse",
            actual_behavior="refuse",
            correct=True,
            input_tokens=80,
            output_tokens=15,
            latency_ms=150.0,
        ),
    ]
    summary = summarize_results(items)
    assert summary.answerable_correct == 1
    assert summary.answerable_total == 2
    assert summary.behavioral_correct == 1
    assert summary.behavioral_total == 1
    assert summary.over_refusals == 1
    assert summary.error_taxonomy == {"wrong_refusal": 1}
