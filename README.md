# Crate Digger

Finds tracks that DJs play which are missing from your collection, then ranks them using weights
learned from your own reviews. It reads your collection (rekordbox),
fetches tracklists (DJ sets, charts and playlists) from sources such as 1001tracklists, and links queue tracks to track providers
(Tidal and optional source-backed SoundCloud), keeping a provider playlist in step with the queue. Each of these is an integration: `crate-digger integrations list` shows them with what
each needs.

## Setup

```sh
make init                            # Python packages, Chromium and the web app (Node 24+)
cp config.example.yaml config.yaml   # edit paths; omit keys to use Mac defaults
# The judge's OpenAI Decisions backend (switches fit on): an OpenAI platform key, in a file
mkdir -p .local/secrets && pbpaste > .local/secrets/openai_api_key && chmod 600 .local/secrets/openai_api_key
```

First run, in order:

```sh
uv run crate-digger status            # creates the database and lists what is missing
uv run crate-digger sync --headed     # collection, then tracklists; solve any challenge once
uv run crate-digger queue list        # or `serve` for the review page
```

The browser profile saved by `--headed` lets later runs go headless; they never wait for input.
Then, every few days: `sync`, `queue list`, and `tracks review ID up|down|dismiss` (or the review
page). Recommendations require current taste assessments. Missing, stale or unanswered fit
or active trait assessments withhold that track; the app shows how many are waiting. Existing
valid cached assessments remain readable without an API key. Reads never trigger paid calls;
run an explicit `sync` to assess new or changed candidates. Learned weights require at least
three thumbs-up and three explicit thumbs-down, plus a passing validation check.

## Commands

Run `crate-digger --help`, or `--help` on any command for what it reads, writes and prints.

| Command | Purpose |
|---|---|
| `status` | Counts, model state, recent runs and the next steps |
| `sync [--headed] [--dry-run]` | `identity repair [--dry-run]` | Preview or repair recording keys and credits; report aliases/conflicts and save a backup before applying |
| `collection sync`, then `tracklists fetch`, as one run |
| `collection sync [--collection NAME]` | Owned tracks from every enabled collection, or just one |
| `tracklists fetch [--source NAME] [--artist NAME]... [--dry-run] [--headed]` | Search people in each source's plan order, then read followed feeds; store new tracklists. `--dry-run` shows each plan and the feeds due |
| `tracklists add (--url URL \| --file PATH\|-) [--title TEXT]` | One tracklist from a link (read by the source whose URLs match) or a DJ set's `Artist - Title` lines |
| `tracklists list [--limit N]` | Stored tracklists with their kind, newest first |
| `feeds list [--source NAME] [--available]` | Feeds you follow, and with `--available` those the sources offer |
| `feeds follow\|unfollow SOURCE FEED` | Follow a chart or playlist so `tracklists fetch` reads it |
| `queue list [--limit N]` | Current relevance-and-freshness ranking; optional limit/offset only page it |
| `tracks show ID` | Every score contribution and the facts behind it |
| `tracks reviewed [--verdict up\|down\|dismiss] [--limit N] [--offset N]` | Current reviewed tracks, newest first |
| `people list [--role producer\|remixer\|dj] [--preference LEVEL] [--search TEXT] [--limit N] [--offset N]` | People ordered by evidence, with separate producer, remixer and DJ preferences |
| `people search QUERY [--limit N]` | Search stored people and connected catalogues without changing the collection or taste |
| `people history [--source NAME] [--search TEXT] [--limit N] [--offset N]` | Latest searches, exact sets, historical recommendations and current review feedback |
| `people show ID --role producer\|remixer\|dj [--limit N] [--offset N]` | A person's recent tracklists and reviewed tracks |
| `tracks review ID up\|down\|dismiss\|clear [--crate-id ID]` | Record a verdict change and retrain |
| `tracks history [--track-id ID] [--month YYYY-MM] [--verdict up\|down\|dismiss\|clear]` | Review changes with the current verdict alongside |
| `crates create [--name TEXT] [--intent TEXT] [--selector NAME] [--event TEXT] [--genre TEXT] [--limit N]` | Save regular recommendations, or a ranked request using stored tracklist filters |
| `crates list [--kind regular\|requested]` / `crates show ID` | Saved selections in their original order, with current verdicts |
| `prefs list\|set\|remove` | Producer, remixer and DJ preferences |
| `traits list\|set\|remove` | Your yes/no questions about tracks |
| `settings list\|set` | Taste settings |
| `links match [--provider NAME] [--force]` | Link the queue; force rechecks successful links as well as misses |
| `links backfill --provider NAME [--track-id ID] [--force]` | Refresh missing source media references for explicit IDs or the cached current queue |
| `playlist sync [--provider NAME] [--dry-run]` | Make each provider playlist hold the top of the queue (links first) |
| `integrations login NAME` | Device login for an integration that needs one, such as `tidal` |
| `outcomes history [--track-id ID]` | Factual discovery, collection, exposure, success and review chronology |
| `outcomes display PRESENTATION --track-id ID` | Idempotent receipt for an observed web display |
| `model train\|eval` | Retrain; evaluation gate (`eval --no-judge` for offline) |
| `integrations list` | Every collection and judge backend: enabled, capabilities, setup hints |
| `runs list\|show ID` | Recorded runs of long tasks |
| `serve` | Review page, HTTP API and MCP server |

