.PHONY: dev test run

dev:
	pip install -e ".[dev]"

test:
	pytest -v

run:
	streamlit run mcp_eval_studio/app.py
