.PHONY: help venv install init init-db reset-db reset-local scan import status \
	rekordbox-summary artist-priority tracks dig demo test lint format shell

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
CRATE_DIGGER := $(VENV)/bin/crate-digger
RUFF := $(PYTHON) -m ruff
PYTEST := $(PYTHON) -m pytest

help:
	@printf '%s\n' \
		'Available targets:' \
		'  make init              Create .venv and install project + dev deps' \
		'  make init-db           Create or migrate the local SQLite schema' \
		'  make reset-db          Delete only .local/crate_digger.db and re-init schema' \
		'  make reset-local       Delete all local state under .local' \
		'  make scan              Scan the local music library' \
		'  make import            Import Rekordbox data into the local DB' \
		'  make status            Show current database counts' \
		'  make rekordbox-summary Show Rekordbox summary metrics' \
		'  make artist-priority   Show the top 50 priority artists' \
		'  make tracks            Show the 100 newest Rekordbox tracks' \
		'  make dig               Run the guided end-to-end workflow' \
		'  make demo              Seed and run the local demo flow' \
		'  make test              Run pytest via the venv Python module' \
		'  make lint              Run Ruff checks' \
		'  make format            Format with Ruff' \
		'  make shell             Enter a shell with the venv activated'

$(PYTHON):
	python3 -m venv $(VENV)

venv: $(PYTHON)

install: $(PYTHON)
	$(PIP) install -e '.[dev]'

init: install

init-db: $(PYTHON)
	$(CRATE_DIGGER) init-db

reset-db: $(PYTHON)
	rm -f .local/crate_digger.db
	$(CRATE_DIGGER) init-db

reset-local: $(PYTHON)
	rm -rf .local

scan: $(PYTHON)
	$(CRATE_DIGGER) scan-library

import: $(PYTHON)
	$(CRATE_DIGGER) import-rekordbox

status: $(PYTHON)
	$(CRATE_DIGGER) status

rekordbox-summary: $(PYTHON)
	$(CRATE_DIGGER) rekordbox-summary

artist-priority: $(PYTHON)
	$(CRATE_DIGGER) artist-priority --limit 50

tracks: $(PYTHON)
	$(CRATE_DIGGER) tracks --sort date-added --limit 100

dig: $(PYTHON)
	$(CRATE_DIGGER) dig

demo: $(PYTHON)
	$(CRATE_DIGGER) demo --config config.local.example.yaml

test: $(PYTHON)
	$(PYTEST)

lint: $(PYTHON)
	$(RUFF) check .

format: $(PYTHON)
	$(RUFF) format .

shell: $(PYTHON)
	. $(VENV)/bin/activate && exec $$SHELL

.PHONY: web
web: ## Run both FastAPI backend and Vite frontend concurrently
	@echo "Starting Crate Digger Web Server..."
	@echo "Backend: http://localhost:8000"
	@echo "Frontend: http://localhost:5173"
	@echo "Press Ctrl+C to stop both."
	@npx concurrently -k -c "blue,green" \
		"uv run uvicorn crate_digger.api:app --host 0.0.0.0 --port 8000 --reload" \
		"cd ui && npm run dev"