Output: stdout carries the result, a readable summary by default or the full result with
`--json`; stderr carries timestamped progress lines. Exit codes: 0 done, 1 failed, 2 blocked (the
source served a challenge page and is backing off) or a usage error. Commands never prompt, except
`--headed` waiting for you to solve a challenge.

Long tasks (`sync`, `collection sync`, `tracklists fetch`, `tracklists add`, `model train|eval`,
`links match`, `playlist sync`, `crates create`, `identity repair` and `integrations login`) are recorded as runs. One name covers
every layer: `tracklists fetch` is service method `tracklists_fetch`, run kind `tracklists-fetch`
and MCP tool `tracklists_fetch`.

## Recording identity and repair

A shared recording identity keeps equivalent tracks out of recommendations when you own or
have reviewed any variant. It tolerates reordered/redundant artist credits and extended labels,
while preserving different remixers, edits, VIPs, acappellas and instrumentals. Ambiguous artist
matches stay separate. Equivalent candidates appear once; sets and discovery yield count each
recording once. `tracks show` includes the matched owned ID and the original IDs.

Existing IDs, crate order, review history and provider links stay stored. Conflicting reviews
exclude the recording from recommendations and learning until you give a new verdict on any
of its IDs. That verdict applies across the equivalent recordings; clearing it makes the
recording eligible again. Conflicting provider links stay stored and are reported by repair.

Run `identity repair --dry-run --json` to inspect existing data without migrations, writes or
network calls. `identity repair` saves a sibling SQLite backup, then atomically corrects derived
keys, credits and unambiguous producer preferences. It refuses ambiguous preference moves or
conflicting raw observations. DJ preferences stay separate. Run the preview again to verify
there are no pending changes. Raw artist/title observations and source-page snapshots preserve
future inputs; names discarded by older imports cannot be reconstructed.

1001tracklists URL identity ignores fragments and known tracking parameters. Unknown query
parameters and other sources' URLs are preserved. Feed editions require distinct source URLs;
an attempted overwrite with a different feed date fails explicitly.

To recover, stop every process using the database, preserve the current database and its
`-wal`/`-shm` sidecars elsewhere, and copy the reported backup to the configured database path.
Restart with the same code version. The backup preserves the state before repair, including
all historical IDs. HTTP preview is `GET /api/identity/repair`; apply through the
`identity-repair` run at `/api/runs`. MCP exposes `identity_repair(dry_run=true)` and starts a
repair run with `dry_run=false`.

## Listening links and recovery

`links match --force` can replace a wrong successful link. Ordinary runs keep working links
and respect miss/error cooldowns. Stored candidate title, artist, version and provenance explain
each checked link; legacy links with no evidence remain unverified until checked. Explicit
recording versions must agree, even when a provider lists the remixer among its artists.

A transient failure preserves the old link. A completed search with no valid match explicitly
invalidates it; replacements save atomically. Missing source references preserve existing links
and are reported as unavailable, with an explicit backfill next step. Results list matched, missed, replaced, invalidated
and failed tracks. Other lookups continue after an individual failure, and a partial run is marked
failed with its results retained. Playlist sync stops before playlist writes if lookups fail.
Only `playlist sync` writes a playlist; MCP cannot start it.

