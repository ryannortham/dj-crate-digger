.PHONY: browser-audio init check check-change verify lock-check test test-unit test-browser lint typecheck deadcode duplicates security format build serve web
.PHONY: check-static test-ui test-backend-ci test-browser-ci
.DEFAULT_GOAL := init

# Keep the existing web-test browser without overriding Camoufox's runtime dependency.
WEB_PLAYWRIGHT = playwright==1.63.0

# Supply task files explicitly; CHECK_ARGS supports --plan, --format and --test.
check-change:
	uv run --frozen python scripts/check_change.py $(FILES) $(CHECK_ARGS)

# One full integration checkpoint: unit tests, browser tests and one web build.
verify: check test-browser collection-host-check

browser-audio:
	bash scripts/setup_browser_audio.sh

init: acquisition-runtime browser-audio
	npm --prefix ui ci
	uv sync
	uv run camoufox fetch
	uv run --with $(WEB_PLAYWRIGHT) playwright install chromium firefox --no-remove
	npm --prefix ui run build

test: web acquisition-runtime browser-audio
	CRATE_DIGGER_REQUIRE_BROWSERS=1 uv run --frozen --with $(WEB_PLAYWRIGHT) python -m pytest -p scripts.ci_shard
	npm --prefix ui test

# Non-mutating verification; full browser coverage remains in `make test`.
check: check-static test-unit

check-static: lock-check lint typecheck deadcode duplicates security

lock-check:
	uv lock --check
	npm --prefix ui ci --dry-run --ignore-scripts --no-audit --no-fund

test-unit: test-backend-ci test-ui

test-backend-ci: acquisition-runtime browser-audio
	CRATE_DIGGER_REQUIRE_BROWSERS=1 uv run --frozen --with $(WEB_PLAYWRIGHT) python -m pytest -p scripts.ci_shard --suite backend

test-ui:
	npm --prefix ui test

test-browser: web test-browser-ci

test-browser-ci: browser-audio
	CRATE_DIGGER_REQUIRE_BROWSERS=1 uv run --frozen --with $(WEB_PLAYWRIGHT) python -m pytest -p scripts.ci_shard --suite browser --durations=10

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

security: acquisition-runtime
	@requirements=$$(mktemp); \
	trap 'rm -f "$$requirements"' EXIT HUP INT TERM; \
	uv export --frozen --all-groups --no-emit-project --format requirements-txt > "$$requirements" && \
	uv run --frozen pip-audit --require-hashes --disable-pip --requirement "$$requirements"
	@requirements=$$(mktemp); \
	trap 'rm -f "$$requirements"' EXIT HUP INT TERM; \
	uv export --project collection_host --frozen --all-groups --no-emit-project --format requirements-txt > "$$requirements" && \
	uv run --frozen pip-audit --require-hashes --disable-pip --requirement "$$requirements"
	uv run --frozen pip-audit --path .local/acquisition-runtime/lib/python3.12/site-packages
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

# Isolated downloader/importer environment used by disposable integration tests.
acquisition-runtime: .local/acquisition-runtime/.installed

.local/acquisition-runtime/.installed: requirements-acquisition.txt requirements-acquisition-overrides.txt
	uv venv --allow-existing .local/acquisition-runtime
	uv pip install --python .local/acquisition-runtime/bin/python -r requirements-acquisition.txt --override requirements-acquisition-overrides.txt
	touch $@

.PHONY: collection-host-check
collection-host-check:
	uv lock --project collection_host --check
	$(MAKE) -C collection_host check
