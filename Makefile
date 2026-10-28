.PHONY: init test test-browser lint format build serve web

# Keep the existing web-test browser without overriding Camoufox's runtime dependency.
WEB_PLAYWRIGHT = playwright==1.63.0

init:
	npm --prefix ui ci
	uv sync
	uv run camoufox fetch
	uv run --with $(WEB_PLAYWRIGHT) playwright install chromium firefox --no-remove
	npm --prefix ui run build

test: web
	uv run --with $(WEB_PLAYWRIGHT) pytest
	npm --prefix ui test

test-browser: web
	uv run --with $(WEB_PLAYWRIGHT) pytest tests/test_web*.py --durations=10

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
