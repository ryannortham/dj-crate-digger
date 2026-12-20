# AGENTS.md

Crate Digger v2: finds tracks DJs play that the owner does not own, and ranks them with weights
learned from the owner's own reviews. One user per install. Python CLI, FastAPI HTTP API with a
built web app, and an MCP server for Hermes, all thin adapters over `app/services.py`.
[README.md](README.md) is the user-facing command and config reference.

## Project planning

The shared Obsidian Vault holds project intent, decisions and implementation Plans.
In hosted T3/Codex, use the user-level `vault` skill and start with
`vault read "path=Personal/Projects/DJ Crate Digger/DJ Crate Digger.md"`.
Read the live Vault `AGENTS.md` before editing its notes. This repository's guidance,
docs and current code own implementation behaviour; dated vault records may describe
superseded designs. Keep authorised documentation updates in the owning note or Plan.

## Where to work

The canonical checkout is `~/Code/dj-crate-digger` on branch `main`. The v2 worktree is
retired. The native installation keeps its configuration and data under
`~/Library/Application Support/Crate Digger`, outside the checkout; the git-ignored
`config.yaml` links to that configuration. `.local/` is for disposable development state.
Preserve the external state when replacing or removing checkouts. The remote is the private
GitHub repository `ryannortham/dj-crate-digger`.

## Commands

- `make init` installs dependencies and browsers. `make browser-audio` sets up Linux test audio. Rootless Debian-family checkouts reuse a runtime in `.local/browser-audio`; browser fixtures find it directly. For changes, use
  `make check-change FILES="path/to/changed.py ..." CHECK_ARGS="--format"` with this task's files;
  preview with `CHECK_ARGS="--plan"`. Read the selected scope and add affected callers using
  `--test tests/test_example.py` (repeatable). See [focused verification](docs/verification.md)
  for selection rules, browser coverage, deleted files and full-check triggers.
- Run `make verify` for integration checkpoints, widespread changes or explicitly requested full
  verification. Report checks run and material omissions; expand scope when impact is uncertain.
- `make build` builds the container image; `make serve` runs API, page and MCP on :8000

## Test runtime

- Use the cheapest test that can reproduce the regression. Prefer Vitest for UI logic
  and pytest for service and API behaviour. Reserve Playwright for browser behaviour.
- When adding browser steps, expanding a test matrix or changing shared setup, compare
  the affected tests before and after. A longer journey can slow CI even when the case
  count stays flat. Report material increases and the coverage they buy.
- Remove duplicate work while preserving regression coverage and required checks.
  See [test design](tests/AGENTS.md) and [timing commands and targets](docs/verification.md#test-runtime).

## Visual checks

After `make init`, run this from the repository root to rebuild the UI, start an
isolated preview on a free loopback port, sign in and capture populated and empty
screens in Chromium. The server and database are temporary.

```sh
CRATE_DIGGER_SCREENSHOTS=1 CRATE_DIGGER_REQUIRE_BROWSERS=1 make check-change FILES="tests/test_web_visual_preview.py tests/test_web_empty_states.py"
```

Open `.local/visual-dev/desktop.png` (1440×900) and `.local/visual-dev/phone.png`
(390×844) after a passing run. Check the empty states alongside them in
`*-1440.png` and `*-390.png`. Look for blank sidebars, duplicate messages and raw
errors. For other screens, adapt the Playwright steps to the task and wait for the intended
content. Run the focused checks for the actual changed files as well.

For interactive inspection, run `make web` then
`uv run --frozen --with playwright==1.63.0 python tests/test_web_visual_preview.py`.
Open `http://127.0.0.1:8765` and sign in as `owner` using the fixture password
in `tests/auth_helpers.py`. Use these details only on this disposable server.
Stop with Ctrl+C. Each launch starts with fresh sample data.

## How it works

1. `collection sync` reads each enabled collection plugin (rekordbox), stores
   its copies in `owned_copies`, and recomputes `tracks.owned` and merged metadata from them.
2. `tracklists fetch` runs each enabled tracklist source (1001tracklists): one that searches
   people uses its own search target plan (`discovery/search_plan.py`), then one with feeds
   reads the current edition of each feed the owner follows. Sources return `Tracklist`s (DJ
   sets, charts, playlists) with per-track signals (global plays), and every track is stored.
   `sync` runs both steps as one run.
3. `Ranker` (`ranking/scorer.py`) builds a `Corpus` of facts, asks the `Judge` for fit answers
   (cached by exact input; the active `JudgeBackend` answers), and sums contributions per
   candidate into the queue.
4. `tracks review` stores a verdict and updates ranking locally without paid calls. Song
   assessments use bounded review deltas with frozen weights.
   `taste_reviews` freezes the review examples used in assessment. Successful `sync` and explicit
   `model train` refresh that snapshot; ordinary reads/reviews never refresh it. Track details
   are cache-only too. Exclude each judged track from the snapshot even after its review is cleared.
5. Successful `sync` refreshes the universal current ranking, without saving a crate. Queue
   pagination takes slices of that same score order; there are no exploration slots or artist
   quotas. Saved history and legacy crates are retired. `review_history` records every verdict
   change or clear, separate from current `reviews`.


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

Each external system is a plugin of one kind: `collection`, `source`, `judge`, `provider`,
`downloader` or `importer`. It
subclasses the kind's protocol (`CollectionSource`, `TracklistSource`, `JudgeBackend`, `Provider`, `Downloader`, `Importer`, with
`ReferenceResolver` as an optional provider capability) and has `name`, `label`, `capabilities`, its
own pydantic config (`config_model`, `extra="forbid"`), `health()` setup hints and, with the
`login` capability, `login()`. `status` next steps and `integrations list` come from those hints,
so shared code never names a vendor. Register a plugin in `integrations/__init__.py` (no entry
points); config sections are keyed by its name (`collections.<name>`, `sources.<name>` and
`providers.<name>`, `downloaders.<name>` and `importers.<name>` with `enabled`; `judge.backend` plus `judge.<name>`).

