.PHONY: dev test lint typecheck check run

dev:
	pip install -e ".[dev]"

test:
	pytest -v

lint:
	ruff check mcp_eval_studio tests

typecheck:
	mypy mcp_eval_studio --ignore-missing-imports --no-strict-optional

check: lint typecheck test

run:
	streamlit run mcp_eval_studio/app.py
