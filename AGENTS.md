# AGENTS.md

Crate Digger v2: finds tracks DJs play that the owner does not own, and ranks them with weights
learned from the owner's own reviews. One user per install. Python CLI, FastAPI HTTP API with a
static review page, and an MCP server for Hermes, all thin adapters over `services.py`.
[README.md](README.md) is the user-facing command and config reference.

## Commands

- `make init` / `make test` / `make lint` / `make format` (run test, lint and format after changes)
- `make build` builds the container image; `make serve` runs API, page and MCP on :8000

## Layout

- `services.py` – core services and the one-at-a-time `Jobs` runner; every interface calls these
- `cli.py`, `api.py` (+ `static/index.html`), `mcp_server.py` – adapters only
- `db/` – `Database`, numbered `migrations.py`, one small repository per table area
- `collection.py` – rekordbox source selection and library scan; `harvest.py` – sources and
  manual import; `anchors.py` – whom to search, by measured yield with shrinkage and exploration
- `extractors/tracklists_1001.py`, `normalise.py`, `track_utils.py`, `rekordbox.py`, `library.py` –
  carried over from v1; keep behaviour unchanged
- `corpus.py` – in-memory facts and code features; `cards.py` – taste and evidence cards
- `decisions.py` – Decisions API client and cached `Judge`; `ranking.py` – scoring, queue, learner
- `evaluation.py` – the evaluation gate; `learn.py` – logistic regression and AUC
- `tidal.py` – lookup and playlist sync; `v1_import.py` – read-only v1 importer

## Glossary

- **Owned track** – in the collection (rekordbox or music folder). **Candidate** – unowned,
  unreviewed and seen in at least one set.
- **Anchor** – a person searched on a source to find their sets.
- **Producer** and **DJ** – independent roles of a person; preferences for one never affect the other.
- **Taste card** / **evidence card** – the only text the Decisions model sees.
- **Judgement** – a cached model answer keyed by a hash of model, question and exact input.
- **Exploration** – queue items picked evenly below the top band to gather unbiased labels.

## Invariants

- Never open rekordbox sources for writing: databases are copied to `rekordbox.copy_dir` first.
  The v1 importer opens its source `mode=ro&immutable=1`.
- Taste lives in the database (`settings`, `person_prefs`, `traits`, `reviews`). `config.yaml`
  holds infrastructure only.
- No taste is hard-coded. Learned weights start at neutral priors (`ranking.PRIORS`) and train only
  on v2 reviews: v1 only showed its own top picks, so its reviews mislead weights. They still feed
  the taste card and `eval`.
- Preferences act once, as visible score adjustments; keep them off the taste card.
- A score is the sum of its contributions, and `explain` must show every one. Explanations come
  from facts, never from model-written text.
- A producer `block` always excludes. Decisions errors and refusals give null features, never a
  default score.
- Scraping is non-interactive by default: a challenge page ends a harvest as `blocked` and starts a
  per-source backoff. Add no anti-detection beyond the carried-over extractor.
- Only `sync-tidal` (CLI or API) changes the Tidal playlist. MCP cannot start it or `import-v1`.
- Schema changes: append a script to `db/migrations.py`; never edit an applied one.
- Secrets come from files under `/run/secrets` or environment variables named in config.

## Conventions

- British English. Python 3.12, Ruff (line length 100), uv for dependencies.
- Tests share helpers and Decisions doubles in `tests/conftest.py`.
- `skills/crate-digger/SKILL.md` is the Hermes skill; update it when MCP tools change.