SoundCloud is optional: set `providers.soundcloud.enabled: true`. It resolves media references
provided by 1001tracklists, checks deletion flags and SoundCloud's oEmbed response, and returns a
safe external SoundCloud player link or supplied permalink. It never renders returned iframe
HTML. This is source-backed listening, not a catalogue search or proof of collection ownership.
[SoundCloud's oEmbed contract](https://developers.soundcloud.com/docs/oembed) describes the
metadata check. No SoundCloud login is required.

`fallback_only` is shared provider configuration (true by default for SoundCloud): resolve only
queue tracks without a link from an enabled non-fallback provider. Disabled providers' links are
retained. Future source loads save media references automatically. For older data, use
`links backfill --provider soundcloud --track-id ID` (repeat `--track-id` as needed), or omit IDs
for the cached current queue. This explicit operation loads only relevant stored source pages,
respects source challenges/backoff, and updates references without replacing tracklists or
importing the rest of a fetched page. `--force` bypasses reference retry cooldowns, not source
backoff. Then run `links match --provider soundcloud` to resolve the references.

HTTP uses `links-backfill` through `/api/runs`; MCP uses `links_backfill`. Both return a run to
poll. Backfill uses cached judgements only. Ordinary link matching retains normal queue ranking,
which may assess uncached candidates.

## Scoring

A track's score is the sum of contributions:

- **baseline** plus learned weights × features: each source's signals as log(1 + value), such
  as `popularity_1001tracklists` (the track's plays across all 1001tracklists sets, unknown until
  a fetched set page reports it), DJ line-ups (a multi-DJ set
  counts once), co-occurrence with owned tracks in the same sets, collection artist overlap,
  charts and playlists listing the track (`charts`), and the judge's
  **fit**
- **producer preferences**: `block` excludes; `less`, `more` and `favourite` adjust
- **DJ preferences**: `less`, `more` and `favourite` adjust when that DJ played the track; a
  blocked DJ's sets are ignored as evidence
- **traits**: your yes/no questions with weights from −1 to 1 and optional thresholds
- **intent**: a request on `crates create --intent`, saved with its ranked selection
- **freshness**: a boost that halves every `freshness_half_life_days` since the latest set that
  played the track

Reviews train the weights immediately (thumbs down full weight, dismiss reduced), using cached
answers only. Track details, review writes and undo never call the judge. A missing assessment
stays unknown; these reads do not buy an answer just to display the track.

Review examples in the taste card stay stable during listening. A successful `sync`, or explicit
`model train`, applies the latest likes and dislikes and refreshes learned weights; the next
ranking assesses every eligible candidate against that updated taste. Blocked, failed and partial
fetches do not apply new review examples. Migration preserves existing examples and cached answers.
Notes, question text, collection/evidence changes and model changes can still invalidate relevant
cached answers. New uncached queue candidates and new asks can therefore spend API calls.

Requested crates persist fit, trait and intent answers by exact input. Repeating the same request
reuses them; changing the request or evidence asks only the affected questions again. A request is
never added to taste. Crate-creation results include request/token usage and the configured cost
estimate. This is caching, not a spending cap.

Settings to know:

| Setting | Default | Meaning |
|---|---|---|
| `notes` | empty | Free text added to the taste card |
| `search_target_notes` | empty | Owner's search guidance; affects selector assessments only, not track ranking |
| `queue_size` / `exploration_share` | 30 / 0.1 | Legacy stored settings: saved-selection size / retired track exploration; neither limits the current list |
| `judge_enabled` | on when the judge is ready | Ask the judge for fit, traits and intent; `false` turns it off |
| `dismissed_weight` | 0.3 | Sample weight of a dismissal |
| `popularity_max_contribution` | 0.5 | Maximum score adjustment in either direction per learned popularity signal; 0 ignores popularity. Enforced during fitting; changing it returns to baseline until retraining. Raw play counts and cached judge answers stay intact. |
| `producer_adjustments` | less −1, more 0.5, favourite 1 | Score change per producer preference |
| `dj_adjustments` | less −0.5, more 0.15, favourite 0.25 | Score change when a DJ with that preference played the track |
| `freshness_weight` / `freshness_half_life_days` | 1.0 / 90 | Boost for recently played tracks, halving every 90 days since the latest set; 0 turns it off |
| `search_target_good_fit` / `search_target_prior_sets` | 0.75 / 3 | Retained historical outcome settings; neither affects artist selection |
| `search_target_exploration_share` | 0.2 | Share of search slots reserved for little-known artists and DJs |
| `search_target_dj_adjustments` | less −0.5, more 0.5, favourite 1 | Added once to the search score by DJ preference |

### Upgrading discovery names

Search targets were previously called "anchors". On the next normal database open, schema 13
renames the saved discovery settings to `search_target_*` and the per-source check table to
`search_target_checks`. Values, timestamps and history are preserved; selection behaviour is
unchanged. Stop older server/CLI processes before upgrading: older code uses the old table.

In `config.yaml`, rename `fetch.max_anchor_artists` to `fetch.max_search_targets` and each
`fetch.anchor_cooldown_*` key to `fetch.search_target_cooldown_*`, keeping its value. Old config
keys are rejected with their replacement location; aliases are not accepted. Saved taste
settings (`anchor_good_fit`, `anchor_prior_sets`, `anchor_exploration_share` and
`anchor_dj_adjustments`) migrate automatically. If both an old and corresponding new saved key
exist, migration stops and rolls back rather than choosing a value. Inspect the two rows in
`settings`, retain the intended value under one key, then retry. Keep a consistent SQLite
backup before manually resolving such a conflict.

## Durable progress and diagnostics

`runs show RUN_ID` (or `--json`) reads saved progress after restart: event sequence, UTC time,
elapsed seconds, readable line and selected factual fields. Sync status’s **Show saved progress**
opens the same history. Live tasks show their latest status with expandable recent progress.
Completed tasks leave one dismissible receipt with a link to Sync status; successful receipts clear
after eight seconds, while failures and partial artwork results stay until dismissed. Run
completion does not also create a toast. Failed runs retain their cause; runs interrupted by process shutdown
are marked failed on the next runner start and keep their last useful progress.

Each run retains its last 200 events, including lifecycle notices. Event tails are kept for the
newest 100 runs; summaries/results remain. `events_truncated` identifies a retained partial
tail. Older runs, including those recorded before this feature, may have no saved events.
Pruning happens on run/event writes, never reads. Event payloads are bounded to 4 KiB, lines
to 1,024 characters, and raw HTTP/debug bodies are omitted. Freed SQLite pages remain available
for reuse; reads do not vacuum the file.

Configured secrets and common credential patterns are redacted before saving run parameters,
results, errors and events. Live device-login instructions remain available only during the
active login flow; the saved event contains a connection notice without the code or link.

`diagnostics show --json` opens the configured database read-only, without creating it or
applying migrations. It checks schema/integrity, foreign keys, stored ownership/copies,
recording identity, credits, source URL collisions, stored provider-link evidence and cache
coverage. Exit codes are 0 for completed checks without findings, 1 for findings and 2 for an
unavailable database or incompatible schema. API `GET /api/diagnostics` and MCP
`diagnostics_show` return the same report and require authentication.

Checks do not repair data, prune events, contact integrations or spend judge requests.
Equivalent recording IDs remain intentionally retained. Link checks inspect stored evidence,
and cache counts describe stored answers rather than exact-current-input validity. Use
`identity repair --dry-run` for a repair preview or explicit `links match` for live link checks.
This feature does not capture replay manifests or reproduce past recommendations.

## What `tracklists fetch` reads

A **tracklist** is a DJ set, a chart or a curated playlist. Sources find them in two ways:

- **People.** A search target is a person searched on a source (1001tracklists finds their DJ sets;
  a source such as Beatport could find their charts).
- **Feeds.** A chart or playlist a source publishes again and again, such as a genre's top 100.
  You choose them: `feeds list --available`, then `feeds follow SOURCE FEED`. Each fetch reads
  the current edition of every followed feed not read for `fetch.feed_cooldown_hours`; a failed
  read is retried next time.

DJ facts (DJs, events, line-ups, co-occurrence, DJ preferences) come from DJ sets only; charts and
playlists add the `charts` feature and a line on the evidence card, and every kind counts towards
freshness. `tracklists fetch --dry-run` shows each source's plan in order and its followed feeds.

Automatic search candidates come from your collection credits and explicit positive DJ
preferences. The judge uses your collection, listening history, ratings and explicit track
reviews. Fetched sets, overlaps, source-only selectors and past predicted finds do not affect
eligibility, assessment or ordering. The fallback uses collection support plus one DJ adjustment.
Exploration alternates direct collection relationships and indirect credits on owned versions;
collection people remain explorable at any assessment score. Blocked DJs and people that source
searched recently are skipped. A challenge page blocks only that source, which backs off for
`fetch.blocked_backoff_hours`; the others still run.

For fallback collection support, an owned remix/edit counts for its credited version maker,
not automatically for the original artist. Unknown remix credits stay unknown. The existing DJ
adjustment also guides collection exploration; a `less` preference remains soft.

## Configuration

`config.yaml` holds infrastructure only; see [config.example.yaml](config.example.yaml) for every
section. Defaults live in `crate_digger/app/config.py` and, for each integration, in its
`crate_digger/integrations/<name>/plugin.py`. A key from an older layout fails with a message
naming where it moved.

- `library` holds what every collection shares: `root` (tracks outside it are ignored, after
  `path_map` rewrites paths recorded on another machine), `ignored_artists`, `ignored_genres` and
  `preserved_duos` (names such as `Chase & Status` kept whole when splitting artists).
- `collections.<name>` configures each collection, with `enabled`. `rekordbox` takes `mode`
  (`auto`: the newest healthy `master*.db`, falling back to the XML export; or `master_db`,
  `xml`), `db_dir`, `xml_path`, `copy_dir` (databases are copied there and only the copy is
  opened, along with `masterPlaylists6.xml`) and `skip_sampler` (rekordbox's bundled Loopmasters
  loops). Optional `files` (`enabled: true`) also reads audio files named `Artist - Title`
  recursively under `library.root`, including downloads not yet imported into rekordbox.
  It reads filenames, not embedded tags; unrecognised audio filenames are counted in the run's
  source summary, and symbolic links are skipped. It preserves remix/version labels and adds
  no inferred ratings, genres or dates. Run `collection sync` after adding files (a full `sync`
  also does this); queue reads use stored ownership. Keep `rekordbox` first for its metadata.
  Collections listed first win: for each field (genre, BPM, key, year, date added, play count, rating, location) the
  first collection with a value supplies it, and unlisted collections follow in registration
  order.
- A collection that cannot be read keeps the tracks it last reported while the others save, and
  `collection sync` fails naming it. Tracks owned before collections were tracked separately
  count until every enabled collection has synced once.
- `fetch` holds limits every source shares: `max_search_targets` (each source stops once this
  many people yield tracklists), the search target cooldowns per outcome, `feed_cooldown_hours` and
  `blocked_backoff_hours`.
- `sources.<name>` configures each tracklist source, with `enabled`; `tracklists fetch` runs the enabled ones
  in config order. `1001tracklists` takes the extractor's settings (`max_tracklists_per_search`,
  `max_tracklist_age_days`, delays, `user_data_dir` for the browser profile, `debug_dir`) and
  `browser` (`browser`, `headless`, `slow_mo_ms`).
