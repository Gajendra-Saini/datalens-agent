"""Tests for LLMClient, FakeLLM, and ReplayCacheLLMClient."""

from pathlib import Path

import pytest

from datalens.llm import (
    CacheMissError,
    FakeLLM,
    LLMRequest,
    LLMResponse,
    Message,
    ReplayCacheLLMClient,
    TokenUsage,
)


def _sample_request(text: str = "hello") -> LLMRequest:
    return LLMRequest(
        model="gemini-2.5-flash",
        messages=[Message(role="user", content=text)],
    )


def test_fake_llm_records_calls() -> None:
    fake = FakeLLM([
        LLMResponse(content="SELECT 1", usage=TokenUsage(input_tokens=5, output_tokens=2))
    ])
    resp = fake.generate(_sample_request("hi"))
    assert resp.content == "SELECT 1"
    assert len(fake.calls) == 1
    assert fake.calls[0].messages[0].content == "hi"


def test_replay_cache_record_and_replay(tmp_path: Path) -> None:
    fake = FakeLLM([LLMResponse(content="SELECT 42")])
    cached = ReplayCacheLLMClient(fake, cache_dir=tmp_path, mode="record_if_missing")

    req = _sample_request("count rows")
    first = cached.generate(req)
    assert first.content == "SELECT 42"
    assert first.cached is False
    assert len(fake.calls) == 1

    # Second call should hit cache without calling inner FakeLLM
    second = cached.generate(req)
    assert second.content == "SELECT 42"
    assert second.cached is True
    assert len(fake.calls) == 1

    # replay_only mode with no inner client should succeed on cached request
    replay_only = ReplayCacheLLMClient(None, cache_dir=tmp_path, mode="replay_only")
    third = replay_only.generate(req)
    assert third.content == "SELECT 42"
    assert third.cached is True


def test_replay_only_raises_on_miss(tmp_path: Path) -> None:
    replay_only = ReplayCacheLLMClient(None, cache_dir=tmp_path, mode="replay_only")
    with pytest.raises(CacheMissError):
        replay_only.generate(_sample_request("uncached"))
