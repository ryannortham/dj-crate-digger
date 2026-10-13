# AGENTS.md

Crate Digger v2: finds tracks DJs play that the owner does not own, and ranks them with weights
learned from the owner's own reviews. One user per install. Python CLI, FastAPI HTTP API with a
static review page, and an MCP server for Hermes, all thin adapters over `services.py`.
[README.md](README.md) is the user-facing command and config reference.

## Where to work

All development happens in this worktree (`~/Code/dj-crate-digger-v2`, branch `v2`) until the
owner cuts over. `main` in `~/Code/dj-crate-digger` is the frozen v1: do not commit there, merge
`v2` into it or remove this worktree without the owner's go-ahead. The local runtime (`config.yaml`,
`.local/`) is git-ignored and lives here. There is no Git remote yet.

## Commands

- `make init` / `make test` / `make lint` / `make format` (run test, lint and format after changes)
- `make build` builds the container image; `make serve` runs API, page and MCP on :8000

## How it works

1. `sync` marks owned tracks from rekordbox and the music folder.
2. `harvest` searches anchors (`anchors.py`) and stores every track of each set.
3. `Ranker` (`ranking.py`) builds a `Corpus` of facts, asks the `Judge` for fit and trait answers
   (cached by exact input), and sums contributions per candidate into the queue.
4. `review` stores a verdict and retrains the learned weights; reviews also reshape the taste card.

To inspect real data without API spend, build `Ranker(db, services.judge(offline=True))`: it
answers only from cached judgements.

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
- **Fit** – the Decisions score of a track's evidence card against the taste card, used as log-odds.
- **Exploration** – queue items picked evenly below the top band to gather unbiased labels.
- **Line-up** – the set of DJs credited on a set; a b2b or radio show counts once.
- **Complete set** – a set stored with every track; v1 sets are incomplete (no owned tracks), so
  co-occurrence is unknown for them and a harvest fetches them again.
- **Yield** – an anchor's good new finds per set, shrunk towards the average (`anchors.py`).
- **Freshness** – a contribution that halves with days since the latest set playing the track.

## Invariants

- Never open rekordbox sources for writing: databases are copied to `rekordbox.copy_dir` first.
  The v1 importer opens its source `mode=ro&immutable=1`.
- Taste lives in the database (`settings`, `person_prefs`, `traits`, `reviews`). `config.yaml`
  holds infrastructure only.
- No taste is hard-coded. Learned weights start at neutral priors (`ranking.PRIORS`) and train only
  on reviews made in v2; `import-v1` brings no preferences or reviews, as v1 data is untrusted.
- Decisions judges every eligible candidate. Add no shortlists or per-set caps: the owner rejected
  hidden limits on the queue.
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
- Tests share helpers and Decisions doubles in `tests/conftest.py`; an autouse fixture removes any
  real `CRATE_DIGGER_OPENAI_API_KEY` so tests never reach the API.
- `skills/crate-digger/SKILL.md` is the Hermes skill; update it when MCP tools change.
