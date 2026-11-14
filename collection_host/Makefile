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
	uv run --frozen --project . pyinstaller --clean --noconfirm --name collection-host --onedir --collect-all pyrekordbox --collect-all sqlcipher3 --collect-all cryptography native/entry.py

.PHONY: release smoke
release:
	uv run --frozen --python 3.12 python native/release.py --version "$(VERSION)"
smoke:
	uv run --frozen python native/smoke.py dist/collection-host/collection-host

.PHONY: install-smoke
install-smoke:
	uv run --frozen python native/install_smoke.py dist/collection-host
