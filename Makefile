.PHONY: fmt fmt-check lint autoformat sync test build

default: build

sync:
	uv sync --locked

# Code Style
fmt:
	uv run --frozen --only-group lint ruff format .

fmt-check:
	uv run --frozen --only-group lint ruff format --check .

lint:
	uv run --frozen --only-group lint ruff check .

autoformat:
	uv run --frozen --only-group lint ruff format . && uv run --frozen --only-group lint ruff check --fix .

test:
	uv run --locked --extra draco python -m unittest discover -s test

# Deployment
build:
	uv build --clear
