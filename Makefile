.PHONY: db check-questions test lint baseline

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
