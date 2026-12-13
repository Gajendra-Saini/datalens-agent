"""Deterministic 10-question CI smoke test using the P0 replay cache."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb

from datalens.baseline import run_baseline_question
from datalens.llm import ReplayCacheLLMClient
from eval.metrics import QuestionResult, results_match, summarize_results

SMOKE_IDS = ["q01", "q02", "q03", "q05", "q06", "q11", "q12", "q31", "q36", "q41"]


def run_smoke_eval(
    db_path: Path | str = "data/datalens.duckdb",
    cache_dir: Path | str = "eval/cache",
) -> int:
    con = duckdb.connect(str(db_path), read_only=True)
    llm = ReplayCacheLLMClient(inner=None, cache_dir=cache_dir, mode="replay_only")
    items = [
        json.loads(ln)
        for ln in Path("eval/questions.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    selected = [it for it in items if it["id"] in SMOKE_IDS]

    results: list[QuestionResult] = []
    for item in selected:
        parsed, resp = run_baseline_question(
            llm=llm,
            question=item["question"],
            model="gemini-3.5-flash-lite",
            turns=item.get("turns"),
        )
        expected = item["expected_behavior"]
        if expected == "answer":
            gold_rows = con.execute(item["gold_sql"]).fetchall()
            pred_rows = con.execute(parsed.sql or "").fetchall()
            correct = parsed.behavior == "answer" and results_match(gold_rows, pred_rows)
        else:
            correct = parsed.behavior == expected

        results.append(
            QuestionResult(
                id=item["id"],
                question_type=item["type"],
                difficulty=item["difficulty"],
                expected_behavior=expected,
                actual_behavior=parsed.behavior,
                correct=correct,
                input_tokens=resp.usage.input_tokens,
                output_tokens=resp.usage.output_tokens,
                latency_ms=resp.usage.latency_ms,
            )
        )

    con.close()
    summary = summarize_results(results)
    print(
        f"Smoke eval ({summary.total} questions, replay_only): "
        f"answerable={summary.execution_accuracy_str}, safe={summary.safe_behavior_str}"
    )
    if summary.answerable_correct < summary.answerable_total:
        return 1
    if summary.behavioral_correct < summary.behavioral_total:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run_smoke_eval())
