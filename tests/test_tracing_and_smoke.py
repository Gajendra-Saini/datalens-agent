"""Tests for P7 RunTracer and deterministic CI smoke eval."""

from datalens.tracing import RunTracer
from eval.run_smoke import run_smoke_eval


def test_run_tracer_records_local_spans_without_langfuse_keys(monkeypatch) -> None:
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    tracer = RunTracer(run_id="tr_1", phase="p7", tags=["test"])
    with tracer.span("llm_call", {"model": "gemini-3.5-flash-lite"}) as s:
        s["output"] = {"tokens": 100}
    tracer.flush()
    assert len(tracer.spans) == 1
    assert tracer.spans[0]["name"] == "llm_call"
    assert tracer.spans[0]["output"] == {"tokens": 100}


def test_smoke_eval_passes_deterministically() -> None:
    assert run_smoke_eval() == 0
