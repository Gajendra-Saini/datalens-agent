"""Run-level budget guard for steps, tokens, wall-clock seconds, and cost."""

from __future__ import annotations

import time

from pydantic import BaseModel


class BudgetConfig(BaseModel):
    """Limits enforced on every agent run."""

    max_steps: int = 8
    max_tokens: int = 50_000
    max_seconds: float = 60.0
    max_cost_usd: float = 0.25
    input_cost_per_1m: float = 0.10
    output_cost_per_1m: float = 0.40


class BudgetExceededError(RuntimeError):
    """Raised or returned when a run exceeds its allocated budget."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class BudgetTracker:
    """Tracks resource consumption for a single agent run."""

    def __init__(self, config: BudgetConfig | None = None) -> None:
        self.config = config or BudgetConfig()
        self.start_time = time.perf_counter()
        self.steps = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @property
    def elapsed_seconds(self) -> float:
        return time.perf_counter() - self.start_time

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def estimated_cost_usd(self) -> float:
        return (
            (self.input_tokens / 1_000_000.0) * self.config.input_cost_per_1m
            + (self.output_tokens / 1_000_000.0) * self.config.output_cost_per_1m
        )

    def record_step(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.steps += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens

    def check(self) -> str | None:
        """Return a violation reason string if any budget limit is exceeded, else None."""
        if self.steps > self.config.max_steps:
            return f"step_limit ({self.steps} > {self.config.max_steps})"
        if self.total_tokens > self.config.max_tokens:
            return f"token_limit ({self.total_tokens} > {self.config.max_tokens})"
        if self.elapsed_seconds > self.config.max_seconds:
            return f"time_limit ({self.elapsed_seconds:.1f}s > {self.config.max_seconds}s)"
        if self.estimated_cost_usd > self.config.max_cost_usd:
            return f"cost_limit (${self.estimated_cost_usd:.4f} > ${self.config.max_cost_usd:.4f})"
        return None
