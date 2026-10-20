# AGENTS.md

Crate Digger v2: finds tracks DJs play that the owner does not own, and ranks them with weights
learned from the owner's own reviews. One user per install. Python CLI, FastAPI HTTP API with a
built web app, and an MCP server for Hermes, all thin adapters over `app/services.py`.
[README.md](README.md) is the user-facing command and config reference.

## Where to work

All development happens in this worktree (`~/Code/dj-crate-digger-v2`, branch `v2`) until the
owner cuts over. `main` in `~/Code/dj-crate-digger` is the frozen v1: do not commit there, merge
`v2` into it or remove this worktree without the owner's go-ahead. The local runtime (`config.yaml`,
`.local/`) is git-ignored and lives here. The remote is the private GitHub repository
`ryannortham/dj-crate-digger`; push only when the owner asks.

## Development data boundary

Build and test against temporary fixture databases or isolated copies. Treat the live database,
collection sources and runtime taste/configuration as read-only during development. A request to
fix or test the app, or criticism of recommendations, does not authorise recording reviews,
editing taste notes/preferences, running a live sync/train, importing test answers or rebuilding
saved results. Change live data only on an explicit instruction for that exact operation; this
includes undoing an earlier unauthorised write.

## Commands

- `make init` / `make test` / `make lint` / `make format` (run test, lint and format after changes)
- `make build` builds the container image; `make serve` runs API, page and MCP on :8000

## How it works

1. `collection sync` reads each enabled collection plugin (rekordbox), stores
   its copies in `owned_copies`, and recomputes `tracks.owned` and merged metadata from them.
2. `tracklists fetch` runs each enabled tracklist source (1001tracklists): one that searches
   people uses its own search target plan (`discovery/search_plan.py`), then one with feeds
   reads the current edition of each feed the owner follows. Sources return `Tracklist`s (DJ
   sets, charts, playlists) with per-track signals (global plays), and every track is stored.
   `sync` runs both steps as one run.
3. `Ranker` (`ranking/scorer.py`) builds a `Corpus` of facts, asks the `Judge` for fit and trait
   answers (cached by exact input; the active `JudgeBackend` answers), and sums contributions per
   candidate into the queue.
4. `tracks review` stores a verdict and retrains learned weights from cached answers only.
   `taste_reviews` freezes the review examples used in assessment. Successful `sync` and explicit
   `model train` refresh that snapshot; ordinary reads/reviews never refresh it. Track details
   are cache-only too. Exclude each judged track from the snapshot even after its review is cleared.
5. Successful `sync` refreshes the universal current ranking, without saving a crate. Queue
   pagination takes slices of that same score order; there are no exploration slots or artist
   quotas. Existing crates retain their original IDs/order as history; explicit legacy
   `crates create` remains available. `review_history` records every verdict change or clear,
   separate from current `reviews`. Crate origin remains separate from a queue slot.


To inspect real data without API spend, build `Ranker(db, services.judge(offline=True))`: it
answers only from cached judgements.

## Naming and output

- One name per action at every layer: CLI path `tracklists fetch`, service method
  `tracklists_fetch`, run kind `tracklists-fetch`, MCP tool `tracklists_fetch`. API routes use the
  same nouns (`/api/tracklists`, `/api/feeds`, `/api/runs`).
  Add no aliases; a new action gets a name in this scheme everywhere at once.
- stdout carries the result (a `display.py` summary, or the full result with `--json`); stderr
  carries timestamped progress lines from `progress.py`. Exit codes: 0 done, 1 failed, 2 blocked.
  Commands never prompt, except `--headed` waiting for a challenge to be solved.
- Every command's help says what it reads, writes and prints; `tests/test_cli.py` enforces this
  and `--json` on every command. Long steps report progress events; give new events a line in
  `progress.LINES`.

## Integrations

Each external system is a plugin of one kind: `collection`, `source`, `judge` or `provider`. It
subclasses the kind's protocol (`CollectionSource`, `TracklistSource`, `JudgeBackend`, `Provider`, with
`PlaylistTarget` and `ReferenceResolver` as optional provider capabilities) and has `name`, `label`, `capabilities`, its
own pydantic config (`config_model`, `extra="forbid"`), `health()` setup hints and, with the
`login` capability, `login()`. `status` next steps and `integrations list` come from those hints,
so shared code never names a vendor. Register a plugin in `integrations/__init__.py` (no entry
points); config sections are keyed by its name (`collections.<name>`, `sources.<name>` and
`providers.<name>` with `enabled`; `judge.backend` plus `judge.<name>`).

- A tracklist source declares capabilities `people` (`search`), `feeds` (`feeds()` and
  `read_feed()`, raising `SourceBlocked` on a challenge) and `url` (`fetch`, routed by
  `url_patterns` for `tracklists add`), and its `signals`; shared code turns each signal into a
  learned feature, a fact and an evidence-card line, so ranking never names a source.
