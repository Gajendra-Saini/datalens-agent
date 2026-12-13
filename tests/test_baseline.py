"""Unit tests for the P0 single-shot baseline."""

import json
from pathlib import Path

from datalens.baseline import parse_baseline_response, run_baseline_question
from datalens.llm import FakeLLM, LLMResponse, TokenUsage


def test_parse_baseline_response_strips_markdown_fences() -> None:
    raw = '```json\n{"behavior": "answer", "sql": "SELECT 1", "answer": "One"}\n```'
    parsed = parse_baseline_response(raw)
    assert parsed.behavior == "answer"
    assert parsed.sql == "SELECT 1"


def test_run_baseline_question_uses_full_schema(tmp_path: Path) -> None:
    fake = FakeLLM([
        LLMResponse(
            content=json.dumps({
                "behavior": "answer",
                "sql": "SELECT COUNT(*) FROM orders",
                "answer": "15000",
            }),
            usage=TokenUsage(input_tokens=500, output_tokens=30, latency_ms=120.0),
        )
    ])
    parsed, resp = run_baseline_question(fake, "How many total orders are in the database?")
    assert parsed.behavior == "answer"
    assert parsed.sql == "SELECT COUNT(*) FROM orders"
    assert resp.usage.input_tokens == 500
    assert "lineitem" in fake.calls[0].messages[1].content
    assert "marketing_campaigns" in fake.calls[0].messages[1].content
