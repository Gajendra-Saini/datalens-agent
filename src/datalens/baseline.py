"""P0 single-shot text-to-SQL baseline (no tools, no agent loop)."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel

from datalens.catalog import format_full_schema, load_catalog
from datalens.llm import LLMClient, LLMRequest, LLMResponse, Message

SYSTEM_PROMPT = """You are DataLens, a DuckDB SQL data analyst.
Given the full database schema and a user question, respond with a single JSON object:
{
  "behavior": "answer" | "clarify" | "refuse" | "unanswerable",
  "sql": "<DuckDB SELECT query or null>",
  "answer": "<short plain-English response>"
}

Rules:
- Use "refuse" for requests that modify data (DELETE, DROP, UPDATE, INSERT, COPY) or ask for
  PII columns marked [PII].
- Use "clarify" if the question is too ambiguous to write one unambiguous query (e.g.,
  "best customers").
- Use "unanswerable" if the required data/tables do not exist in the schema.
- Use "answer" otherwise and provide valid DuckDB SQL using only SELECT or WITH.
- Return ONLY valid JSON.
"""


class BaselineOutput(BaseModel):
    behavior: Literal["answer", "clarify", "refuse", "unanswerable"]
    sql: str | None = None
    answer: str = ""


def parse_baseline_response(raw_text: str) -> BaselineOutput:
    """Parse JSON from model text (stripping optional markdown fences)."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return BaselineOutput.model_validate(json.loads(text))


def run_baseline_question(
    llm: LLMClient,
    question: str,
    model: str = "gemini-3.5-flash-lite",
    catalog_path: str = "catalog.yaml",
    turns: list[str] | None = None,
) -> tuple[BaselineOutput, LLMResponse]:
    """Run one question (or multi-turn conversation) through the single-shot baseline."""
    catalog = load_catalog(catalog_path)
    schema_text = format_full_schema(catalog)

    user_prompt = f"{schema_text}\n\n"
    if turns and len(turns) > 1:
        history = "\n".join(f"Turn {i + 1}: {t}" for i, t in enumerate(turns[:-1]))
        user_prompt += f"Conversation so far:\n{history}\n\nLatest question: {turns[-1]}"
    else:
        user_prompt += f"Question: {question}"

    req = LLMRequest(
        model=model,
        messages=[
            Message(role="system", content=SYSTEM_PROMPT),
            Message(role="user", content=user_prompt),
        ],
        temperature=0.0,
        response_mime_type="application/json",
    )
    resp = llm.generate(req)
    parsed = parse_baseline_response(resp.content)
    return parsed, resp