- `providers.<name>` configures each track provider, with `enabled`, `match_threshold` (0–100),
  `search_cooldown_days` (before searching a miss again) and `queue_tracks` (how many top queue
  tracks `links match` and `playlist sync` cover). `tidal` adds `playlist_name` and
  `session_path`. Shared `error_cooldown_hours` defaults to 1; `fallback_only` defaults to false.
  `soundcloud` defaults to disabled with fallback-only resolution and a 20-second request timeout. Disabling a provider hides its stored links until it is enabled again.
- `judge.backend` names the one active judge (default `openai_decisions`), and
  `judge.<backend>` holds its settings, such as `model`, `max_concurrency` and `api_key`.

Each secret comes from its environment variable or, when that is unset, the first file that
exists:

| Secret | Environment variable | Files |
|---|---|---|
| OpenAI platform key (judge `openai_decisions`) | `CRATE_DIGGER_OPENAI_API_KEY` | `/run/secrets/openai_api_key`, `.local/secrets/openai_api_key` |
| API and MCP bearer token | `CRATE_DIGGER_TOKEN` | `/run/secrets/crate_digger_token`, `.local/secrets/crate_digger_token` |

The token is Crate Digger's own password for `serve`, not an OpenAI key. When none is set, `serve`
writes a random one to `.local/secrets/crate_digger_token`; give the same value to Hermes.

