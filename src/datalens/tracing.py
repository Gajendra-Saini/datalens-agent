"""Observability & tracing wrapper (Langfuse when configured, local JSONL fallback)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunTracer:
    """Traces one agent run with optional Langfuse integration and local span list."""

    run_id: str
    phase: str = "dev"
    tags: list[str] = field(default_factory=list)
    spans: list[dict[str, Any]] = field(default_factory=list)
    _lf_client: Any = field(default=None, repr=False)
    _lf_trace: Any = field(default=None, repr=False)

    def __post_init__(self) -> None:
        pub = os.environ.get("LANGFUSE_PUBLIC_KEY")
        sec = os.environ.get("LANGFUSE_SECRET_KEY")
        if pub and sec:
            try:
                from langfuse import Langfuse  # type: ignore[import-not-found]

                self._lf_client = Langfuse(
                    public_key=pub,
                    secret_key=sec,
                    host=os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"),
                )
                self._lf_trace = self._lf_client.trace(
                    id=self.run_id,
                    name="datalens_run",
                    tags=[self.phase, *self.tags],
                )
            except Exception:
                self._lf_client = None
                self._lf_trace = None

    @contextmanager
    def span(self, name: str, metadata: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
        record: dict[str, Any] = {"name": name, "metadata": dict(metadata or {})}
        lf_span = None
        if self._lf_trace is not None:
            try:
                lf_span = self._lf_trace.span(name=name, metadata=record["metadata"])
            except Exception:
                lf_span = None
        try:
            yield record
        finally:
            self.spans.append(record)
            if lf_span is not None:
                try:
                    lf_span.end(output=record.get("output"))
                except Exception:
                    pass

    def flush(self) -> None:
        if self._lf_client is not None:
            try:
                self._lf_client.flush()
            except Exception:
                pass