- A provider searches (`search(TrackRef)` returns `Candidate`s), or implements
  `ReferenceResolver.resolve` for source-backed links. `PlaylistTarget` is the only playlist
  capability. Shared `providers/` code applies matching, fallback policy and cooldowns. Keep
  vendor HTTP under `integrations/`; never execute returned media HTML. Raw media references
  retain tracklist provenance. `links backfill` loads only selected/current-queue source pages.
- Link evidence records candidate identity and provenance. Force rechecks successful links;
  errors preserve them, confirmed misses invalidate them, and replacements save atomically.
  Partial lookup runs retain outcomes and end failed. Playlist sync stops before writes when
  link lookups fail. Keep disabled providers' stored links.

- Vendor libraries are imported only under `integrations/`: Ruff's banned-api rule (TID251)
  enforces it. When a plugin's settings move, list the old key in its `moved_keys` so validation
  names the new place.

## Layout

Packages under `crate_digger/` by responsibility; vendor code lives only under `integrations/`.

- `plugins.py` – `Plugin`, `PluginConfig`, the `Registry`, and config primitives (`SecretRef`)
- `models/` – common formats with no IO: `OwnedTrack`, `Tracklist`, `TracklistEntry`, `TrackRef`

- `app/` – `services.py` (core services every interface calls), `runner.py` (the one-at-a-time
  `Runner`), `reads.py` (paged factual library views without judging), `config.py`, and
  `progress.py` (progress events as readable lines for all
  interfaces)
- `interfaces/` – adapters only: `cli/` (`commands.py` + `display.py` summaries), `api/`
  (`app.py` + `static/index.html`), `mcp/server.py`
- `db/` – `Database`, numbered `migrations.py`, one small repository per table area
- `collection/` – `source.py` (`CollectionSource` and the shared `LibraryConfig`), `filters.py`
  (root, path map and ignore filters), `sync.py` (per-collection copies and the merge)
- `discovery/` – `source.py` (`TracklistSource`, `Feed`, `Signal`, the shared `FetchConfig`), `fetch.py`
  (fetching from each enabled source with its own backoff), `manual.py` (adding one set by hand),
  `search_plan.py` (collection-backed candidate population, fallback order and exploration)
- `providers/` – `provider.py` (`Provider`, `PlaylistTarget`, `Candidate`, `ProviderConfig`),
  `matching.py` (query variants, credit checks and fuzzy scoring), `links.py` (linking queue
  tracks and syncing playlists)
- `judging/` – `questions.py` (backend-neutral), `backend.py` (`JudgeBackend`) and the cached
  `Judge` (`judge.py`)
- `ranking/` – `corpus.py` (in-memory facts and code features), `cards.py` (taste and evidence
  cards), `scorer.py` (scoring, queue, learner), `evaluation.py` (the evaluation gate),
  `learn.py` (logistic regression and AUC)
- `integrations/` – the registry, and one folder per vendor with its plugin in `plugin.py`:
  - `rekordbox/` – choosing a healthy copied master.db or the XML export (`source.py`) and
    reading it (`library.py`)
  - `tracklists_1001/` – `extractor.py`, the Playwright extractor carried over from v1 (keep its
    scraping behaviour unchanged apart from reading each track's global play count, reporting
    progress and its public single-page `load`), and `plugin.py`, the source that parses
    titles into curators, event and date and reports the `plays` signal
  - `browser.py` – the shared Playwright launch helper and `BrowserConfig`
  - `openai_decisions/` – the Decisions API as the judge backend; `tidal/` – the Tidal
    provider (search, review playlist, device login)
- `text/` – `normalise.py` (artist and title keys and credit parsing), `set_titles.py` ('DJ @
  Venue, Event 2026-04-09' titles, used by 1001tracklists and hand-added sets) and `timeutil.py`
  (ISO timestamps)

## Glossary

- **Collection** – a plugin listing tracks the owner has (rekordbox). Each
  collection's view of a track is an **owned copy**; for each field the first collection in
  config order with a value wins.
- **Owned track** – has an owned copy in an enabled collection. **Candidate** – unowned,
  unreviewed and seen in at least one counted tracklist.
- **Tracklist** – a DJ set, chart or playlist (`tracklists.kind`) with its tracks and curators.
  DJ facts (DJs, events, line-ups, co-occurrence, DJ preferences) come from sets only; charts and
  playlists feed the `charts` feature and card line; every kind counts towards freshness.
- **Tracklist source** – a plugin finding tracklists by searching people and/or reading feeds;
  each has its own plan, search target cooldowns (`search_target_checks`) and backoff.
- **Feed** – a chart or playlist a source publishes again and again; the owner follows feeds
  (`feeds` table, taste) and each fetch reads the current edition after `fetch.feed_cooldown_hours`.
- **Search target** – a person searched on a source to find their tracklists.
- **Producer** and **DJ** – independent roles of a person; preferences for one never affect the other.
- **Judge** – the model answering fit, trait and intent questions through one active backend
  (OpenAI Decisions by default); `judge_enabled` switches it.
- **Taste card** / **evidence card** – the only text the judge sees.
- **Judgement** – a cached judge answer keyed by a hash of the backend's cache material (for
  OpenAI Decisions: model, question payload and exact input).
