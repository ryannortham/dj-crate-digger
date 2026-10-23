.PHONY: init test test-browser lint format build serve web

init:
	npm --prefix ui ci
	uv sync
	uv run playwright install chromium
	npm --prefix ui run build

test: web
	uv run pytest
	npm --prefix ui test

test-browser: web
	uv run pytest tests/test_web*.py --durations=10

lint:
	uv run ruff check .
	npm --prefix ui run lint

format:
	uv run ruff format .
	npm --prefix ui run format
	npm --prefix ui run build

web:
	npm --prefix ui run build

build:
	docker build -t local/crate-digger:latest .

serve: web
	uv run crate-digger serve
