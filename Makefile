.PHONY: init test lint format build serve

init:
	uv sync
	uv run playwright install chromium

test:
	uv run pytest

lint:
	uv run ruff check .

format:
	uv run ruff format .

build:
	docker build -t local/crate-digger:latest .

serve:
	uv run crate-digger serve
