.PHONY: db check-questions test lint baseline eval-smoke eval-live

PYTHON := .venv/bin/python
PYTEST := .venv/bin/pytest
RUFF := .venv/bin/ruff

db:
	$(PYTHON) scripts/make_db.py

check-questions:
	$(PYTHON) eval/check_questions.py

test:
	$(PYTEST)

lint:
	$(RUFF) check src tests eval scripts

baseline:
	$(PYTHON) -m eval.run_baseline

eval-smoke:
	$(PYTHON) -m eval.run_smoke

eval-live:
	$(PYTHON) -m eval.run_live