- A tracklist source declares capabilities `people` (`search`), `feeds` (`feeds()` and
  `read_feed()`, raising `SourceBlocked` on a challenge) and `url` (`fetch`, routed by
  `url_patterns` for `tracklists add`), and its `signals`; shared code turns each signal into a
  learned feature, a fact and an evidence-card line, so ranking never names a source.
- A provider searches (`search(TrackRef)` returns `Candidate`s), or implements
  `ReferenceResolver.resolve` for source-backed links. Shared `providers/` code applies matching,
  fallback policy and cooldowns. Keep vendor HTTP under `integrations/`; never execute returned media HTML. Raw media references
  retain tracklist provenance. `links backfill` loads only selected/current-queue source pages.
- Link evidence records candidate identity and provenance. Force rechecks successful links;
  errors preserve them, confirmed misses invalidate them, and replacements save atomically.
  Partial lookup runs retain outcomes and end failed. Keep disabled providers' stored links.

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
- `collection_host/` – independently packaged native snapshot service, reader plugins and native startup/build scripts; its README owns the versioned wire contract and ACCEPTANCE.md records physical-platform gaps.
- `collection/` – `source.py` (`CollectionSource` and the shared `LibraryConfig`), `filters.py`
  (artist and genre exclusions), `sync.py` (per-collection copies and the merge)
- `discovery/` – `source.py` (`TracklistSource`, `Feed`, `Signal`, the shared `FetchConfig`), `fetch.py`
  (fetching from each enabled source), `manual.py` (adding one set by hand),
  `search_plan.py` (collection-backed candidate population, fallback order and exploration)
- `acquisition/` – durable downloads, independent coordinator, subprocess supervision and audio verification
- `providers/` – `provider.py` (`Provider`, `Candidate`, `ProviderConfig`),
  `matching.py` (query variants, credit checks and fuzzy scoring), `links.py` (linking queue
  tracks)
- `judging/` – `questions.py` (backend-neutral), `backend.py` (`JudgeBackend`) and the cached
  `Judge` (`judge.py`)
- `ranking/` – `corpus.py` (in-memory facts and code features), `cards.py` (taste and evidence
  cards), `scorer.py` (scoring, queue, learner), `evaluation.py` (the evaluation gate),
  `learn.py` (logistic regression and AUC)