- **Fit** – the judge's score of a track's evidence card against the taste card, used as log-odds.
- **Exploration** – historical queue slot metadata only. Current tracks use one score order;
  discovery-person exploration is independent.
- **Line-up** – the set of DJs credited on a set; a b2b or radio show counts once.
- **Yield** – a search target's good new finds per set of one source, credited to that source's first
  set with the track and shrunk towards that source's average (`discovery/search_plan.py`).
- **Freshness** – a contribution that halves with days since the latest set playing the track,
  dated by the set's `recorded_at`, which each source fills.
- **Signal** – a per-track value a source reports (`track_signals`, one current value per track,
  source and name; a missing observation keeps the last). **Global plays** is 1001tracklists'
  `plays` signal, read from set pages, and feeds the `popularity_1001tracklists` feature. Our
  fetched set count only reflects whom we searched.
- **Provider** – a plugin holding tracks to link to (Tidal), maybe with a review playlist. A
  **link** is a track's match on one provider (`track_links`).
- **Run** – one recorded execution of a long task (`runs` table), `running`, `done`, `blocked` or
  `failed`.

## Invariants

- Recording identity is derived in `db/identity.py` and consumed through `Corpus`. Keep raw IDs,
  crate snapshots and review history intact; equivalent recordings share eligibility and count
  once in evidence and learning. Conflicting reviews stay excluded until a deliberate new review.
- `identity repair --dry-run` opens read-only without migration. Apply backs up before changing
  derived keys/credits and refuses ambiguous preference moves. Keep repair idempotent. Source URL
  identity belongs to each source plugin; preserve unknown query parameters and feed editions.

- Collection plugins only read: never open a collection's source for writing. rekordbox
  databases are copied to `collections.rekordbox.copy_dir` first.
- A collection that fails to read keeps its previous owned copies while the others save, and
  the sync fails naming it. `legacy` copies (owned tracks from before migration 3) count until a
  sync in which every enabled collection succeeds.
- Taste lives in the database (`settings`, `person_prefs`, `traits`, `reviews`, followed `feeds`). `config.yaml`
  holds infrastructure only.
- No taste is hard-coded. Learned weights start at neutral priors (`ranking.PRIORS`) and train only
  on the owner's reviews. Nothing is imported from v1: the database starts from the collections
  and freshly fetched tracklists.
- Crate assessments persist exact-input fit, trait and intent answers. Requests never become taste.
  Keep unknown cached features null, and never make review/undo/track-detail reads spend API calls.
- The judge judges every eligible candidate. Add no shortlists or per-set caps: the owner rejected
  hidden limits on the queue.
- Current recommendations withhold tracks missing exact-input fit or active trait assessments
  (and intent answers when requested). Report readiness and withheld counts; never silently
  substitute freshness-only rankings. Reads remain cache-only, including after invalidation.
- Preferences act once, as visible score adjustments; keep them off the taste card.
- A score is the sum of its contributions, and `tracks show` must show every one. Reasons come
  from facts, never from model-written text.
- A producer `block` always excludes. Judge errors and refusals give null features, never a
  default score; a backend raises `JudgeUnavailable` (such as a rejected key) to stop further
  requests in that operation. A backend must keep its cache material stable, and a signal's `card_label` and
  values must not change, or every candidate is re-judged.
- Scraping is headless by default: a challenge page ends that source's search as `blocked` and
  starts its backoff (`backoff:<source>`); the other sources still run and the run ends
  `blocked`. Only the CLI may ask for `--headed`. Add no anti-detection beyond the
  carried-over extractor.
- Only `playlist sync` (CLI or API) changes a provider playlist. MCP cannot start it, nor
  `integrations login`.
- Schema changes: append a script to `db/migrations.py`; never edit an applied one. The schema
  was squashed on 14 October 2026 for the clean slate; older databases are refused.
- Run events are redacted before persistence under existing run IDs. Keep the last 200 events
  for the newest 100 runs, pruning only on writes; retain run summaries. Login instructions
  remain transient. `diagnostics show` opens read-only without migration, creation, pruning,
  judging or provider calls, and reports incompatible schemas. Replay is separate.
