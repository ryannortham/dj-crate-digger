# AGENTS.md

> **Frozen v1.** Active development is on branch `v2` in the worktree `~/Code/dj-crate-digger-v2`;
> work there and read its `AGENTS.md`. Do not commit here or merge `v2` into `main` until the owner
> cuts over.

Local DJ discovery tool: reads the user's music collection and rekordbox library, mines
1001tracklists sets for unknown tracks, ranks them with an LLM, and optionally syncs a Tidal
review playlist. Python CLI + FastAPI backend, React/Vite UI in `ui/`.

The code is the source of truth for behaviour. This file covers only what the code cannot show
on its own. [README.md](README.md) is the user-facing command and config reference.

## Commands

- `make init` – create `.venv` and install with dev extras
- `make test` / `make lint` / `make format` – pytest and Ruff (run all three after changes)
- `make web` – FastAPI on :8000 and Vite on :5173
- UI: `cd ui && npm run lint && npm test && npm run build`

## Layout

- `cli.py` – Typer commands (`crate-digger` entry point)
- `api.py`, `api_models.py` – FastAPI routes under `/api/v1` used by the UI
- `workflow.py` – `dig` orchestration across stages, including dry-run isolation
- `pipeline.py` – the individual stages (scan, import, extract, enrich, curate, report)
- `curation/` – LLM provider client (`bifrost.py`), prompts, evidence packets, selector policy
- `recommendation.py` – alignment scoring, lane allocation and queue reranking
- `taste.py` – taste profile/intent and discovery planning (anchor and source selection)
- `scoring.py` – artist priority from rekordbox recency, plays and ratings
- `db/` – SQLite `Database` with one repository per area; `schema.py` holds DDL
- `extractors/`, `loaders/`, `enrichers/` – 1001tracklists, Tidal/SoundCloud, Discogs
- `config.py` – Pydantic config; `models.py` – shared domain models

## Glossary

- **Anchor** – a high-priority collection artist used as a 1001tracklists search seed.
- **Selector** – the DJ whose set a track was found in. **Producer** – the track's artist.
  Entities can hold either or both roles (`entity_roles`).
- **Candidate** – a discovered track not already in the collection.
- **Closed cohort** – the fixed set of candidates sent to the LLM in one curation pass. The
  response must cover every ID exactly once with ranks contiguous `1..N`.
- **Policy** – the curation strategy (`cohort_ranker_v1`, `evidence_grounded_scorer_v1`).
- **Shadow policy** – a second policy run on the same cohort after live results are saved, for
  comparison only. It must never change live evaluations, queue order or exposure.
- **Lanes** – queue allocation buckets: `collection_aligned`, `trusted_selector`,
  `adjacent_exploration`, `wildcard_exploration`.
- **Evidence** – versioned per-candidate packets (collection, selector, circulation signals)
  that ground scoring.

## Invariants

- Never write to the rekordbox `master.db`. Import copies it to `.local/rekordbox/` first.
- `--dry-run` must have no persistent side effects. `dig` swaps every DB reference to
  `Database.ephemeral_copy()`; any new component holding a `db` must be swapped too.
- Only `crate-digger sync-tidal` may add to or remove from the Tidal playlist. `dig` only looks up URLs.
- Schema changes: new tables go in `db/schema.py` (`CREATE ... IF NOT EXISTS`); new columns go in
  `Database._migrate` guarded by `PRAGMA table_info`; one-off data migrations are recorded
  by key in `schema_migrations`. Existing user databases must keep upgrading in place.
- Config is resolved by `build_effective_config()` (file → taste profile → overrides). Do not
  call `load_config()` directly for runtime behaviour.
- Secrets come from environment variables named in config (`api_key_env`, `token_env`), never
  from committed files. `tidal-session.json` and `.local/` are git-ignored.

## Conventions

- British English in code, comments and docs.
- Python 3.12, Ruff (line length 100), Pydantic models for data crossing module boundaries.
- Keep files under ~800 lines; `cli.py`, `pipeline.py` and `recommendation.py` already exceed this.
- Tests named `test_phase*.py` are historical milestone suites (entity-role API, review
  state, legacy migration), not runtime phases.