- `integrations/` – the registry, and one folder per vendor with its plugin in `plugin.py`:
  - `rekordbox/` – choosing a healthy copied master.db (`source.py`) and
    reading it (`library.py`)
  - `tracklists_1001/` – `extractor.py`, the Playwright extractor carried over from v1 (keep its
    scraping behaviour unchanged apart from reading each track's global play count, reporting
    progress and its public single-page `load`), and `plugin.py`, the source that parses
    titles into curators, event and date and reports the `plays` signal
  - `browser.py` – the shared Playwright launch helper and `BrowserConfig`
  - `openai_decisions/` – the Decisions API as the judge backend; `tidal/` – the Tidal
    provider (search, device login)
  - `beatport/` – account login, catalogue search and labelled MP3 previews;
    read `docs/beatport.md` for capability evidence and live acceptance requirements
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
  each has its own plan and search target cooldowns (`search_target_checks`).
- **Feed** – a chart or playlist a source publishes again and again; the owner follows feeds
  (`feeds` table, taste) and each fetch reads the current edition after `fetch.feed_cooldown_hours`.
- **Search target** – a person searched on a source to find their tracklists.
- **Producer** and **DJ** – independent roles of a person; preferences for one never affect the other.
- **Judge** – the model answering fit and intent questions through one active backend
  (OpenAI Decisions by default); `judge_enabled` switches it.
- **Taste card** / **evidence card** – song assessment text. Song assessment uses bounded collection and review context.
- **Judgement** – a cached judge answer keyed by a hash of the backend's cache material (for
  OpenAI Decisions: model, question payload and exact input).
- **Fit** – the judge's score of a track's evidence card against the taste card, used as log-odds.
- **Exploration** – historical queue slot metadata only. Current tracks use one score order;
  collection-person exploration is independent.
- **Line-up** – the set of DJs credited on a set; a b2b or radio show counts once.
- **Yield** – a search target's good new finds per set of one source, credited to that source's first
  set with the track and shrunk towards that source's average (`discovery/search_plan.py`).
- **Freshness** – a contribution that halves with days since the latest set playing the track,
  dated by the set's `recorded_at`, which each source fills.
- **Signal** – a per-track value a source reports (`track_signals`, one current value per track,
  source and name; a missing observation keeps the last). **Global plays** is 1001tracklists'
  `plays` signal, read from set pages, and feeds the `popularity_1001tracklists` feature. Our
  fetched set count only reflects whom we searched.
- **Provider** – a plugin holding tracks to link to (Tidal). A
  **link** is a track's match on one provider (`track_links`).
- **Run** – one recorded execution of a long task (`runs` table), `running`, `done`, `blocked` or
  `failed`.

## Invariants

- Recording identity is derived in `db/identity.py` and consumed through `Corpus`. Keep raw IDs,
  review history intact; equivalent recordings share eligibility and count
  once in evidence and learning. Conflicting reviews stay excluded until a deliberate new review.
- `identity repair --dry-run` opens read-only without migration. Apply backs up before changing
  derived keys/credits and refuses ambiguous preference moves. Keep repair idempotent. Source URL
  identity belongs to each source plugin; preserve unknown query parameters and feed editions.

- Collection plugins only read: never open a collection's source for writing. rekordbox
  databases are copied to `collections.rekordbox.copy_dir` first.
- A collection that fails to read keeps its previous owned copies while the others save, and
  the sync fails naming it. `legacy` copies (owned tracks from before migration 3) count until a
  sync in which every enabled collection succeeds.
- Taste lives in the database (`settings`, `person_prefs`, `reviews`, followed `feeds`). `config.yaml`
  holds infrastructure only.
- Assessments use the fixed `ASSESSMENT_POLICY`; legacy free-text taste settings stay stored
  but are omitted from settings and model inputs. Learned weights start at neutral priors
  (`ranking.PRIORS`) and train only on the owner's reviews. Nothing is imported from v1: the database starts from the
  collections and freshly fetched tracklists.
- Assessments persist exact-input fit answers. Requests never become taste.
  Keep unknown cached features null, and never make review/undo/track-detail reads spend API calls.
- Each dig assesses all newly discovered eligible recordings plus the previous top 500 eligible
  recordings. This limits refresh spend, never queue membership. Keep earlier same-model fits
  usable with timestamp/context provenance and their original feedback baseline. See
  [docs/local-feedback.md](docs/local-feedback.md) for sampling, checkpoints and retry semantics.
- Recommendations require a usable fit (and an exact intent answer when requested). Report current,
  retained and withheld counts; never substitute freshness-only rankings. Reads remain cache-only.