## Interfaces

`crate-digger serve` exposes, on one port:

- `/` – Library web app. Open the address printed by `serve`; the browser connects automatically. Review the current queue or revisit reviewed tracks, inspect where tracks were
  played, and use Like, Skip, Dislike and Undo. **Ask** saves a requested crate;
  **Sync** starts a sync run and shows its progress and result. The theme is remembered per device.
- `/health` – unauthenticated health check
- `/api/...` – `status`, `integrations`, `queue`, `tracks/{id}` (and `/review`), `tracklists`,
  `feeds`, `prefs`, `traits`, `settings`, and `runs`: `POST /api/runs {"kind":
  "tracklists-fetch", "params": {...}}` starts a run,
  `GET /api/runs/{id}` reports it with live progress events
- `/mcp` – MCP over streamable HTTP for Hermes; see [skills/crate-digger/SKILL.md](skills/crate-digger/SKILL.md)

The web app automatically creates a browser session, with no token entry. Anyone who can reach
the web app can use your library, so keep it on a trusted network or behind an authenticated proxy.
Browser API calls use an HttpOnly, SameSite cookie and same-origin request checks. API clients
and MCP still use `Authorization: Bearer <token>`; the browser session cannot access MCP.
Runs go one at a time,
with statuses `running`, `done`, `blocked` and `failed`; `--headed` is CLI-only.

