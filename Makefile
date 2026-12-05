.PHONY: help install lint typecheck test test-unit test-e2e benchmark explainability-report demo docker-up docker-down report-weekly clean

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-16s\033[0m %s\n", $$1, $$2}'

install: ## Install dependencies and Playwright Chromium browser
	poetry install
	poetry run playwright install chromium

install-embeddings: ## Install optional local embeddings (sentence-transformers + FAISS)
	poetry install --with embeddings

lint: ## Run Ruff linter and format check
	poetry run ruff check src tests benchmarks
	poetry run ruff format --check src tests benchmarks

typecheck: ## Run strict mypy type checks
	poetry run mypy src

test: test-unit test-e2e ## Run full unit and e2e test suites

test-unit: ## Run unit tests with coverage gate
	poetry run pytest tests/unit --cov=src/healtriage --cov-report=term-missing

test-e2e: ## Run Playwright e2e tests against configured app profile
	poetry run pytest tests/e2e --alluredir=allure-results

benchmark: ## Run reproducible evaluation harness (Mock LLM default) and regenerate README table
	poetry run python -m benchmarks.run --provider $(or $(PROVIDER),mock)

explainability-report: ## Generate XSS-safe Explainability HTML report from SQLite store
	poetry run python -m healtriage.reporting.explainability_html

demo: ## Run quick offline Mock LLM pipeline validation demo (no Docker or API key required)
	poetry run python -m benchmarks.run --baseline triage --provider mock --no-update-readme
	poetry run healtriage ask "What is the current triage accuracy?" --knowledge-db data/knowledge.db --benchmarks-db data/benchmarks.db
	poetry run python -m healtriage.reporting.explainability_html

docker-up: ## Start local Docker Compose stack
	docker compose up -d

docker-down: ## Stop local Docker Compose stack
	docker compose down

report-weekly: ## Generate Markdown + HTML weekly Quality Report
	poetry run python -m healtriage.reporting.weekly

clean: ## Remove generated caches and test artifacts
	rm -rf .pytest_cache .mypy_cache .ruff_cache allure-results allure-report test-results playwright-report htmlcov .coverage