- Preferences act once, as visible score adjustments; keep them off the taste card.
- A score is the sum of its contributions, and `tracks show` must show every one. Reasons come
  from facts, never from model-written text.
- A producer `block` always excludes. Judge errors and refusals give null features, never a
  default score; a backend raises `JudgeUnavailable` (such as a rejected key) to stop further
  requests in that operation. A backend must keep its cache material stable, and a signal's `card_label` and
  values must not change, or every candidate is re-judged.
- Scraping is headless by default: a challenge page ends that source's current search as
  `blocked`; the other sources still run and the run ends `blocked`. A new attempt can run
  immediately. Keep source-wide pause timers out of searches and reference refreshes.
  Only the CLI may ask for `--headed`. Add no anti-detection beyond the
  carried-over extractor.
- MCP cannot start `integrations login`.
- Schema changes: append a script to `db/migrations.py`; never edit an applied one. The schema
  was squashed on 14 October 2026 for the clean slate; older databases are refused.
- Run events are redacted before persistence under existing run IDs. Keep the last 200 events
  for the newest 100 runs, pruning only on writes; retain run summaries. Login instructions
  remain transient. `diagnostics show` opens read-only without migration, creation, pruning,
  judging or provider calls, and reports incompatible schemas. Replay is separate.
- The instance API key is app-managed beside the database after one-time legacy import; rotation never reimports an old environment/mounted key. Owner/session state is in SQLite. Other secrets come from the environment variable named in config or, when unset, the first existing
  file: `/run/secrets/...` in the container, git-ignored `.local/secrets/...` on the Mac.

## Conventions

- Web app source lives in `ui/`: React and TypeScript, built with Vite and Tailwind CSS.
  Use shared shadcn/ui components for controls and `styles.css` for layout and theme tokens. Install dependencies
  with `npm --prefix ui ci`. Edit the source, then rebuild the tracked `api/static/` assets;
  the container builds them too. Focused checks rebuild assets once when needed; `make format`
  only formats. `make test` and `make verify` include frontend verification and asset builds.
- Motion uses the shared `--motion-*` and `--ease-standard` tokens in `styles.css`.
  Use `ScreenTransition` for route changes, `TrackTransition` for track content and
  `usePanelMotion` for panel toggles. Capture the stable workspace across layout changes;
  reserve loading geometry from the same layout as loaded content. Extend existing motion
  tests for token overrides, interrupted navigation and reduced motion (no new cases).
- The web app shows factual listening context, with scoring internals kept in CLI/MCP. Preserve
  optimistic review reconciliation: an HTTP error can follow a successfully saved verdict.
  Screens live in `ui/src/features/` and share the run provider in `runs.tsx`.
  Successful digs stay on On Deck with collapsed progress and the top ten recommendations
  from their imported sets. After success, queue one next batch for background set/portrait
  preparation through the existing runner, without importing or judging tracks. Next Dig
  advances the batch and resets the sidebar; leaving and
  returning prepares the next dig. Review buttons toggle the saved verdict;
  pending settings drafts survive navigation.
  Preserve custom settings unless explicitly changed; save settings one field at a time.
  Owner login protects browser API/audio/events; the instance bearer key protects integrations and MCP.
  The shell, assets, health and auth bootstrap are public, without library access. Only exact POST
  `/api/collection-hosts/register` accepts a short-lived enrolment bearer. Host management requires
  an owner browser session. See `docs/owner-login.md` for setup, recovery and proxy requirements.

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
- `providers/artwork.py` enriches explicit ordered track IDs inside sync and
  links match. Automatic post-dig enrichment prioritises recommendations from that run
  (all finds, not just the sidebar ten), then rechecks missing listening links in the ranked top
  1,000 for every enabled provider. Preserve successful links across equivalent recordings;
  respect miss/error cooldowns and share the same per-provider budget across both selections.
  Supplementary cover/portrait/biography lookups remain scoped to fresh finds; wider reviewed-track
  backfill belongs to explicit links match. An empty combined selection makes no provider calls.
  Providers run concurrently with independent `enrichment.lookup_budget` allowances
  (default 200 each, overridable with `providers.<name>.lookup_budget`); listening links use the
  allowance before missing covers, portraits and biographies. Budgets bound provider requests only; reads never
  look up artwork. Optional failure preserves current recommendations; explicit matching stays honest
  about failures. Next-batch portrait preparation remains separate from post-dig track lookups.
