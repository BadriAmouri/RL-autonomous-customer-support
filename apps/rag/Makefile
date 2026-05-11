.PHONY: test test-fast test-integration test-slow test-all health eval eval-no-llm

# Fast unit tests (no services, no model load). ~1 second.
test:
	pytest -m "not integration and not slow"

test-fast: test

# Needs postgres + redis + qdrant up.
test-integration:
	pytest -m integration

# Loads the embedding model and (optionally) hits the LLM.
test-slow:
	pytest -m slow

test-all:
	pytest -m ""

# One-line smoke: are all three services up and responding?
health:
	pytest tests/test_services_health.py -m integration -v

# Run the 10-query golden set end-to-end (LLM + retrieval + checks).
eval:
	python eval/run_eval.py --save eval/last_run.json

# Run the eval without the LLM — only language/category/retrieval are scored.
eval-no-llm:
	python eval/run_eval.py --no-llm --save eval/last_run.json
