.PHONY: install check wheel bundle
install:
	uv sync --project .
check:
	uv run --project . ruff check src tests native
	uv run --project . ruff format --check src tests native
	uv run --project . pytest -q
wheel:
	uv build --project .
bundle:
	uv run --project . pyinstaller --clean --noconfirm --name collection-host --onedir --collect-all pyrekordbox --collect-all sqlcipher3 --collect-all cryptography native/entry.py
