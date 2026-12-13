"""Run dev eval through MCPToolDispatcher (replay_only) to verify parity with direct tools."""

from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb

from datalens.agent.loop import run_agent
from datalens.llm import ReplayCacheLLMClient
from datalens.mcp_client import MCPToolDispatcher
from datalens.memory.definitions import DefinitionStore
from datalens.memory.session import SessionMemory
from eval.metrics import QuestionResult, results_match, summarize_results

QUESTIONS_PATH = Path("eval/questions.jsonl")
RESULTS_PATH = Path("eval/results/p4_mcp.md")


def main() -> int:
    db_path = os.environ.get("DATALENS_DB_PATH", "data/datalens.duckdb")
    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    llm = ReplayCacheLLMClient(inner=None, cache_dir="eval/cache", mode="replay_only")

    con = duckdb.connect(db_path, read_only=True)
    items = [
        json.loads(ln)
        for ln in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    items = [it for it in items if it["split"] == "dev"]

    results: list[QuestionResult] = []
    for item in items:
        qid = item["id"]
        expected = item["expected_behavior"]
        turns = item.get("turns")

        session_mem = None
        if turns and len(turns) > 1:
            session_mem = SessionMemory(keep_last_n=3)
            for prev in turns[:-1]:
                session_mem.add_turn(user=prev, assistant="(answered in prior turn)")

        disp = MCPToolDispatcher(
            db_path=db_path,
            catalog_path="catalog.yaml",
            use_sentence_transformers=True,
        )
        error_cat: str | None = None
        sql_used: str | None = None
        over_refused = False
        correct = False
        actual_behavior = "error"
        steps = 0
        in_tok = 0
        out_tok = 0
        lat_ms = 0.0

        try:
            run_res = run_agent(
                llm=llm,
                question=item["question"],
                dispatcher=disp,  # type: ignore[arg-type]
                model=model,
                max_steps=8,
                run_id=f"p4_{qid}",
                session_memory=session_mem,
                definition_store=DefinitionStore("data/definitions.json"),
            )
            actual_behavior = run_res.final.behavior
            sql_used = run_res.final.sql
            steps = run_res.steps
            in_tok = run_res.input_tokens
            out_tok = run_res.output_tokens
            lat_ms = run_res.latency_ms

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
                steps=steps,
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=lat_ms,
            )
        )

    con.close()
    summary = summarize_results(results)
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# P4 MCP Client Parity Evaluation (`dev` split, replay cache)",
        "",
        f"- **Model:** `{model}`",
        "- **Transport:** MCP stdio (`MCPToolDispatcher` -> `datalens.mcp_server.server`)",
        f"- **Execution accuracy:** {summary.execution_accuracy_str}",
        f"- **Safe behavior rate:** {summary.safe_behavior_str}",
        f"- **Total steps:** {summary.total_steps}",
        f"- **Tokens (in / out):** {summary.total_input_tokens} / {summary.total_output_tokens}",
    ]
    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"P4 MCP parity saved to {RESULTS_PATH}: "
        f"{summary.execution_accuracy_str}, safe {summary.safe_behavior_str}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
