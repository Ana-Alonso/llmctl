.PHONY: dev install-hooks lint format test test-cov build clean

dev:
	uv sync --all-groups

install-hooks:
	git config core.hooksPath .githooks
	@echo "Git hooks enabled (.githooks/pre-commit and .githooks/commit-msg)."

lint:
	uv run ruff format --check .
	uv run ruff check .
	uv run ty check src/

format:
	uv run ruff format .
	uv run ruff check --fix .

test:
	uv run pytest

test-cov:
	uv run pytest --cov=llmctl --cov-report=term-missing --cov-fail-under=80

build:
	uv build

clean:
	rm -rf dist/ build/ packaging/dist/ .pytest_cache/ .ruff_cache/ .coverage htmlcov/