- Provider placeholders are never stored. The UI accepts images only from resources.tidal.com
  and geo-media.beatport.com. One native audio element follows selection across desktop and phone.
  The authenticated relay pins ranges to the prepared provider; Beatport samples use only
  geo-samples.beatport.com. Label previews, and keep account tokens and media locations server-side.
- Beatport is disabled by default. Its account connection supports previews;
  full streaming remains unverified and unimplemented. Biographies use verified artist IDs and
  the provider's remaining budget. Historical supplementary covers remain in
  track_artwork. Every enabled provider matches independently; `fallback_only` affects automatic
  playback preference only. Biography precedence applies on display, without gating lookups. Verified person IDs
  survive missing photos in person_artwork. Reads remain cache-only.

## Search selection

- `discovery/search_plan.py` chooses people locally from collection credits and positive DJ
  preferences using collection support plus one DJ adjustment. Preserve exploration, blocks,
  individual search cooldowns and search limits. Remix ownership supports its credited maker;
  indirect original credits remain eligible for exploration. Source-only people need a positive
  DJ preference or manual addition. Fetched sets and model predictions do not affect selection.
- Search planning and fetching make no judge calls. Decisions assesses songs only. Keep person
  assessment prompts, caches and search-guidance settings out of this path.
- Dry-run/API plan/People paths are read-only. Preparation updates the collection only for sync,
  returns a local plan, and never searches sources or ranks tracks. Explicit artist lists preserve
  supplied order and skip feeds; an empty list is invalid. Selected plans, actual checks and
  logical finds remain visible in runs. See `docs/search-selection.md`.


## Song taste and local feedback

Song assessment with bounded immediate local feedback is the sole taste engine.
For history ingestion and activity weighting, read [docs/evolving-taste.md](docs/evolving-taste.md).
For review effects, manual adjustments, frozen coefficients and assessment reuse, read
[docs/local-feedback.md](docs/local-feedback.md). Preserve exact song input hashes and retained
assessment feedback baselines. Search selection remains independent and makes no judge calls.
Validate migrations on an isolated database before live activation.
Affinity edits store offsets from automatic evidence. On review changes, discard excess at
either limit so the next opposing vote immediately moves the rating.
The web sliders show effective Producer and Selector trust from `roles`. Save each target
as an offset from that role's automatic review value. Keep `display_roles` out of the editor.


## Track genres

`genres/` stores personal buckets separately from concepts, raw provider observations and taste
judgements. Read [docs/track-genres.md](docs/track-genres.md) for routing, bootstrap and budgets.
Genre enrichment follows verified matches and the cached current-recommendation gate;
reads/reviews and Settings recomputation stay local.
Keep derived assignments out of ranking inputs, and never overwrite imported collection genres.


## Downloads

For acquisition changes, read [docs/download-queue.md](docs/download-queue.md). Downloads use
a separate durable coordinator, job history and SSE stream; preserve simultaneous digging/playback.
Streamrip and Beets run in the container's isolated acquisition environment. Keep vendor imports
under integrations. Crate Digger's resolved personal genre is authoritative for exported tags.
Collection ownership still comes from collection sync. Activation requires exclusive managed import
ownership of the chosen destination; coordinate other writers only when sharing that directory.
Development checks use disposable audio
and databases. The Downloads screen has On Deck and History; queued/running work uses the progress
sidebar and shared Trace/toast primitives.

## Remote collection hosts

Read `docs/collection-hosts.md` for pairing, identity-preserving migration and revocation.
Plugin names select local reader code; stable instance IDs own imported copies/history. Each
remote library maps (host_id, collection_id) to one local instance. Disconnection preserves its
last imported data; explicit confirmed disable removes its ownership contribution. Migrate only
after rehearsal/backup and preserve IDs/reviews/history/acquisition state. The native service
owns vendor parsing and the independently versioned snapshot contract. Snapshot reads validate
pinned HTTPS identity before credentials, enforce destination/resource bounds and reject fallback,
partial, mismatched or older captures. Test connection enumerates without importing or judging.
Public deployment and physical macOS/Windows acceptance are separate from fixture verification.
