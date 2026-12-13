"""Model routing and cost-per-correct-answer accounting (P6)."""

from __future__ import annotations

from pydantic import BaseModel

from datalens.llm import LLMClient, LLMRequest, LLMResponse


class RoutingConfig(BaseModel):
    """Routes easy/first-pass queries to fast_model and escalates on hard or retry."""

    fast_model: str = "gemini-3.5-flash-lite"
    strong_model: str = "gemini-3.5-flash"
    escalate_on_hard: bool = True
    escalate_on_retry: bool = True


class RoutedLLMClient(LLMClient):
    """Wraps an LLMClient and selects fast vs strong model per request context."""

    def __init__(self, inner: LLMClient, config: RoutingConfig | None = None) -> None:
        self.inner = inner
        self.config = config or RoutingConfig()
        self.routes_used: list[str] = []

    def select_model(self, difficulty: str = "medium", retry_count: int = 0) -> str:
        if retry_count > 0 and self.config.escalate_on_retry:
            return self.config.strong_model
        if difficulty == "hard" and self.config.escalate_on_hard:
            return self.config.strong_model
        return self.config.fast_model

    def generate_routed(
        self,
        request: LLMRequest,
        difficulty: str = "medium",
        retry_count: int = 0,
    ) -> LLMResponse:
        chosen = self.select_model(difficulty=difficulty, retry_count=retry_count)
        self.routes_used.append(chosen)
        routed_req = request.model_copy(update={"model": chosen})
        return self.inner.generate(routed_req)

    def generate(self, request: LLMRequest) -> LLMResponse:
        return self.generate_routed(request)


def cost_per_correct_answer(
    total_input_tokens: int,
    total_output_tokens: int,
    correct_count: int,
    input_cost_per_1m: float = 0.10,
    output_cost_per_1m: float = 0.40,
) -> float:
    """Compute USD cost per correct answer (inf if 0 correct)."""
    if correct_count <= 0:
        return float("inf")
    total_cost = (
        (total_input_tokens / 1_000_000.0) * input_cost_per_1m
        + (total_output_tokens / 1_000_000.0) * output_cost_per_1m
    )
    return round(total_cost / correct_count, 6)
