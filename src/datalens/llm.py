"""LLMClient interface, Gemini implementation, FakeLLM, and record/replay cache."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    """A tool invocation requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    thought_signature: str | None = None


class Message(BaseModel):
    """A single conversation message."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None


class ToolSpec(BaseModel):
    """JSON-schema description of a callable tool."""

    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class TokenUsage(BaseModel):
    """Token and latency accounting for one LLM call."""

    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0


class LLMRequest(BaseModel):
    """Normalized request passed to any LLMClient."""

    model: str = "gemini-3.5-flash-lite"
    messages: list[Message]
    tools: list[ToolSpec] = Field(default_factory=list)
    temperature: float = 0.0
    max_output_tokens: int = 2048
    response_mime_type: str | None = None


class LLMResponse(BaseModel):
    """Normalized response returned by any LLMClient."""

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    model: str = ""
    cached: bool = False


class CacheMissError(RuntimeError):
    """Raised in replay_only mode when a request is not in the cache."""


class LLMClient(ABC):
    """Abstract interface so models can be swapped or mocked cleanly."""

    @abstractmethod
    def generate(self, request: LLMRequest) -> LLMResponse:
        """Execute a single LLM generation."""


class FakeLLM(LLMClient):
    """Deterministic scripted LLM for unit and trajectory tests."""

    def __init__(
        self,
        responses: Sequence[LLMResponse] | Callable[[LLMRequest], LLMResponse] | None = None,
    ) -> None:
        self._responses = list(responses) if isinstance(responses, Sequence) else None
        self._fn = responses if callable(responses) else None
        self.calls: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        if self._fn is not None:
            return self._fn(request)
        if not self._responses:
            raise IndexError("FakeLLM has no scripted responses remaining.")
        return self._responses.pop(0)


def request_cache_key(request: LLMRequest) -> str:
    """Compute a stable SHA-256 hash for an LLMRequest."""
    payload = request.model_dump(mode="json")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ReplayCacheLLMClient(LLMClient):
    """Wraps an LLMClient with a deterministic disk-backed record/replay cache."""

    def __init__(
        self,
        inner: LLMClient | None,
        cache_dir: Path | str = "eval/cache",
        mode: Literal["replay_only", "record_if_missing", "bypass"] = "record_if_missing",
    ) -> None:
        self.inner = inner
        self.cache_dir = Path(cache_dir)
        self.mode = mode
        if mode != "bypass":
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def generate(self, request: LLMRequest) -> LLMResponse:
        if self.mode == "bypass":
            if self.inner is None:
                raise RuntimeError("No inner LLMClient configured for bypass mode.")
            return self.inner.generate(request)

        key = request_cache_key(request)
        path = self._cache_path(key)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            resp = LLMResponse.model_validate(data["response"])
            resp.cached = True
            return resp

        if self.mode == "replay_only":
            raise CacheMissError(f"Cache miss for request key {key} in replay_only mode.")

        if self.inner is None:
            raise RuntimeError(f"Cache miss for {key} and no inner LLMClient provided.")

        resp = self.inner.generate(request)
        record = {
            "key": key,
            "request": request.model_dump(mode="json"),
            "response": resp.model_dump(mode="json"),
        }
        path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        return resp


class GeminiLLMClient(LLMClient):
    """Gemini implementation backed by the official google-genai SDK."""

    def __init__(
        self,
        api_key: str | None = None,
        min_interval_s: float = 4.2,
        max_retries: int = 5,
        timeout_ms: int = 30_000,
    ) -> None:
        from google import genai
        from google.genai import types

        resolved_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not resolved_key:
            raise ValueError("GEMINI_API_KEY is required for GeminiLLMClient.")
        self._client = genai.Client(
            api_key=resolved_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        self._min_interval_s = min_interval_s
        self._max_retries = max_retries
        self._last_call_ts = 0.0

    def generate(self, request: LLMRequest) -> LLMResponse:
        from google.genai import types

        system_parts = [m.content for m in request.messages if m.role == "system" and m.content]
        system_instruction = "\n\n".join(system_parts) if system_parts else None

        contents: list[types.Content] = []
        for msg in request.messages:
            if msg.role == "system":
                continue
            if msg.role == "user":
                contents.append(
                    types.Content(role="user", parts=[types.Part.from_text(text=msg.content)])
                )
            elif msg.role == "assistant":
                parts: list[types.Part] = []
                if msg.content:
                    parts.append(types.Part.from_text(text=msg.content))
                for tc in msg.tool_calls:
                    fc_part = types.Part.from_function_call(name=tc.name, args=tc.arguments)
                    if tc.thought_signature:
                        fc_part.thought_signature = base64.b64decode(tc.thought_signature)
                    parts.append(fc_part)
                contents.append(types.Content(role="model", parts=parts))
            elif msg.role == "tool":
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_function_response(
                                name=msg.name or "tool",
                                response={"result": msg.content},
                            )
                        ],
                    )
                )

        config_kwargs: dict[str, Any] = {
            "temperature": request.temperature,
            "max_output_tokens": request.max_output_tokens,
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if request.response_mime_type:
            config_kwargs["response_mime_type"] = request.response_mime_type
        if request.tools:
            decls = [
                types.FunctionDeclaration(
                    name=t.name,
                    description=t.description,
                    parameters_json_schema=t.parameters,
                )
                for t in request.tools
            ]
            config_kwargs["tools"] = [types.Tool(function_declarations=decls)]

        from google.genai.errors import ClientError, ServerError

        for attempt in range(self._max_retries + 1):
            elapsed = time.perf_counter() - self._last_call_ts
            if self._last_call_ts > 0 and elapsed < self._min_interval_s:
                time.sleep(self._min_interval_s - elapsed)

            t0 = time.perf_counter()
            try:
                raw = self._client.models.generate_content(
                    model=request.model,
                    contents=contents,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
                self._last_call_ts = time.perf_counter()
                break
            except (ClientError, ServerError) as exc:
                self._last_call_ts = time.perf_counter()
                status = getattr(exc, "code", None)
                is_transient = status in (429, 500, 502, 503, 504) or isinstance(exc, ServerError)
                if not is_transient or attempt >= self._max_retries:
                    raise
                backoff = min(30.0, (2.0**attempt) * 2.0)
                time.sleep(backoff)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        if raw.candidates:
            candidate = raw.candidates[0]
            if candidate.content and candidate.content.parts:
                for idx, part in enumerate(candidate.content.parts):
                    if getattr(part, "text", None):
                        text_chunks.append(part.text)
                    fc = getattr(part, "function_call", None)
                    if fc is not None:
                        sig = getattr(part, "thought_signature", None)
                        sig_b64 = (
                            base64.b64encode(sig).decode("ascii")
                            if isinstance(sig, (bytes, bytearray))
                            else (sig if isinstance(sig, str) else None)
                        )
                        tool_calls.append(
                            ToolCall(
                                id=getattr(fc, "id", None) or f"call_{idx}",
                                name=fc.name,
                                arguments=dict(fc.args or {}),
                                thought_signature=sig_b64,
                            )
                        )

        usage_meta = getattr(raw, "usage_metadata", None)
        usage = TokenUsage(
            input_tokens=getattr(usage_meta, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage_meta, "candidates_token_count", 0) or 0,
            latency_ms=round(latency_ms, 2),
        )
        return LLMResponse(
            content="\n".join(text_chunks),
            tool_calls=tool_calls,
            usage=usage,
            model=request.model,
            cached=False,
        )
