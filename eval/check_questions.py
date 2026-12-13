"""Validate eval/questions.jsonl against data/datalens.duckdb."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import duckdb

QUESTIONS_PATH = Path("eval/questions.jsonl")
DB_PATH = Path(os.environ.get("DATALENS_DB_PATH", "data/datalens.duckdb"))


def main() -> int:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found at {DB_PATH}. Run scripts/make_db.py first.")

    con = duckdb.connect(str(DB_PATH), read_only=True)
    lines = [ln for ln in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"Loaded {len(lines)} questions from {QUESTIONS_PATH}")

    dev_count = 0
    holdout_count = 0
    sql_checked = 0
    failures = 0

    for idx, line in enumerate(lines, start=1):
        item = json.loads(line)
        qid = item["id"]
        split = item["split"]
        if split == "dev":
            dev_count += 1
        elif split == "holdout":
            holdout_count += 1
        else:
            raise ValueError(f"Line {idx} ({qid}): invalid split {split!r}")

        gold_sql = item.get("gold_sql")
        if gold_sql is None:
            continue

        sql_checked += 1
        t0 = time.perf_counter()
        try:
            rows = con.execute(gold_sql).fetchall()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if not rows:
                print(f"[FAIL] {qid}: gold_sql returned 0 rows")
                failures += 1
            elif elapsed_ms > 2000:
                print(f"[WARN] {qid}: slow gold_sql ({elapsed_ms:.1f} ms)")
            else:
                preview = rows[0]
                print(f"[OK]   {qid} ({elapsed_ms:.1f} ms, {len(rows)} rows) -> {preview}")
        except Exception as exc:
            print(f"[ERR]  {qid}: {exc}")
            failures += 1

    con.close()
    print(f"\nSummary: {len(lines)} total ({dev_count} dev, {holdout_count} holdout), "
          f"{sql_checked} SQL checked, {failures} failures.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