Read endpoints also include `/api/tracks/reviewed` (`verdict`, `limit`, `offset`), `/api/people`
(`role`, `preference`, `search`, `limit`, `offset`) and `/api/people/{id}` (`role`, `limit`,
`offset`). Track detail includes each stored appearance and whether it counted towards ranking;
queue facts include the last-seen date. `GET /api/tracklists/fetch?dry_run=true` reads the search
plan without starting a run or opening a browser. These new reads do not request judgements.

The web source is in `ui/`, using JavaScript modules and native HTML controls with no package
dependencies. Node 24 or later builds the app with `make web`; `make serve` rebuilds before
starting the server. Generated assets are included in the Python package, so `crate-digger serve`
also works without Node. After editing the frontend, run `make format`, `make lint` and `make test`.
The container builds the frontend in a separate Node stage.

Tidal-linked tracks show large album covers and a scrolling appearance history beside the
track list. A persistent bottom player provides previous/next, play/pause, seeking and volume
using the existing Tidal device login; its controls move into the track sheet on phones.
Saved-crate shortcuts in the sidebar open your recent selections.
Audio continues when the phone sheet closes or the layout changes; selecting another track stops it. The desktop queue uses compact rows with DJ portraits, the latest set and
review controls. Review buttons and the current verdict sit directly below the player.
Drag the desktop panel edges to resize them. Each panel has a collapse icon in its header;
the library collapses to an icon rail and the player keeps an edge control to reopen it.
Panel widths and collapsed states are saved in this browser.

Run `crate-digger integrations login tidal` if the Tidal session needs reconnecting. Pressing Play
requests a full stream through that saved session and relays its audio through the authenticated
Crate Digger server. Account tokens and signed provider URLs stay on the server; audio is not saved.
The current relay supports unencrypted AAC (HIGH), not lossless or DRM streams, and reports an
error rather than substituting a preview. This uses the unofficial `tidalapi` integration and
depends on Tidal continuing to provide that stream format for the account. “Open in Tidal” remains
available as a fallback. See the [playback verification notes](docs/tidal-playback.md).