- Secrets come from the environment variable named in config or, when unset, the first existing
  file: `/run/secrets/...` in the container, git-ignored `.local/secrets/...` on the Mac.

## Conventions

- Web app source lives in `ui/`: dependency-free ES modules, CSS and native accessible HTML
  controls, built with Node. This keeps the Library design independent of component-kit defaults
  and needs no package downloads. Edit the source, then rebuild the tracked `api/static/` assets;
  the container builds them too. `make test`, `make lint` and `make format` include the frontend.
- The web app shows factual listening context, with scoring internals kept in CLI/MCP. Preserve
  optimistic review reconciliation: an HTTP error can follow a successfully saved verdict.
  People, Tuning, Activity and saved history use separate modules and share the run
  controller in `activity.js`. Successful digs return to the current recommendations. Preserve crate
  origin on review undo after navigation and preserve deep links through token enrolment.
  Preserve custom settings/traits unless explicitly changed; save settings one field at a time.
  Only the app shell, `/assets/` and `/health` are public; API and MCP requests require the bearer
  token. Playlist updates require confirmation in the UI.

- British English. Python 3.12, Ruff (line length 100), uv for dependencies.
- Tests share helpers and Decisions doubles (through the OpenAI backend) in `tests/conftest.py`; an autouse fixture removes any
  real `OPENAI_API_KEY` or `CRATE_DIGGER_OPENAI_API_KEY` and runs each test in a temporary directory, so neither the
  environment nor `.local/secrets` reaches the API.
- Tests register fake plugins with `monkeypatch.setitem(REGISTRY.plugins, (kind, name), cls)`
  (see `tests/test_collection.py`).
- `skills/crate-digger/SKILL.md` is the Hermes skill; update it when MCP tools change.

## Artwork and playback

- `ArtworkProvider` is an optional provider capability. Candidates carry optional `artwork_url`
  and `embed_url` in existing link evidence; `person_artwork` stores provider-specific photos,
  misses and errors. Providers return metadata and never write the database.
- `providers/artwork.py` enriches explicit ordered track IDs inside sync, crate creation and
  links match. A shared `enrichment.lookup_budget` (default 200, a third reserved for photos)
  bounds catalogue requests only; reads never
  look up artwork. Optional failure preserves a saved crate; explicit matching stays honest
  about failures. Backfill covers already-linked tracks in the latest crates and reviewed list.
- Tidal placeholders are never stored. The UI allows only resources.tidal.com images and
  embed.tidal.com track frames. One frame follows selection and moves between the desktop bar
  and phone sheet. Leave Tidal's browser login flow intact; its session is independent of the
  catalogue/device login. Only playlist sync writes playlists.

## Judged discovery selection

- Automatic fetch/sync uses plugin-neutral cached person scores, in batches of at most 50.
  Full potential population IDs define batch positions before block/cooldown filtering;
  only eligible people enter evidence. Notes, collection credits, plays, listening sessions,
  ratings and explicit reviews inform the judge; explicit preferences and heuristic scores stay
  outside. Fetched sets, selector associations and predicted finds never influence selection.
- `discovery/search_selection.py` uses the shared 0–4 rubric plus one existing DJ adjustment
  for normal order, preserving exploration, blocks, source backoff/cooldowns and search limits.
  Any unknown/invalid answer or disabled/unavailable judge causes whole-source deterministic
  fallback. Never mix partially judged values with fallback scores or chunk-relative choices.
- Fallback adds collection support and one DJ adjustment. Automatic candidates are collection
  credits and positive DJ preferences; source-only people need a positive preference or manual
  addition. Collection credits remain eligible for exploration at any assessment score.
  Artist-search cooldowns default to seven days for every outcome. `search_target_notes` guides
  search assessments only. Preserve credit roles/versions in evidence so remix ownership does
  not imply endorsement of the original artist's sets.
- Dry-run/API plan/People paths are cache-only and read-only. Fresh assessments occur only
  inside explicit fetch/sync, including prepare-only runs, never during source backoff or
  named-person requests. Explicit artist lists preserve their supplied order and skip feeds;
  an empty list is invalid. Preparation never searches sources or saves crates. Selected
  plans, actual checks, logical finds and spend stay visible in runs. Track ranking, learner
  labels and repetition policy are independent. See `docs/search-selection.md`.


## Activity taste rollout

`taste_model` defaults to `legacy`. For history ingestion, activity weighting, scoped remixer
preferences, shared context or evaluation changes, read `docs/evolving-taste.md`. Validate
migrations and sync on an isolated database and rekordbox copy directory before live activation.
Keep track batching disabled pending owner-review evaluation; discovery-person batching is separate.
