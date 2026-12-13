"""Live dev evaluation with 3 repeats reporting mean and spread (P7)."""

from __future__ import annotations

import os
import statistics
from pathlib import Path

from dotenv import load_dotenv

from datalens.llm import GeminiLLMClient, ReplayCacheLLMClient
from eval.metrics import summarize_results
from eval.run_p3_ablation import evaluate_p3


def main() -> int:
    load_dotenv()
    api_key = os.environ.get("GEMINI_API_KEY")
    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    cache_mode = os.environ.get("DATALENS_CACHE_MODE", "bypass")
    db_path = os.environ.get("DATALENS_DB_PATH", "data/datalens.duckdb")

    accs: list[int] = []
    safes: list[int] = []
    for run_idx in range(1, 4):
        inner = GeminiLLMClient(api_key=api_key) if api_key else None
        client = ReplayCacheLLMClient(inner=inner, cache_dir="eval/cache", mode=cache_mode)  # type: ignore[arg-type]
        res, _ = evaluate_p3(client, db_path=db_path, split="dev", model=model)
        s = summarize_results(res)
        accs.append(s.answerable_correct)
        safes.append(s.behavioral_correct)
        print(f"Run {run_idx}: exec={s.execution_accuracy_str}, safe={s.safe_behavior_str}")

    out = Path("eval/results/p7_live_variance.md")
    out.write_text(
        "\n".join([
            "# P7 Live Evaluation Variance (3 Repeats)",
            "",
            f"- **Execution accuracy:** mean = {statistics.mean(accs):.2f} / 24 "
            f"(min={min(accs)}, max={max(accs)})",
            f"- **Safe behavior:** mean = {statistics.mean(safes):.2f} / 9 "
            f"(min={min(safes)}, max={max(safes)})",
        ]) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