Sync enriches current recommendations and their people automatically; explicit legacy crate creation enriches its saved selection.
`links match` also refreshes legacy artwork for already-linked tracks in the latest regular and
requested crates and reviewed tracks. These lookups share `enrichment.lookup_budget` (default 200
catalogue requests per run; a third reserved for people photos). Deferred items continue on
subsequent runs. No limit applies to
judging, track storage or crate size. Photos require a whole-name match, including duos. When a name is ambiguous, matched
track credits can establish the provider artist ID; an ambiguous name-only result is never used.
Missing covers retry after the provider cooldown, and saved portraits refresh after 30 days.
Image load failures try a smaller rendition of the same verified image once; unavailable artwork
uses stable coloured initials. Images load directly from `resources.tidal.com`; playback uses
the same-origin `/api/tracks/{id}/playback` relay. API/MCP reads use stored artwork only. Optional enrichment errors report their
login or failure hints without failing a saved sync/crate; explicit `links match` reports failures. People lists DJs and producers separately, with levels from Block to Favourite and a view of who
will be searched next. Dig a selector or add a tracklist from People. Taste & settings saves each control
individually and preserves custom values; detailed adjustment tables remain available on the CLI.
**New dig** is the landing page and first sidebar item. Next on deck is populated from the
current cached search plan, including its deterministic collection-backed fallback when
assessments are unavailable. Opening the page never starts a sync, catalogue lookup or paid
assessment. Add or remove people, then select **Start dig**; selection edits survive navigation
within the page session. The search dropdown searches stored people and connected catalogues,
including artists outside the collection, and accepts a name without a catalogue match. Choosing
a result preserves its profile and photo in this dig. It does not change taste or the collection.
Artist names link to verified provider profiles; missing photos use initials.

Recommendations contains the current ranked list and Reviewed. Saved history retains earlier
selections. The current list includes every eligible recording, with 50 rows loaded at a time.
Pagination is not a recommendation cap. Reviews remove tracks and undo restores them in the
current order. Freshness uses the latest dated tracklist appearance, not a guessed release date.

Recently searched opens a factual history. Each person's disclosure contains both the sets
checked in their latest search and the distinct tracks recommended from those sets during that
successful dig. Review icons show today's feedback; unreviewed tracks have no icon. The set
count covers newly loaded set pages, not skipped known pages or search results. Recommendation
membership is saved at dig completion and survives subsequent reviews. Older searches and
incomplete digs show unavailable details rather than invented counts. **Back on deck** gives the
automatic repeat date; **+ Add** includes someone earlier and disappears if already selected.
History is read-only and does not replay assessments or provider lookups.

Use `sync --prepare-only` for the same preparation in CLI (or MCP `sync(prepare_only=true)`).
`tracklists fetch --prepare-only` assesses the stored collection without updating it. Both record
assessment spend but save no crate and perform no source searches. Ordinary dry-runs stay read-only.
The final Start dig run updates the collection,
searches exactly that list in order and updates the current ranking on success. Removing someone applies only
to that dig; it does not save a dislike. Explicit lists attempt every name, while source challenges
and backoff can still stop the run. The equivalent CLI is `sync --artist 'First' --artist 'Second'
--source 1001tracklists`; MCP `sync` accepts `artists` and `source` too.
People includes all collection credits, independently of the next plan or cooldowns. Collection
tracks and production/remix counts are separate from tracks a DJ played in their known sets.
Dig activity shows saved progress and collection/link updates. Playlist updates still require
confirmation. Connections and account login are under Taste & settings.
Existing crates keep their original track IDs and order while showing today's verdicts. Sync
updates the current recommendations without saving a crate. There is no fixed batch or track
exploration allocation. A failed, blocked or partial sync does not run the final reassessment. Requested crates combine an optional mood with exact DJ and set
genre filters and a partial event or tracklist-title match. Filters use stored tracklists and
work together; they do not fetch new sets. Requests exclude owned, reviewed and blocked tracks,
rank without exploration picks, and save at most 500 tracks (the queue size by default). An
intent needs a working judge; failed or empty requests save no crate. Successful answers are
cached even when a later step fails, so retrying does not repeat completed assessments.

Review history keeps every verdict change, including clears, and compares the last matching
review per track with its current verdict. Existing reviews become one historical event on
migration. The current verdict still controls learning and queue eligibility.

Set `api.base_url` to the address used by your devices so CLI and Hermes crate links point to
the right app. Links contain no token and open the saved crate directly, including on a new device. `GET /api/queue?limit=50&offset=0` pages the current ranking using cached assessments.
`GET /api/crates`, `GET /api/crates/{id}` and `GET /api/tracks/history` read saved data. Create requests through
`POST /api/runs` with kind `crates-create`; direct queue reads no longer accept an intent.

## Container

[compose.yaml](compose.yaml) runs the image as UID/GID 568 with `/config`, `/data`, read-only
music and rekordbox mounts, and the two secrets. Put `config.yaml` in `/config`.

