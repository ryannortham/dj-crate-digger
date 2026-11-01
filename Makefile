.PHONY: init check check-change verify lock-check test test-unit test-browser lint typecheck deadcode duplicates security format build serve web
.DEFAULT_GOAL := init

# Keep the existing web-test browser without overriding Camoufox's runtime dependency.
WEB_PLAYWRIGHT = playwright==1.63.0

# Supply task files explicitly; CHECK_ARGS supports --plan, --format and --test.
check-change:
	uv run --frozen python scripts/check_change.py $(FILES) $(CHECK_ARGS)

# One full integration checkpoint: unit tests, browser tests and one web build.
verify: check test-browser

init:
	npm --prefix ui ci
	uv sync
	uv run camoufox fetch
	uv run --with $(WEB_PLAYWRIGHT) playwright install chromium firefox --no-remove
	npm --prefix ui run build

test: web
	CRATE_DIGGER_REQUIRE_BROWSERS=1 uv run --frozen --with $(WEB_PLAYWRIGHT) python -m pytest
	npm --prefix ui test

# Non-mutating verification; full browser coverage remains in `make test`.
check: lock-check lint typecheck deadcode duplicates security test-unit

lock-check:
	uv lock --check
	npm --prefix ui ci --dry-run --ignore-scripts --no-audit --no-fund

test-unit:
	CRATE_DIGGER_REQUIRE_BROWSERS=1 uv run --frozen --with $(WEB_PLAYWRIGHT) python -m pytest --ignore-glob='tests/test_web*.py'
	npm --prefix ui test

test-browser: web
	CRATE_DIGGER_REQUIRE_BROWSERS=1 uv run --frozen --with $(WEB_PLAYWRIGHT) python -m pytest tests/test_web*.py --durations=10

lint:
	uv run --frozen ruff check .
	uv run --frozen ruff check crate_digger --preview --select PLR1702
	uv run --frozen ruff format --check .
	npm --prefix ui run lint

typecheck:
	uv run --frozen ty check --error-on-warning

deadcode:
	uv run --frozen python scripts/check_deadcode.py
	npm --prefix ui run deadcode

duplicates:
	npm --prefix ui run duplicates

security:
	@requirements=$$(mktemp); \
	trap 'rm -f "$$requirements"' EXIT HUP INT TERM; \
	uv export --frozen --all-groups --no-emit-project --format requirements-txt > "$$requirements" && \
	uv run --frozen pip-audit --require-hashes --disable-pip --requirement "$$requirements"
	npm --prefix ui run audit

format:
	uv run ruff format .
	npm --prefix ui run format

web:
	npm --prefix ui run build

build:
	docker build -t local/crate-digger:latest .

serve: web
	uv run crate-digger serve
