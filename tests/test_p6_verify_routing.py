"""Unit tests for P6 verification, self-correction hints, and model routing."""

from datalens.llm import FakeLLM, LLMRequest, LLMResponse, Message
from datalens.routing import RoutedLLMClient, RoutingConfig, cost_per_correct_answer
from datalens.verify.checks import classify_sql_error, verify_sql_result


def test_verify_sql_result_catches_empty_nulls_and_truncation() -> None:
    empty = verify_sql_result(["a"], [])
    assert empty.ok is False
    assert "0 rows" in empty.warnings[0]

    nulls = verify_sql_result(
        ["id", "notes"], [[1, None], [2, None], [3, None], [4, None], [5, "x"]]
    )
    assert nulls.ok is False
    assert "NULL" in nulls.warnings[0]

    trunc = verify_sql_result(["id"], [[1], [2]], truncated=True)
    assert trunc.ok is False
    assert "truncated" in trunc.warnings[0]

    good = verify_sql_result(["id", "total"], [[1, 100.0], [2, 200.0]], truncated=False)
    assert good.ok is True


def test_classify_sql_error_returns_specific_hints() -> None:
    assert "search_catalog" in classify_sql_error(
        "Catalog Error: Table with name foo does not exist"
    )
    assert "describe_table" in classify_sql_error("Binder Error: Referenced column bar not found")
    assert "syntax" in classify_sql_error("Parser Error: syntax error at or near")
    assert "safety/PII" in classify_sql_error("SQLPolicyError: Access to PII column blocked")


def test_model_routing_and_cost_per_correct() -> None:
    fake = FakeLLM([LLMResponse(content="ok"), LLMResponse(content="ok2")])
    router = RoutedLLMClient(
        fake,
        RoutingConfig(fast_model="fast-m", strong_model="strong-m"),
    )
    req = LLMRequest(messages=[Message(role="user", content="hi")])
    router.generate_routed(req, difficulty="easy", retry_count=0)
    router.generate_routed(req, difficulty="medium", retry_count=1)
    assert router.routes_used == ["fast-m", "strong-m"]
    assert cost_per_correct_answer(100_000, 10_000, correct_count=14) > 0.0