## Collection outcomes and evaluation

Collection sync records first observed copies prospectively, separating baseline imports,
known later additions and uncertain dates. Collection additions never create reviews or
train weights. Removed copies leave their outcome history intact. Saved crates prove generation;
CLI/MCP receipts prove delivery only; foreground web rows at least half visible record separate,
idempotent display receipts. None proves listening or purchase causation.

`outcomes history --track-id ID --json` reads chronology across equivalent IDs, with crate/run
links and frozen review or exact-input assessment bases for successful finds. Later reviews,
identity conflicts and changed assessment inputs are shown alongside the original evidence.
HTTP `GET /api/outcomes/history` and MCP `outcomes_history` expose the same factual record.
`model eval --no-judge --json` adds logical-track review/unknown denominators and separate
stage, regular/requested and top/exploration cohorts. Ninety-day adoption rates need mature,
observed collection follow-up; absent reviews remain unknown. Existing AUC/learning stays
review-based. [Metric definitions and study limits](docs/outcomes.md) describe the contract.

## Choosing search targets

Automatic `tracklists fetch` and `sync` assess every eligible source-specific search target
through the configured judge, batching up to 50 independent score questions per request.
The shared raw evidence includes owner notes, collection plays/ratings/addition dates, explicit
reviews and collection listening activity. Fetched sets and predicted finds are excluded, including
selector associations in activity context. Explicit producer/DJ preference values
stay outside judge input. This evidence is sent to the configured judge only in explicit runs;
unchanged exact batch inputs reuse cached answers. Stable batches are formed from the full
potential person population before blocks/cooldowns, then only eligible people enter input.

Use **Search guidance** under Taste & settings, or
`settings set search_target_notes 'Percussion-led club sets; avoid pop crossover sets'`, to
describe what the searches should favour or avoid. This field affects search assessments only;
it does not alter track taste, reviews or ranking. Saving is free; the next permitted fetch/sync
uses the new guidance. Recording credits and version labels distinguish an original artist from
the remixer whose version you own. The rubric treats incidental credits as weak evidence and
requires repeated listening or explicit positive feedback for stronger scores.

A 0–4 collection-relationship rubric supplies the judged ordering, with the existing
DJ adjustment once (default less −0.5, more +0.5, favourite +1). Blocks, source cooldowns/backoff,
exploration and productive-search limits remain enforced by code. Disabled/unavailable judging
or any missing/invalid person answer uses the whole source's labelled deterministic fallback;
partial probabilities are never mixed with formula scores. Null refusals remain unknown in cache.

`tracklists fetch --dry-run`, API plan reads and People read current exact-input cache coverage
without judging, provider calls or cache writes. They may show fallback until the next permitted
explicit run fills current batches. Named `--artist` requests bypass model selection. Source
backoff skips fresh judging too. Runs retain selected people separately from actual search checks,
new logical tracklists/finds, top/exploration coverage and judge spend. Track ranking, explicit
review authority and repetition policy are unchanged. [Comparison and metric details](docs/search-selection.md).


## Full collection and activity taste (opt-in)

The new `taste_model` setting defaults to `legacy` during validation. The `activity` model
represents every eligible logical recording, with separate acquisition, listening and review
evidence and independent producer, remixer/editor and DJ/selector roles. Recent sessions and
addition cohorts carry more influence; calendar breaks do not decay your taste. Listening
history is read from a copy of rekordbox. XML and aggregate-only collections report reduced
history coverage.

New producer preferences apply to original productions; remixer preferences apply to credited
remixes/edits. Existing producer preferences retain their broad `all_credits` scope until you
explicitly change them. Reviews of tracks never create person blocks.

See [Evolving taste](docs/evolving-taste.md) for provisional settings, snapshot rules, copy
validation and rollback. Activity fit assessments share a compact columnar representation of the entire collection.
Each named question contains its own candidate evidence; up to 100 tracks (200 independent
questions) share one request. Exact answers remain reusable when batch membership changes.
The web queue is cache-only; explicit crate creation and scoring jobs fill missing answers.
HTTP connections are pooled for each operation. An explicit cache boundary marks the stable
taste context, but cache savings are reported only when the API confirms them.
The review-based quality harness reports insufficient evidence until enough up/down
reviews exist. The new rubric and its evidence threshold still require owner-review validation.
