# DataLens Agent

A disciplined, evaluated data analyst agent built phase by phase.

> **Status:** Phase 0 (Foundations and baseline) in progress.

## Quick Start

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env  # add GEMINI_API_KEY if running live evals
python scripts/make_db.py
python eval/check_questions.py
pytest
```

## Architecture & Plan

See [PLAN.md](PLAN.md) for the full phased roadmap and [docs/LIMITATIONS.md](docs/LIMITATIONS.md) for known limitations recorded as we build.
