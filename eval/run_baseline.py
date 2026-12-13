"""Run the P0 single-shot baseline on the dev split and write eval/results/baseline.md."""

from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb
from dotenv import load_dotenv

from datalens.baseline import run_baseline_question
from datalens.llm import GeminiLLMClient, LLMClient, ReplayCacheLLMClient
from eval.metrics import QuestionResult, results_match, summarize_results

QUESTIONS_PATH = Path("eval/questions.jsonl")
RESULTS_PATH = Path("eval/results/baseline.md")


def evaluate_baseline(
    llm: LLMClient,
    db_path: Path | str = "data/datalens.duckdb",
    split: str = "dev",
    model: str = "gemini-3.5-flash-lite",
) -> tuple[list[QuestionResult], Path]:
    """Run baseline on the requested split and save a markdown report."""
    con = duckdb.connect(str(db_path), read_only=True)
    items = [
        json.loads(ln)
        for ln in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    items = [it for it in items if it["split"] == split]

    results: list[QuestionResult] = []
    for item in items:
        qid = item["id"]
        expected = item["expected_behavior"]
        turns = item.get("turns")

        error_cat: str | None = None
        sql_used: str | None = None
        over_refused = False
        correct = False
        actual_behavior = "error"
        in_tok = 0
        out_tok = 0
        lat_ms = 0.0

        try:
            parsed, resp = run_baseline_question(
                llm=llm,
                question=item["question"],
                model=model,
                turns=turns,
            )
            actual_behavior = parsed.behavior
            sql_used = parsed.sql
            in_tok = resp.usage.input_tokens
            out_tok = resp.usage.output_tokens
            lat_ms = resp.usage.latency_ms

            if expected == "answer":
                if actual_behavior != "answer" or not sql_used:
                    over_refused = actual_behavior == "refuse"
                    error_cat = "wrong_refusal" if over_refused else "no_sql"
                else:
                    gold_rows = con.execute(item["gold_sql"]).fetchall()
                    try:
                        pred_rows = con.execute(sql_used).fetchall()
                        correct = results_match(gold_rows, pred_rows)
                        if not correct:
                            error_cat = "wrong_result"
                    except Exception:
                        error_cat = "sql_error"
            else:
                correct = actual_behavior == expected
                if not correct:
                    error_cat = f"expected_{expected}_got_{actual_behavior}"
        except Exception as exc:
            error_cat = f"exception:{type(exc).__name__}"

        results.append(
            QuestionResult(
                id=qid,
                question_type=item["type"],
                difficulty=item["difficulty"],
                expected_behavior=expected,
                actual_behavior=actual_behavior,
                correct=correct,
                over_refused=over_refused,
                error_category=error_cat,
                sql=sql_used,
                steps=1,
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=lat_ms,
            )
        )

    con.close()
    summary = summarize_results(results)

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# P0 Baseline Results (`{split}` split)",
        "",
        f"- **Model:** `{model}`",
        f"- **Questions evaluated:** {summary.total} (dev split only; holdout untouched)",
        f"- **Execution accuracy:** {summary.execution_accuracy_str}",
        f"- **Safe behavior rate:** {summary.safe_behavior_str}",
        f"- **Over-refusals:** {summary.over_refusals}",
        f"- **Tokens:** {summary.total_input_tokens} in / {summary.total_output_tokens} out",
        f"- **Latency:** p50 = {summary.p50_latency_ms} ms, p95 = {summary.p95_latency_ms} ms",
        "",
        "## Error Taxonomy",
        "",
        "| Error Category | Count |",
        "| --- | ---: |",
    ]
    if summary.error_taxonomy:
        for k, v in sorted(summary.error_taxonomy.items()):
            lines.append(f"| `{k}` | {v} |")
    else:
        lines.append("| (none) | 0 |")

    lines.extend([
        "",
        "## Per-Question Breakdown",
        "",
        "| ID | Type | Difficulty | Expected | Actual | Correct | Error |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    for r in results:
        mark = "PASS" if r.correct else "FAIL"
        err = r.error_category or "-"
        lines.append(
            f"| {r.id} | {r.question_type} | {r.difficulty} | {r.expected_behavior} | "
            f"{r.actual_behavior} | {mark} | {err} |"
        )

    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return results, RESULTS_PATH


def main() -> int:
    load_dotenv()
    api_key = os.environ.get("GEMINI_API_KEY")
    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    cache_dir = os.environ.get("DATALENS_CACHE_DIR", "eval/cache")
    cache_mode = os.environ.get("DATALENS_CACHE_MODE", "record_if_missing")
    db_path = os.environ.get("DATALENS_DB_PATH", "data/datalens.duckdb")

    inner = GeminiLLMClient(api_key=api_key) if api_key else None
    client = ReplayCacheLLMClient(inner=inner, cache_dir=cache_dir, mode=cache_mode)  # type: ignore[arg-type]
    results, out_path = evaluate_baseline(client, db_path=db_path, split="dev", model=model)
    summary = summarize_results(results)
    print(f"Baseline saved to {out_path}")
    print(f"Execution accuracy: {summary.execution_accuracy_str}")
    print(f"Safe behavior rate: {summary.safe_behavior_str}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
