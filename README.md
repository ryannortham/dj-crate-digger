# Crate Digger

Finds tracks that DJs play which are missing from your collection, then ranks them using weights
learned from your own reviews. It reads your collection (rekordbox),
fetches tracklists (DJ sets, charts and playlists) from sources such as 1001tracklists, and links queue tracks to track providers
(Tidal, optional Beatport previews and source-backed SoundCloud). Each is an integration:
`crate-digger integrations list` shows them with what each needs.

Song assessment uses collection and listening evidence with [immediate local feedback](docs/local-feedback.md).
Likes, dislikes, undo and independent Producer/Selector bar edits make no paid API calls.
Existing exact song assessments are reused. Song assessment with immediate local feedback is the only taste engine.

Docker installations can connect to [native collection hosts](docs/collection-hosts.md) through
Connections, including a rehearsed migration that preserves collection and history identity.

## Setup

```sh
make init                            # Python packages, test browsers and the web app (Node 24+)
cp config.example.yaml config.yaml   # edit paths; omit keys to use Mac defaults
# The judge's OpenAI Decisions backend (switches fit on): an OpenAI platform key, in a file
mkdir -p .local/secrets && pbpaste > .local/secrets/openai_api_key && chmod 600 .local/secrets/openai_api_key
```

First run, in order:

```sh
uv run crate-digger status            # creates the database and lists what is missing
uv run crate-digger sync              # collection, then headless tracklist imports
uv run crate-digger queue list        # or `serve` for the review page
```

1001tracklists uses headless Camoufox with a saved browser profile. Automatic verification
may take up to 20 seconds per challenge; a persistent challenge ends the search as blocked.
Headless runs never wait for input. The CLI's `--headed` option remains available for manual
verification when needed.
Then, every few days: `sync`, `queue list`, and `tracks review ID up|down|dismiss` (or the review
page). Recommendations require usable taste assessments. Missing or unanswered fit
assessments withhold that track; earlier valid fits stay usable with their original context and date. Existing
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
| `collection-hosts list` | Stored native host and collection instance status, without network calls |
| `collection-hosts migrate LOCAL CONNECTION COLLECTION [--apply]` | Rehearse, or back up and apply, a local-to-remote collection migration |
| `collection-hosts rollback INSTANCE` | Restore the previous local adapter and history namespace |
| `tracklists fetch [--source NAME] [--artist NAME]... [--dry-run] [--headed]` | Search people in each source's plan order, then read followed feeds; store new tracklists. `--dry-run` shows each plan and the feeds due |
| `tracklists add (--url URL \| --file PATH\|-) [--title TEXT]` | One tracklist from a link (read by the source whose URLs match) or a DJ set's `Artist - Title` lines |
| `tracklists list [--limit N]` | Stored tracklists with their kind, newest first |
| `feeds list [--source NAME] [--available]` | Feeds you follow, and with `--available` those the sources offer |
| `feeds follow\|unfollow SOURCE FEED` | Follow a chart or playlist so `tracklists fetch` reads it |
| `queue list [--limit N]` | Current relevance-and-freshness ranking; optional limit/offset only page it |
| `tracks show ID` | Every score contribution and the facts behind it |
| `tracks reviewed [--verdict up\|down\|dismiss] [--limit N] [--offset N]` | Current reviewed tracks, newest first |
| `people list [--role producer\|remixer\|dj] [--preference LEVEL] [--search TEXT] [--limit N] [--offset N]` | Artists ordered by evidence, with separate producer, remixer and DJ preferences |
| `people add NAME [--provider NAME --external-id ID] [--artwork-url URL]` | Save a visible artist profile without changing taste or starting a dig |
| `people search QUERY [--limit N] [--no-catalogue]` | Search stored people by selector trust, then connected catalogues, without changing the collection or taste |
| `people history [--source NAME] [--search TEXT] [--limit N] [--offset N]` | Latest completed digs, exact sets, historical recommendations and current review feedback |
| `people show ID --role producer\|remixer\|dj [--limit N] [--offset N]` | A person's collection, recent tracklists, reviewed tracks and current recommendations |
| `tracks review ID up\|down\|dismiss\|clear` | Record a verdict change and update local ranking without paid calls |
| `tracks history [--track-id ID] [--month YYYY-MM] [--verdict up\|down\|dismiss\|clear]` | Review changes with the current verdict alongside |
| `prefs list\|set\|remove` | Producer, remixer and DJ preferences |
| `settings list\|set` | Taste settings |
| `links match [--provider NAME] [--force]` | Link the queue; force rechecks successful links as well as misses |
| `artwork enrich --track-id ID [--track-id ID ...]` | Fill missing covers and portraits for selected tracks, respecting cooldowns |
| `artwork show --track-id ID [--track-id ID ...]` | Read stored links and images for selected tracks without network calls |
| `links backfill --provider NAME [--track-id ID] [--force]` | Refresh missing source media references for explicit IDs or the cached current queue |
| `integrations login NAME` | Device login for an integration that needs one, such as `tidal` |
| `outcomes history [--track-id ID]` | Factual discovery, collection, exposure, success and review chronology |
| `outcomes display PRESENTATION --track-id ID` | Idempotent receipt for an observed web display |
| `assessments show` | Read ready and withheld assessment counts without API calls |
| `assessments retry` | Retry missing assessments with frozen taste and cached valid answers; no fetching or retraining |
| `model train\|eval` | Retrain; evaluation gate (`eval --no-judge` for offline) |
| `integrations check KIND NAME [--json]` | Test real access using saved settings; records a run without syncing |
| `integrations list` | Every collection and judge backend: enabled, capabilities, setup hints |
| `integrations configure KIND NAME FIELD VALUE` | Save one connection field; use `list --json` for editable fields and `-` to read a secret from stdin |
| `runs list\|show\|cancel ID` | Recorded runs; cancellation is available for sign-ins |
| `serve` | Review page, HTTP API and MCP server |

Output: stdout carries the result, a readable summary by default or the full result with
`--json`; stderr carries timestamped progress lines. Exit codes: 0 done, 1 failed, 2 blocked (the
source served a challenge page) or a usage error. Commands never prompt, except
`--headed` waiting for you to solve a challenge.

Long tasks (`sync`, `collection sync`, `tracklists fetch`, `tracklists add`, `model train|eval`,
`links match`, `identity repair` and `integrations login`) are recorded as runs. One name covers
every layer: `tracklists fetch` is service method `tracklists_fetch`, run kind `tracklists-fetch`
and MCP tool `tracklists_fetch`.

## Recording identity and repair

A shared recording identity keeps equivalent tracks out of recommendations when you own or
have reviewed any variant. It tolerates reordered/redundant artist credits and extended labels,
while preserving different remixers, edits, VIPs, acappellas and instrumentals. Ambiguous artist
matches stay separate. Equivalent candidates appear once; sets and discovery yield count each
recording once. `tracks show` includes the matched owned ID and the original IDs.

Existing IDs, review history and provider links stay stored. Conflicting reviews
exclude the recording from recommendations and learning until you give a new verdict on any
of its IDs. That verdict applies across the equivalent recordings; clearing it makes the
recording eligible again. Conflicting provider links stay stored and are reported by repair.

Run `identity repair --dry-run --json` to inspect existing data without migrations, writes or
network calls. `identity repair` saves a sibling SQLite backup, then atomically corrects derived
keys, credits and unambiguous producer preferences. It refuses ambiguous preference moves or
conflicting raw observations. DJ preferences stay separate. Run the preview again to verify
there are no pending changes. Raw artist/title observations and source-page snapshots preserve
future inputs; names discarded by older imports cannot be reconstructed.

Settings → Artists corrects names in existing credits and future imports. Add `Truth x Lies`
under **Composite names** to keep its credits together; unrelated `Truth` and `Lies` artists
retain their tracks and preferences. **Name variants** lists each main name with its aliases
collapsed. Expand a name to view or add variants, or enter a **Main name** to start a group.
Use Enter or the + controls to add names; a new group saves when its first variant is added.
Lists sort alphabetically. X asks for confirmation before removing a composite name, a variant
or a whole group. Conflicting person
settings block the merge. Each save creates a recovery backup; undoing a merge requires restoring it.
Credits are rebuilt from raw names; combined settings and search history remain with the main artist.
Raw source names, reviews and frozen assessments remain stored, with no network requests.
The CLI equivalents are `names list`, `names set "Truth x Lies" [--dry-run]`,
`names set Hyperbeam --variant "OMNOM pres. HYPERBEAM" [--dry-run]` and
`names remove "Truth x Lies" [--dry-run]`; add `--variant "OMNOM pres. HYPERBEAM"`
when removing one alias from `Hyperbeam`. Each command supports `--json`.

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
and are reported as unavailable, with an explicit backfill next step, for providers without search fallback. Results list matched, missed, replaced, invalidated
and failed tracks. Other lookups continue after an individual failure, and a partial run is marked
failed with its results retained.

SoundCloud is optional: set `providers.soundcloud.enabled: true`. It first resolves media references
provided by 1001tracklists, checking deletion flags, SoundCloud's oEmbed response and the recording
version. When references are absent, fail or have no matching version, it searches public uploads
using at most two queries with ten results each. Public search uses SoundCloud's unofficial web
interface; changes or rate limits can temporarily prevent matching. Every discovery, search and
reference request consumes the provider's lookup budget. Upload names are extracted with OpenAI
Responses Structured Outputs (`providers.soundcloud.parsing.model`, default `gpt-6-luna`), using
the shared `CRATE_DIGGER_OPENAI_API_KEY` / `openai_api_key` secret. Each uncached parse request, including its one permitted malformed-output retry, also
consumes that budget. This is metadata extraction, separate from taste assessment: the parser sees
only public upload metadata, never the target track, collection or reviews. Artist candidates come
from the title, publisher, uploader and profile links; the shared matcher checks the extracted
song and version. Named remix/edit credits may differ in kind when the creator agrees; different
numbered parts cannot fuzzy-match. Long mixes are excluded. Matches retain
their original upload title and provenance. It never renders returned iframe HTML or infers collection ownership.
[SoundCloud's oEmbed contract](https://developers.soundcloud.com/docs/oembed) describes the
metadata check. External links and public searches need no SoundCloud credentials. Run
`links match --provider soundcloud --force` to refresh older recommendations within the configured
queue scope; profile reads remain cache-only.

For an explicit selection, repeat `links match --provider soundcloud --track-id ID` (up to 200 IDs).
Add `--missing-only --force` to recheck earlier misses while preserving existing matches, including
equivalent recordings. Explicit IDs replace queue/history selection; normal request budgets apply.

Successful parses are saved under `providers.soundcloud.parsing.cache_dir` (Mac default
`.local/soundcloud-parses`; use `/data/soundcloud-parses` on the NAS's persistent writable mount).
The cache includes exact metadata, model, prompt and schema identity, so metadata or parser changes
trigger a new parse. Parse failures remain lookup errors and preserve saved listening links.
Ordinary reads, artwork refreshes and playback never call the parser. Existing successful links
remain usable without an OpenAI request; a source match or public search needs parsing on a cache miss.

SoundCloud links also retain verified track covers from the oEmbed response. Older saved links
can fill missing covers through the existing bounded artwork job using their saved SoundCloud IDs,
without reloading source tracklists, searching by title, changing matches or judging. Unavailable
images keep the listening link; artwork failures preserve existing data and respect retry cooldowns.

For in-app SoundCloud playback, enable the connection in **Settings → Connections → SoundCloud**,
then choose **Sign in to SoundCloud**. Open the displayed SoundCloud link on your phone or
computer, sign in there and approve Crate Digger. The backend receives and verifies the account
session using SoundCloud's browser device-pairing flow and yt-dlp's web integration; no cookies
or passwords need copying. No Artist Pro or registered app is needed. CLI/container users can
run `crate-digger integrations login soundcloud` and open its link on another device.
The connection test validates the saved account session with SoundCloud; rejected sessions fail
rather than silently playing as a guest. This unofficial web interface can change upstream.
Existing saved SoundCloud matches become playable without another link lookup.

SoundCloud uses the same native player, transport controls and authenticated relay as Tidal and
Beatport. On compatible browsers the player appends Tidal AAC, Beatport MP3 previews and
supported SoundCloud AAC playlists to one media timeline. The queue fetches additional pages
without scrolling. A format or browser that cannot continue on the timeline uses standalone
playback, including native HLS or hls.js. A source switch can interrupt background listening.
See [playback sessions](docs/playback.md) for provider capabilities and testing.

Credentials and signed media URLs stay on the server. Relayed playlists contain opaque resource
references. Press Play to reconnect if they expire after two hours or a server restart.
While listening, the player preloads the next two playable tracks so you can skip quickly.
For files, it buffers up to 32 MiB per track. For HLS, it buffers initialisation data and the
first three audio segments, up to 4 MiB per track. The player also keeps buffered audio
for the current and previous tracks in memory so Previous and Next can reuse it.
Refreshing the page clears this memory buffer.

On mobile over HTTPS, the player also keeps recent audio in memory for repeated skips
in either direction. Up to 256 MiB of encrypted audio stays on this device across restarts.
After a restart or when a source needs rechecking, playback needs a connection.
The player removes older tracks as the cache fills. Signing out clears the cache, and the
browser can reclaim space when the device is low on storage.

The authenticated relay keeps complete HLS manifests and audio segments in memory for five
minutes, limited to three recordings and 32 MiB in total. Manifests stay available while recent
audio remains buffered, up to one hour. This cache helps restore the current track and position
after a refresh. The relay keeps its buffer in memory. Refreshing still interrupts audio briefly, and
browser autoplay rules may require pressing Play to resume.
Live playlists, incomplete responses and oversized resources are not cached. Session tokens are privately stored at
`providers.soundcloud.session_path`. The account connection keeps
the complete device session across backend restarts, including renewal material when supplied.
It renews before a known expiry or once after a rejected token, using SoundCloud's web refresh
endpoint. Rotations are serialised and saved atomically; tokens are verified before reuse.
If SoundCloud supplies no renewal material, the session is reused until SoundCloud requires a new
sign-in. Settings reports renewal availability honestly and marks renewal verified only after it
succeeds. A revoked account session or failed renewal requires browser approval again.
Legacy `account_token` config/environment/file overrides remain readable, but normal setup uses
browser pairing. Only full supported
streams available to the selected connection are played; preview-only, restricted and encrypted
streams remain external links. Playback errors try other saved sources. The player uses the same
compact provider icon and artist/title layout for SoundCloud, Tidal and Beatport, with a link back
to the provider. No SoundCloud iframe is loaded.

`fallback_only` is retained as a playback preference (true by default for SoundCloud and Beatport):
automatic playback tries other saved sources first. Every enabled provider looks up tracks independently,
even when another provider already has a match. Disabled providers' links are retained. Future source loads save media references automatically. For older data, use
`links backfill --provider soundcloud --track-id ID` (repeat `--track-id` as needed), or omit IDs
for the cached current queue. This explicit operation loads only relevant stored source pages,
stops the current attempt on a source challenge, and updates references without replacing tracklists
or importing the rest of a fetched page. `--force` bypasses reference retry cooldowns.
Then run `links match --provider soundcloud` to resolve the references.

Beatport is optional and disabled by default. In **Settings →
Connections → Beatport**, save your username and password, enable the connection
and choose **Connect Beatport previews**, then **Test connection**. Beatport uses your
existing Beatport username and password through the public developer-portal OAuth flow,
as used by beets-beatport4. This unofficial flow may change upstream. The username is visible;
the password is write-only.

CLI users set `providers.beatport.username` in configuration or use
`integrations configure provider beatport username YOUR_USERNAME`. Supply
`CRATE_DIGGER_BEATPORT_PASSWORD` or a private password file. Then run
`crate-digger integrations login beatport`.
See [Beatport setup and capability checks](docs/beatport.md) for details.

Sign-ins and connection tests run independently for each integration. Waiting for
one account's approval leaves other connections and library actions available.
The same integration's sign-in, test and settings changes remain serialised.
The sign-in toast's **Cancel** action stops waiting for approval and keeps the
previous session. You can also use `runs cancel ID`; cancellation is complete when
`runs show ID` reports `result.cancelled`. A session already saved completes normally.

Beatport checks listening matches independently of Tidal and saves available release covers with
its matches. Existing supplementary covers remain available.
Artist search and photo enrichment preserve verified identities even when a photo is unavailable.
Beatport supplies fallback biographies when Tidal has none. Full Beatport streaming remains
unimplemented.

HTTP uses `links-backfill` through `/api/runs`; MCP uses `links_backfill`. Both return a run to
poll. Backfill uses cached judgements only. Ordinary link matching retains normal queue ranking,
which may assess uncached candidates.

## Scoring

A track's score is the sum of contributions:

- **baseline** plus learned weights × features: non-popularity source signals as log(1 + value),
  DJ line-ups (a multi-DJ set
  counts once), co-occurrence with owned tracks in the same sets, collection artist overlap,
  charts and playlists listing the track (`charts`), and the judge's
  **fit**
- **popularity preference**: favour or penalise widely played tracks directly, using published
  global play counts rather than our fetched-set count. Zero ignores popularity. Missing counts
  make no adjustment. This applies immediately using existing assessments, without training.
- **producer preferences**: `block` excludes; `less`, `more` and `favourite` adjust
- **DJ preferences**: `less`, `more` and `favourite` adjust when that DJ played the track; a
  blocked DJ's sets are ignored as evidence
- **freshness**: a boost that halves every `freshness_half_life_days` since the latest set that
  played the track

Only assessed tracks with a positive recommendation score enter the queue. This score combines
taste fit, review-learned weights and explicit preferences; neutral and negative results
stay out. Before enough reviews support learned weights, fit and your explicit taste settings
provide the decision. Zero is the model's positive/negative decision boundary, not a calibrated
probability of liking a track. Freshness and a temporary listening request affect ordering only:
they cannot turn an otherwise rejected track into a recommendation. Missing assessments remain
separate from assessed tracks that are not recommended. Queue counts and track details report
this distinction. Search receipts save only the qualifying tracks at the time of the search;
older receipts retain their historical results.

In song mode, reviews update bounded producer/selector deltas immediately while preserving paid
assessments and fitted weights. Other modes retrain weights from cached answers. Track details,
review writes and undo never call the judge. A missing assessment stays unknown.

Review examples stay stable during listening. Each successful dig updates the shared context,
assesses all newly discovered eligible recordings and refreshes the previous top 500 still-eligible
recordings. An empty installation assesses every discovery. Ordinary digs reuse fitted weights;
`model train` explicitly evaluates new weights. Blocked, failed and partial fetches do not apply
new review examples. Owned, reviewed and blocked recordings remain ineligible, including equivalents.

Shared evidence uses up to 500 collection examples, 200 balanced like/dislike examples and 100
recent listening sessions, within a 128,000-byte UTF-8 ceiling. Collection selection mixes plays,
recent additions, ratings and artist diversity. Counts may shrink further to meet the byte limit.
Full ownership, reviews and listening history stay in the database for eligibility and local learning.
See [assessment policy](docs/local-feedback.md#incremental-refresh-and-evidence-budgets) for details.

Assessments persist by exact input. Earlier valid fits from the same model and taste mode remain
usable with their original date and context; unchanged exact inputs reuse their answers. Failed
refreshes preserve those fits, and successful batches checkpoint immediately. `assessments retry`
retries the last refresh's failed targets without refetching sets or refreshing the whole library.
Run results report current/retained/withheld counts, refresh coverage, token usage and estimated cost.

Settings to know:

| Setting | Default | Meaning |
|---|---|---|
| `judge_enabled` | on when the judge is ready | Ask the judge for fit and intent; `false` turns it off |
| `assessment_refresh_limit` | 500 | Previously ranked eligible recordings to revisit per dig, in addition to every new recording |
| `context_collection_examples` / `context_review_examples` | 500 / 200 | Maximum owned and balanced reviewed recording examples in shared assessment context |
| `context_history_sessions` / `context_max_bytes` | 100 / 128000 | Maximum recent listening sessions and shared-context UTF-8 bytes; examples shrink further if necessary |
| `dismissed_weight` | 0.3 | Sample weight of a dismissal |
| `popularity_preference` | 0 | −1 strongly prefers less-played tracks; +1 strongly prefers widely played tracks. Zero ignores popularity. Applies once as a visible score adjustment, without new assessments or training. |
| `producer_adjustments` | less −1, more 0.5, favourite 1 | Score change per producer preference |
| `dj_adjustments` | less −0.5, more 0.15, favourite 0.25 | Score change when a DJ with that preference played the track |
| `freshness_weight` / `freshness_half_life_days` | 1.0 / 180 | Independent boost strength and decay period since the latest set, chart or playlist appearance; a zero period turns it off |
| `search_target_good_fit` | 0.75 | Minimum assessed fit recorded as a successful find; does not affect artist selection |
| `search_target_exploration_share` | 0.2 | Share of search slots reserved for little-known artists and DJs |
| `search_target_dj_adjustments` | less −0.5, more 0.5, favourite 1 | Added once to the search score by DJ preference |

Track age is an internal setting, with no controls in the web UI. The freshness boost halves
over `freshness_half_life_days`; a new dated appearance refreshes it. A zero period disables
the boost. Schema 22 converted the previous UI presets to their decay periods and a common
strength of 1. Existing custom strengths and decay periods are preserved. Cached track
assessments remain valid; no judging or training is needed.

Song assessment uses one fixed internal discovery policy:

> Find music new to me using my collection and listening history as the main evidence of fit.
> Familiar artists alone are weak support. Disfavour mainstream crossover hits and familiar-hit
> reworks without broadly penalising artists I collect. Prefer relevant discoveries over redundant
> versions; novelty alone is insufficient.

The former `notes`, `more_of` and `less_of` settings are retired across the web app, CLI,
API and MCP. Stored values remain untouched but are omitted from settings and assessments.
Existing valid assessments remain available until the normal bounded refresh.

### Removing track traits

Schema 21 removes traits, their setting and cached answers. Fit and intent answers, saved notes,
reviews and history are preserved. Models trained with configured traits return to neutral weights
until explicit training; installations without traits retain their learned model. Restart the
API/MCP server when upgrading so it uses the new schema and interfaces.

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
opens the same history. Dig traces show collection ownership, sets searched and tracks imported,
recommendations updated, and one track-links-and-artwork row per provider. Provider rows count
successful track links, track images and artist images found during that run; cached items are
not counted again. Earlier runs show only the counts they recorded. Stage summaries survive
pruning and reloads, and detailed activity can be expanded. Nonzero lookup failures remain visible;
retained assessments, deferred lookups and zero-failure notices stay out of the live trace.
In Settings → Logs, expanded stages include assessment refresh/reuse counts, provider request
budgets and recorded lookup outcomes. Each run exposes its ID, exact times, parameters, saved
result and error alongside the original redacted event text. Operation, status and exact integration
name filters search stored history before pagination; **With issues** includes completed runs with
enrichment failures. **Retry latest assessments** uses the latest refresh's retry list.
Successful digs stay on On Deck with collapsed progress and a collapsible list of the top ten
recommendations from their imported sets. The next batch’s sets start caching in the background as soon as the current sets are imported,
while assessment and enrichment continue. Slow or blocked searches do not delay completion of
the current dig. Artist images are prepared after success, using normal lookup budgets. This preparation
never imports tracks or calls the judge. **Next Dig** clears the completed deck and reveals the
next batch (or its preparation progress). Leaving and returning to On Deck also prepares the next dig automatically. The Logs section
keeps saved progress without a duplicate completion banner or toast. Failed runs retain their cause; runs interrupted by process shutdown
are marked failed on the next runner start and keep their last useful progress.

Each run retains its last 200 events, including lifecycle notices. Event tails are kept for the
newest 100 runs; summaries/results remain. `event_history` distinguishes `complete`, `partial`,
`expired` and `unavailable` event history; `events_truncated` is true for partial or expired history.
For older records without sequence metadata, missing events have an unknown cause.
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

- **Artists.** A search target is a person searched on a source (1001tracklists finds their DJ sets;
  a source such as Beatport could find their charts).
- **Feeds.** A chart or playlist a source publishes again and again, such as a genre's top 100.
  You choose them: `feeds list --available`, then `feeds follow SOURCE FEED`. Each fetch reads
  the current edition of every followed feed not read for `fetch.feed_cooldown_hours`; a failed
  read is retried next time.

DJ facts (DJs, events, line-ups, co-occurrence, DJ preferences) come from DJ sets only; charts and
playlists add the `charts` feature and a line on the evidence card, and every kind counts towards
freshness. `tracklists fetch --dry-run` shows each source's plan in order and its followed feeds.

Search candidates come from collection credits and explicit positive DJ preferences. Local
collection support plus one DJ adjustment orders them without model calls. Fetched sets,
source-only selectors and past predicted finds do not affect eligibility or ordering.
Exploration favours less familiar collection credits outside the ordinary top picks, including
indirect credits on owned versions. DJ preferences also guide exploration.
Blocked DJs and recently searched people are skipped. A challenge ends only that source's current
attempt; other sources still run. Another attempt can start immediately, without a pause timer.

An owned remix/edit supports its credited version maker rather than automatically supporting
the original artist. Unknown remix credits stay unknown. DJ adjustments also guide exploration;
a `less` preference remains soft.

## Configuration

`config.yaml` holds infrastructure only; see [config.example.yaml](config.example.yaml) for every
section. Defaults live in `crate_digger/app/config.py` and, for each integration, in its
`crate_digger/integrations/<name>/plugin.py`. A key from an older layout fails with a message
naming where it moved.

- `library` holds what every collection shares: `ignored_artists` and `ignored_genres`.
  Composite names and name variants live in the database. Normal startup imports the old
  `library.preserved_duos` entries once and removes the key, keeping a config backup in the
  database directory's `backups/` folder. Read-only commands leave both files untouched.
- `collections.rekordbox` configures the rekordbox database connection: `enabled`, `db_dir`,
  `copy_dir` (the newest healthy `master.db` or `master.backup*.db` is copied there before
  opening, along with `masterPlaylists6.xml`). Bundled Loopmasters samples are always
  excluded. Run `collection sync` to refresh ownership; a full `sync` also does this.
  Ownership comes from the database regardless of audio file location. The app does not scan
  audio folders or import XML exports.
- A collection that cannot be read keeps the tracks it last reported while the others save, and
  `collection sync` fails naming it. Tracks owned before collections were tracked separately
  count until every enabled collection has synced once.
- `fetch` holds limits every source shares: `max_search_targets` (each source stops once this
  many people yield tracklists), the search target cooldowns per outcome and `feed_cooldown_hours`.
- `sources.<name>` configures each tracklist source, with `enabled`; `tracklists fetch` runs the enabled ones
  in config order. `1001tracklists` takes the extractor's settings (`max_tracklists_per_search`,
  `max_tracklist_age_days`, delays, `user_data_dir` for the browser profile, `debug_dir`) and
  `browser` (`browser`, `headless`, `slow_mo_ms`).
  Imports use Camoufox with native browser caching. Its profile lives in a `camoufox/`
  subfolder of `user_data_dir`, preserving any older Chromium profile. A built-in device
  preset is saved with the profile and reused across launches. The former `user_agent`
  override and legacy browser/stealth paths have been removed.
  One browser is shared by a preparation pass, using the current page's search box for
  subsequent artists. Names are filled once without simulated keystrokes. The default
  artist gap is three seconds, with three seconds between uncached set pages; cached
  content and the end of a batch add no trailing waits. Custom delays remain configurable.
  `challenge_wait_timeout_seconds`
  defaults to 20 (0 disables the wait; maximum 60). It allows automatic verification only,
  without clicking challenge controls. `make init` downloads the browser locally; the
  container image includes it for headless use by the deployment's non-root user.
  An explicit IP/account overuse restriction stops immediately and provides a Restore
  access link on deck; retrying individual artists cannot clear that restriction.
  Camoufox currently requires Python Playwright below 1.63. `make test` and
  `make test-browser` retain Playwright 1.63 in an isolated test overlay so the web
  tests keep their existing Chromium version; `make init` installs the runtime and test browsers.
- `providers.<name>` configures each track provider, with `enabled`, `match_threshold` (0–100),
  `search_cooldown_days` (before searching a miss again) and `queue_tracks` (how many top queue
  tracks `links match` covers). `tidal` adds `session_path`. Shared `error_cooldown_hours`
  defaults to 1; `fallback_only` defaults to false and controls automatic playback preference only.
  `lookup_budget` optionally overrides the per-provider request limit from `enrichment.lookup_budget`.
  `soundcloud` defaults to disabled with a 20-second request timeout. Disabling a provider hides its stored links until it is enabled again.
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

- `/` – Library web app. Open the address printed by `serve` to start in **Listen** on desktop or phone.
  Select the Crate Digger logo in the desktop sidebar to return to **Listen**.
  Review the current queue or revisit reviewed tracks, inspect where tracks were
  played, and use Like, Skip, Dislike and Undo. **New Dig** prepares sets and starts a dig run and shows its progress and result. The theme is remembered per device.
  On Deck shows the next automatic batch and manually added selectors immediately, then updates
  their cards as background searches finish. Reserve candidates stay hidden until a search finds
  no new sets and a batch slot becomes available. Opening or refreshing On Deck tops up vacant
  automatic slots from the next eligible artists, preserving existing cards and removed artists.
  A full batch starts no additional searches. Starting a dig imports only the visible ready sets.
- `/health` – unauthenticated health check
- `/api/...` – `status`, `integrations`, `queue`, `tracks/{id}` (and `/review`), `tracklists`,
  `feeds`, `prefs`, `settings`, and `runs`: `POST /api/runs {"kind":
  "tracklists-fetch", "params": {...}}` starts a run,
  `GET /api/runs` accepts `before`, `limit`, `kind`, `status` and `integration` filters.
  Use `status=issues` for failures, blocked runs and enrichment warnings, or
  `status=incomplete` for failed runs with partial results and failed assessment retries,
  excluding cancellations. Integration matching uses recorded parameters and result scope;
  historical runs without that scope remain available without the integration filter.
  `GET /api/runs/{id}` reports its durable `progress` stage snapshot and recent events.
  `GET /api/runs/{id}/events?after=SEQUENCE` streams authenticated SSE: `snapshot`, `progress`
  and `complete` frames contain `{run, reset}`. Event IDs are run-local sequences; clients may
  reconnect with `after` or `Last-Event-ID`. When `reset` is true, replace the local event tail;
  otherwise merge by sequence. Stage snapshots are always authoritative. Heartbeats are transient.
  The web app reconnects automatically and falls back to polling if streaming is unavailable.
- `/mcp` – MCP over streamable HTTP for Hermes; see [skills/crate-digger/SKILL.md](skills/crate-digger/SKILL.md)

For a native installation that survives moving the checkout, keep configuration and persistent
state outside the repository. Set `CRATE_DIGGER_CONFIG` to that configuration file (or link the
checkout's ignored `config.yaml` to it), and configure absolute paths for the database, provider
sessions, browser profiles, caches, secret files and download destination. Explicit relative paths
resolve from the configuration file's directory. Default state paths use `CRATE_DIGGER_DATA_DIR`,
or `.local/` beside the configuration when it is unset. Recreate Python environments after relocating them;
browser profiles require a fresh profile when moving between macOS and Linux.


The web app requires one-owner setup and login. Issue a single-use 15-minute code with
`crate-digger owner setup-code`, then choose the owner credentials in the browser. Use
**Settings → Account** to change your username or password and manage browser sessions.
In **Settings → Connections → MCP**, confirm your password to reveal or regenerate the
instance API key. API and MCP clients send `Authorization: Bearer <key>`. Browser cookies
never authorise MCP. The first upgrade imports the existing integration key once, then a
private app-managed file becomes authoritative. See
[owner login and security](docs/owner-login.md) for recovery, proxy configuration and acceptance.
Runs go one at a time,
with statuses `running`, `done`, `blocked` and `failed`; `--headed` is CLI-only.

**Settings → Connections** configures the rekordbox database folder, enabled integrations, assessment credentials
and provider options. Changes save automatically, one field at a time. Use **Test connection** to check real access;
the result describes what was verified. The assessment test sends one small, billable request. Changes apply
to subsequent tasks and persist in the loaded config file; they do not start a sync. Paths are
on the server. The folder icon beside **Database folder** opens a read-only folder browser;
**Select folder** saves the location and **Cancel** leaves it unchanged. In Docker, browse using
container paths to mounted folders. Provider API keys are write-only and saved with private file
permissions. Environment variables and mounted secrets remain managed on the server.
`PATCH /api/integrations/{kind}/{name}`
accepts `{"field": "enabled", "value": true}`; `GET /api/integrations` lists editable fields.

Read endpoints also include `/api/tracks/reviewed` (`verdict`, `limit`, `offset`), `/api/people`
(`role`, `preference`, `search`, `limit`, `offset`) and `/api/people/{id}` (`role`, `limit`,
`offset`). Track detail includes each stored appearance and whether it counted towards ranking;
queue facts include the last-seen date. `GET /api/tracklists/fetch?dry_run=true` reads the search
plan without starting a run or opening a browser. These new reads do not request judgements.

The web source is in `ui/`, using React, strict TypeScript and shadcn/ui components.
Vite builds the app; Tailwind CSS and shared theme tokens provide light and dark themes.
Run `npm --prefix ui ci` to install dependencies from the lockfile. Node 24 or later builds the app
with `make web`; `make serve` rebuilds before
starting the server. Generated assets are included in the Python package, so `crate-digger serve`
also works without Node. For an ordinary change, run
`make check-change FILES="ui/src/features/genres.tsx" CHECK_ARGS="--format"`.
This checks selected files, runs related tests and builds the web assets once.
Preview with `CHECK_ARGS="--plan"`; see [focused verification](docs/verification.md)
for test selection, additional coverage and full-check triggers.
The container builds the frontend in a separate Node stage.

For the component gallery, run `npm --prefix ui run dev` and open `/gallery.html` at the
address Vite prints. Switch viewport width, theme and accent to check the shared track rows,
player controls, review actions and queue. The gallery uses sample tracks and keeps interactions
in memory. It runs without the API and is excluded from the production build.
See [Shared mobile screens](ui/src/components/screen.md) for a tab example, reusable
controls and checks for consistent spacing and touch targets.

Run `make check` for non-mutating verification: lockfile validation, Ruff lint/security rules
and formatting, Python type checking with ty, strict TypeScript and type-aware ESLint,
DOM injection rules, JSX accessibility checks with Oxlint, Vulture/Knip dead-code checks, complexity and nesting limits, duplication detection,
Python/npm vulnerability audits, backend-focused tests and frontend unit tests.
The audits require network access. `make test` adds the full browser suite and rebuilds
the tracked web assets; `make format` applies formatting without rebuilding.
`make verify` runs `make check` and the full browser suite, building assets once.
On Linux, install `ffmpeg` alongside the Playwright system dependencies. `make browser-audio` prepares the private test audio runtime and runs automatically during `make init` and Make-driven audio tests. See [verification setup](docs/verification.md#linux-browser-audio-and-restricted-workspaces).
Run `make init` first to install dependencies and test browsers. Make-driven tests fail
when Chromium is unavailable rather than silently skipping browser-dependent coverage.

Individual checks are available as `make lint`, `make typecheck`, `make deadcode`,
`make duplicates`, `make security` and `make test-unit`. Python type checking covers production code in
`crate_digger/`; frontend typed linting also covers tests. Intentional exceptions are
documented locally. Knip retains the reusable shadcn component exports under
`ui/src/components/ui/`, while still checking those files for dependencies and reachability.
Production Python functions have a McCabe complexity limit of 15 and a nesting limit of 5
(Ruff C901 and PLR1702). Frontend source has ESLint complexity 20 and max-depth 4.
Python tests are outside these maintainability limits; frontend tests retain them. Vulture scans production references
and reports unused symbols at 60% confidence; framework registrations
and reviewed dynamic serialisation/protocol contracts are accounted for explicitly in
`scripts/check_deadcode.py` and `quality/vulture_allowlist.py`. Test-only references do not hide
unused Python helpers. Neither dead-code tool proves that a path is used at runtime.

jscpd rejects any matching production block of at least 100 tokens and 10 lines in Python,
TypeScript or TSX, ignoring comments and whitespace. Its scope excludes tests, generated
assets, reusable shadcn controls and immutable migration history. There is no existing-code
baseline or tolerated duplication percentage. These checks catch structural warning signs;
behavioural tests and code review remain necessary for design problems and semantic duplication.

Accessibility checks allow valid explicit ARIA roles without requiring native tag replacements;
focusable tooltip triggers and provider music without caption tracks have local exceptions.

Linked tracks show large release covers and a scrolling appearance history beside the
track list. A persistent bottom player provides previous/next, play/pause and seeking
using the existing Tidal device login; its controls move into the track sheet on phones.
Audio continues when the phone sheet closes, the layout changes or you inspect another track.
On desktop and tablet, select a title in Listen or the download queue to inspect it.
On artist profiles, use the track’s information button, including for tracks without audio.
Play from the row or the bottom player to resume without changing your queue order.
Touchscreens show play controls directly. With a mouse, hover over a row to reveal Play.
The desktop queue uses compact rows with DJ portraits, the latest set and review controls.
At narrow tablet widths the genre and date sit below the title and DJ portraits.
Review buttons and the current verdict also appear in the bottom player.
Drag the desktop panel edges to resize them. Each panel has a collapse icon in its header;
the library collapses to an icon rail and the player keeps an edge control to reopen it.
Panel widths and collapsed states are saved in this browser.

Run `crate-digger integrations login tidal` if the Tidal session needs reconnecting. Pressing Play
requests a full stream through that saved session and relays its audio through the authenticated
Crate Digger server. Account tokens and signed provider URLs stay on the server; audio is not saved.
The current relay supports unencrypted AAC (HIGH), not lossless or DRM streams, and reports an
error when the requested Tidal format is unavailable. This uses the unofficial `tidalapi` integration and
depends on Tidal continuing to provide that stream format for the account. “Open in Tidal” remains
available as a fallback. See the [playback verification notes](docs/tidal-playback.md).

When a stored Beatport match is available, the player can relay its MP3 preview. The player
shows the provider icon. Screen readers identify previews in the player, Track details and track lists.
Automatic selection tries primary providers first, then saved fallback matches; an audio failure
can try each remaining saved source once. Playback never
starts a catalogue search or creates a missing match. Range requests stay pinned to the prepared
source, and switching source or track cancels the previous player request.

Listen loads missing covers and portraits in the background on first load
and as more tracks are loaded. Refreshing Listen waits at least an hour before repeating
the same song lookup on the same provider. Each provider and each portrait has its own
clock. New songs and lookups deferred by the request budget remain eligible immediately.
If a search finds no listening link, the song keeps its place and placeholder cover for
the rest of the visit. On the next load, Listen hides it until a provider can try again.
Songs with a listening link stay visible even when their cover is missing.
Images appear as each lookup completes, preserving list order,
scroll position and reviews. Requests wait for any active run and use independent provider enrichment
budgets. Repeated pages reuse stored results: genuine misses retry after the provider's
`artwork_cooldown_hours` (default 12 hours), errors after `error_cooldown_hours` (default one hour).
Each image placeholder shows a subtle spinner while its artwork is queued or loading. It stops
independently when the image downloads, the lookup finds no match, or the request fails.
Existing images are kept. The browser starts `artwork-enrich` through `/api/runs` for the loaded
track IDs and polls the cache-only `/api/artwork?track_ids=ID` response for arrivals.
Next on deck uses the same flow with `person_ids` to save missing portraits and Tidal profile
links for selected people. Cards update as results arrive without changing your selection.
Artists profiles also cache biographies from supported providers for verified artist identities.
Opening a profile uses the same bounded enrichment runner; the profile API itself remains cache-only.
Bios retain their supplied source credit, refresh after 30 days and preserve saved text on errors.
Tidal biographies take precedence; Beatport fills missing biographies using verified artist IDs.
Each provider refreshes biographies independently; saved primary biographies take display precedence.
Neither integration supplies artist genre tags.
During a dig, each provider has one progress row for track links and artwork, with separate
counts for links, track images and artist images found.
Providers run concurrently without waiting for another provider's matches, artwork or biographies.
Providers without artwork support show only a listening row. Within each provider, listening matches
run first; remaining requests refresh missing covers, portraits and biographies. Catalogue matches
may already include a cover, at no extra request cost.

Tidal catalogue lookups run up to four at a time, with separate HTTP sessions sharing that provider's
request budget. Each search query consumes one request, and a complete exact artist/title/version
match stops further query variants. Catalogue metadata normalises trailing VIP labels and avoids
repeating subtitles as versions, while preserving genuine mix labels and raw catalogue metadata.
Results are saved as they arrive; image downloads also run concurrently in the browser.

Digs and sync prioritise recommendations from tracklists imported in that run, then recheck
missing listening links in the current ranked top 1,000 for every enabled provider, including
Tidal, SoundCloud and Beatport. Known links on equivalent recordings are preserved. Misses and
errors respect each provider's cooldowns; this happens after a dig, not on a timer or page read.
Consecutive track/provider errors wait at least 1 hour, 1 day, 7 days, then 30 days between
automatic attempts (or longer when `error_cooldown_hours` is higher). The failure count persists
across restarts and is shared by equivalent recordings. A completed lookup, including a confirmed
miss, resets it; confirmed misses then use the normal search cooldown. Explicit `--force` bypasses
the wait but still records the outcome. Existing failed attempts start with a count of one on upgrade.
Fresh finds and ranked rechecks share the same request budget for each provider. Deferred work
remains eligible for a later dig. No new finds can still trigger ranked missing-link rechecks.
Supplementary covers, portraits and biographies remain scoped to the dig's finds and associated
people. The sidebar shows ten, but enrichment covers all recommended finds. Wider historical or
reviewed-track backfill is manual: `links match` covers the queue and already-linked reviewed tracks.
Next-batch artist portraits are warmed separately during background set preparation.
`enrichment.lookup_budget` defaults to 200 requests **per provider per run**, with an optional
`providers.<name>.lookup_budget` override (0–500). A provider cannot consume another provider's
allowance. Listening checks can use the whole allowance; no requests are reserved for photos.
SoundCloud counts public search, media-reference/oEmbed and uncached parsing requests. Deferred items continue on
subsequent runs. No limit applies to
judging or track storage. Photos require a whole-name match, including duos. When a name is ambiguous, matched
track credits can establish the provider artist ID; an ambiguous name-only result is never used.
Missing covers retry after the provider cooldown, and saved portraits refresh after 30 days.
Image load failures try a smaller rendition of the same verified image once; unavailable artwork
uses stable coloured initials. Images load directly from `resources.tidal.com`,
`geo-media.beatport.com`, `i1.sndcdn.com` or `i2.sndcdn.com`; playback uses
the same-origin `/api/tracks/{id}/playback` relay. API/MCP reads use stored artwork only. Optional enrichment errors report their
login or failure hints without failing a sync; explicit `links match` reports failures.

In **Artists**, use **Producer** to favour tracks someone makes or remixes and
**Selector** to favour tracks they play in their sets. On phones, open the artist’s
profile to find the dials. Drag right to raise trust or left to lower it.
To adjust vertically on a touchscreen, hold until the number changes colour,
then drag up or down. A quick vertical swipe scrolls the page. With a mouse
you can drag in either direction straight away.

Release to save. Double-tap or double-click a dial to set trust to zero at
12 o’clock. Use the arrow keys for small changes or Page Up and Page Down
for larger ones.

Reviews keep moving trust after you adjust it. At maximum trust, extra likes
cannot build up beyond the limit. The next dislike for that role lowers trust
immediately. The reverse applies at minimum trust. These dials affect track
recommendations. Use the pickaxe to change who is in your next dig.

**Settings** groups Account, Appearance, Connections, Discovery, Grouping and Logs.
On phones, tap the Crate Digger logo at the top right to open Settings, then choose a
section. Tap the logo again from a section to return to the list. On desktop, select
Settings in the sidebar to open the Account tab.
In **Appearance**, choose an accent colour and a Dark, Light or System theme.
The **Dynamic** accent follows the playing track’s artwork and falls back to violet
when the artwork is unavailable or its accent is too close to grey.
System follows the device appearance. On supported touchscreen devices, **Keep screen awake during
playback** is on by default. This browser remembers your choice. Pausing or leaving
the app restores the normal screen timeout. You can still lock the phone manually,
and battery saver may allow the screen to sleep.

In **Discovery**, choose how many sets to
search per artist, how often to explore less familiar artists and how to rank
popular tracks. Popularity can favour less or more
widely played tracks, with a neutral middle choice. Track age remains an internal setting. Existing custom values remain intact until a choice is selected, with the nearest option highlighted; changing one field leaves every other setting intact. Explicit person preferences still use
the existing role-scoped adjustments; experimental model-led weighting is not enabled.
**New Dig** opens on the **On Deck** tab. It prepares sets in the background
from the collection-backed selector plan, without importing tracks or calling the judge.
On phones, each artist card shows the set count or search status. Tap **+N** at the end of
the genre row to see the remaining genres. Desktop cards link to individual prepared sets.
Tap the magnifying glass on your phone to search for an artist.
Artist search shows database matches first, ordered by selector trust, while catalogue
suggestions load below them. On phones, results temporarily replace the cards and batch
summary. Use the back arrow to close search and keep your query. Up to three external matches
appear, prioritising exact names and then close prefix matches. External suggestions matching a stored name are hidden;
this does not verify or attach their provider profile. Add an artist or DJ by name or catalogue search: their row appears
immediately and fills in as its background search finishes. Manually added artists stay visible
even with no sets. A failed search shows **Couldn’t check sets**. Select the artist again
in search to recheck their sets in place. Pending digs survive navigation, reloads and server restarts.
Saving an artist dismisses the results and brings their card into view on **On Deck**
while sets are checked. Failed additions keep the search open for retry.

In the **On Deck** tab, choose the hand (**Pass**) to skip an artist for this dig
and set their DJ preference to **Less** for future digs. Their producer preference
stays unchanged. While you’re still on On Deck, choose the pickaxe (**Dig**) to include
the artist again and restore their previous DJ preference. A newer preference edit
takes priority. Passed artists disappear when you leave On Deck, reload or start the dig.

**Start dig** appears beside the counts above the cards. It stays disabled until sets are ready.
On larger screens the sidebar previews the ready artists’ genres when available, then shows
progress and results.
Starting freezes the current selection of ready sets, updates ownership, imports those
cached sets, assesses their tracks and refreshes Listen. Unfinished selectors stay in
the draft for later and do not block the button.
The current source request finishes before import starts. Starting does not repeat source searches
or set-page downloads. A failed assessment can retry the imported dig.
Skipped sets remain prepared for later rather than being marked processed.

Search results are cached for `fetch.search_cache_hours` (default 24). `digs prepare --refresh`
explicitly rechecks discovery, reusing already prepared page contents. Automatic checks retain the existing
per-outcome search cooldowns. `fetch.selector_skip_cooldown_hours` defaults to 168. Manual addition
overrides a selector's automatic cooldown and clears their skip cooldown while reusing fresh search results. A source
challenge stops the current preparation attempt. After restoring access, select the artist
again in search to recheck their sets immediately. Successful preparation records source
checks and pending sets. Only completed digs appear in History. Ordinary reads stay cache-only.

Listen contains the New and Reviewed tabs. On phones, tap a playable track card to
start or resume playback in Now Playing. Tap the current track or the mini-player
to reopen Now Playing. Below the artist, provider links are on the left and
Play queue is on the right. Swipe up or tap the up arrow to see Track details,
where the genre appears beside the provider links. These details follow playback.
The controls stay at the top as you scroll. Tap the cover or swipe down
at the top to return to Now Playing.

In the app installed from Chrome on Android, Back returns through the screens
you opened. At the first screen, Back asks **Exit Crate Digger?** Choose **No**
to stay or **Yes** to exit.

Tap a card’s right chevron to inspect a track without changing playback. For tracks
without audio, tap anywhere on the card. Details opened this way stay on that track
when the song changes. Tap Play beside the title to listen while keeping your place.
When another track is playing, its controls appear in the bottom mini-player.

In **Play queue**, drag a handle to reorder **Next up**. With a keyboard, focus the
handle, press Space, use the arrow keys and press Space again to drop. Escape cancels.
Choosing a song moves it to **Now playing** and skips the songs above it. Previous
still returns to tracks you played. These changes apply to the current playback session.

Scroll down **Next up** to load more tracks, even while paused. The player also
loads more automatically when fewer than ten playable tracks remain. It finishes
the original list first, then continues from the top of **Listen → New**,
skipping duplicates, reviewed songs and tracks without audio. Playback stops when
there are no more eligible tracks.

Tap the active bottom tab to return to its list.
Back restores the previous screen. The current list includes every eligible recording
and loads additional pages of 25 tracks. Reviewed tracks stay visible until a browser refresh.
Click an active review icon again to clear the verdict. Freshness uses the latest dated tracklist appearance, not a guessed release date.

The History tab shows each artist's latest successfully completed dig, with the first card selected
by default. Select a card to see
its exact sets and distinct recommended tracks in the sidebar. Both sidebar sections collapse
independently. Artist names link to their profile; Back restores the originating New Dig tab,
selected card, history filter and scroll position. Switching tabs retains each tab's scroll position
and search text, plus History's selected card and collapsed sections.
Review icons show today's feedback; unreviewed tracks have no icon. The set count covers newly
loaded set pages, not skipped known pages or search results. Recommendation membership comes
from that completed dig's saved results and survives subsequent reviews. Preparation searches
and failed, blocked or running digs do not replace completed history. Artists without a completed
dig are omitted. Older completed digs retain unavailable details as unknown. Next search reflects
the current cooldown, including subsequent preparation checks and skips. History is read-only
and does not replay assessments or provider lookups.

Use `digs prepare [--source NAME] [--refresh]`, `digs show`, `digs add NAME`,
`digs review PERSON_ID up|down|dismiss|clear`, `digs remove PERSON_ID` and `digs start`
for this flow in the CLI. All accept `--json`; source-specific actions accept `--source`.
The equivalent MCP tools use underscores. `digs_add` and `digs_prepare` queue background work;
poll `digs_show` until pending work finishes. `digs_start` returns a run to poll with `runs_show`.
HTTP uses `/api/digs`, `/api/digs/prepare` and `/api/digs/selectors`.

`sync --prepare-only` and `tracklists fetch --prepare-only` remain local planning tools;
they do not search or download sets. Plain `sync` and explicit `sync --artist ...` retain their
existing collection/fetch/ranking behaviour. Use `digs start` to consume a prepared selection.

Artists search includes connected catalogue suggestions, hiding artists already stored locally.
Selecting a suggestion saves its profile and filters the list to that artist, without changing
trust or starting a dig.

Artists includes all collection credits, independently of the next plan or cooldowns. Collection
tracks and production/remix counts are separate from tracks a DJ played in their known sets.
Settings → Logs shows saved progress. Connections contains account setup and connection tests.
In **Listen**, press Space to play or pause and ↑ or ↓ to select a track.
Press L to like, S to skip or D to dislike the selected track.
Sync updates current recommendations. There is no fixed batch or track exploration allocation.
A failed, blocked or partial sync does not run the final reassessment.
Saved history and the legacy crates commands have been removed. Migration deletes saved
selection snapshots and their origins, preserving reviews, taste, tracks and delivery receipts.

Review history keeps every verdict change, including clears, and compares the last matching
review per track with its current verdict. Existing reviews become one historical event on
migration. The current verdict still controls learning and queue eligibility.

`GET /api/queue?limit=50&offset=0` pages the current ranking using cached assessments.
`GET /api/tracks/history` reads review history. Queue reads do not accept an intent.

## Container

[compose.yaml](compose.yaml) runs one app instance as non-root UID/GID 1000 with persistent
named volumes. Start a fresh installation with `docker compose up --build -d`, then open
your configured HTTPS origin (or explicitly configure loopback development as described in
[owner login](docs/owner-login.md)). On first startup the app writes missing settings from
`config.example.yaml`, creates its database and saves a private API token. Issue an owner setup code at the container terminal; after owner login, the setup
checklist uses the existing Connections controls; optional provider credentials are not required
to start, and fresh startup sends no assessment or provider requests. Existing settings are never
replaced by the template. Configuration, account sessions and tokens survive container replacement.

| Location | Contents |
|---|---|
| `/config` | Writable `config.yaml` and installation identity |
| `/data` | Database, account sessions, browser profiles, caches, app-managed secrets and staging |
| `/music` | App-managed completed downloads (writable) |
| `/rekordbox` | Legacy copied collection input (read-only); retain until remote migration is accepted |
| `/run/secrets` | Optional deployment-managed credentials (read-only) |

Mount directories rather than individual mutable files: settings and session files are replaced
atomically. Environment credentials take precedence over configured secret files; Connections
shows those values as managed and prevents editing them. The instance API key imports an existing deployment value once; subsequent rotations use the
protected app-managed file beside the database and ignore legacy inputs. Keep both configuration and data in backups. Installation identity
files protect an established installation against an empty/replaced data volume; startup refuses
to create a fresh database when the saved identity is missing or mismatched. Losing all volumes
cannot be distinguished from a genuinely new installation. Never remove volumes during upgrades.

`CRATE_DIGGER_CONFIG` chooses the settings file. `CRATE_DIGGER_DATA_DIR` anchors default state
paths. Explicit relative paths are relative to the settings file, including after UI edits.
`CRATE_DIGGER_CONFIG_TEMPLATE` is optional and used only to initialise a missing settings file.
The image supplies `/config/config.yaml`, `/data` and its bundled template respectively.

For TrueNAS/Portainer, copy `.env.example` to ignored `.env` and set the host paths,
then run `docker compose -f compose.yaml -f compose.truenas.yaml up --build -d`.
The override adds UID/GID 568 and existing Caddy/Hermes networks; prepare the host directories
with matching ownership. The music destination must be exclusively managed by this app before
enabling downloads. All paths selected inside the app refer to container-visible mounted folders.
The base deployment requires no existing proxy networks or host-specific folders.
For the legacy local adapter, the rekordbox mount must contain a copied `master.db` (and any
accompanying WAL), not an XML export or music folder. The native Mac service now provides the
remote collection path; use [collection host setup and migration](docs/collection-hosts.md).
Preserve the old read-only mount until that migration is accepted; the existing NAS Compose
definition still requires its configured directory. The TrueNAS bind mounts refuse missing host paths so a
misspelt path cannot silently become an empty collection or replacement data directory.
Set `api.public_origin` to the exact HTTPS origin and `api.trusted_proxies` to the narrowly
trusted proxy addresses/networks. Preserve the original Host header. Arbitrary forwarded headers
do not influence origin checks; production cookies remain Secure on the internal HTTP hop.
Check TrueNAS ACLs as well as ownership: inherited access can remain after `chmod`.
Credentials remain optional during onboarding. To supply the two deployment-managed secret files,
set their file paths in `.env` and append `-f compose.secrets.yaml` after the other Compose files.
Otherwise enter the assessment key in Connections and let the app generate its persistent token.

Run `python3 scripts/smoke_container.py local/crate-digger:latest` after building the image.
The test uses disposable named volumes, fixture credentials and generated audio: it verifies
cold startup, non-root browser execution, real ffmpeg/Beets import, settings and token persistence,
managed-secret restrictions, graceful shutdown and missing-volume protection. It deletes only
its own containers and volumes. The delivery workflow runs image smoke tests alongside
application tests. Both must pass before publication. Only version releases build and
bundle the Apple silicon installer. Main publishes the tested image
to GHCR with its full commit tag; version tags publish a versioned image and native release
assets. See [CI/CD and Mac installation/update](docs/releasing.md) for the exact gates, artifact
retrieval, first owner setup, release credentials and rollback. Deploy a fixed image tag using
`CRATE_DIGGER_IMAGE`; upgrades replace the container while retaining its volumes.

### Private Portainer deployment

The workflow's deployment job runs only after the main-branch verification/native build gates
and container smoke checks pass and the immutable image is published. It advances the generated `deploy` branch with one `compose.yaml`, pinning
the image by its immutable registry digest. That branch contains the merged NAS configuration,
with no build instructions or credentials. Host paths and secret-file paths remain variables
supplied by Portainer. An older workflow cannot promote after main has advanced; re-running an
unchanged promotion leaves the deployment branch alone. Version tags do not change the NAS target.

Configure a Git-backed Portainer stack to read `refs/heads/deploy`, Compose path `compose.yaml`,
and enable source polling every five minutes using Portainer's
[GitOps update settings](https://docs.portainer.io/user/docker/stacks/add#gitops-updates).
Portainer makes outbound connections to GitHub and GHCR; it needs no
public API, webhook, VPN or GitHub runner on the NAS. Supply read-only repository access and
GHCR package access in Portainer, and load the NAS variables from `.env.example`. This deployment
uses the existing deployment-owned secret files; keep `OPENAI_API_KEY_FILE` and
`CRATE_DIGGER_TOKEN_FILE` pointed at those files. Do not put credential values in Git.

An existing editor-created stack must be migrated deliberately: export its saved definition and
environment, back up its configuration and database, and preserve its project name, mounts,
networks, UID/GID and proxy settings. Portainer cannot turn an editor-created stack into a
Git-backed stack merely by changing its Git settings. Keep the current app running until the
tested image and deployment branch exist; verify the replacement through Portainer and the app's
native health check. Do not run two app instances against the same database. Disable other image
updaters for this stack so Git polling is its only deployment owner.

The workflow needs `contents: write` only in its promotion job, and `packages: write` only in
its image job. It uses the repository's automatic `GITHUB_TOKEN`, with no NAS credentials.
Promotion means a tested image is available for Portainer to pull; it does not mean the private
NAS deployment has completed. Check Portainer's deployment result and the NAS health monitor.
For rollback, restore a previously reviewed deployment definition on `deploy`; if an upgrade
changed the database schema, check compatibility or restore the matching data backup first.

For SoundCloud account sign-in on a NAS, set
`providers.soundcloud.session_path: /data/soundcloud-session.json`. Keep `/data` on a persistent
writable NAS mount owned by the container's UID/GID (568 in the example). Approve the sign-in link
from any browser; the container only makes outbound HTTPS requests, so it needs no GUI, additional
port, public callback URL or access to your computer's browser profile. The mode-0600 session file
survives container replacement on that mount. Keep it in private backups; no tokens or pairing
codes are saved in run history, and the approval link is shown only while sign-in is active.

Live SoundCloud acceptance on 28 October 2026 verified browser approval without registered app
credentials, private session persistence, token renewal through the web endpoint (including both
rotated auth cookies), account validation after renewal and after constructing a fresh backend
session, and an authenticated HTTP 206 AAC/fMP4 playback sample. The source manifest contained
only opaque relay references. Device pairing returns HTTP 201 on successful sign-in; this is
covered by regression tests. A live NAS/container run remains unverified locally.

## Collection outcomes and evaluation

Collection sync records first observed copies prospectively, separating baseline imports,
known later additions and uncertain dates. Collection additions never create reviews or
train weights. Removed copies leave their outcome history intact. CLI/MCP receipts prove delivery only; foreground web rows at least half visible record separate,
idempotent display receipts. None proves listening or purchase causation.

`outcomes history --track-id ID --json` reads chronology across equivalent IDs, with run
links and frozen review or exact-input assessment bases for successful finds. Later reviews,
identity conflicts and changed assessment inputs are shown alongside the original evidence.
HTTP `GET /api/outcomes/history` and MCP `outcomes_history` expose the same factual record.
`model eval --no-judge --json` adds logical-track review/unknown denominators and separate
stage, regular/requested and top/exploration cohorts. Ninety-day adoption rates need mature,
observed collection follow-up; absent reviews remain unknown. Existing AUC/learning stays
review-based. [Metric definitions and study limits](docs/outcomes.md) describe the contract.

## Choosing search targets

`tracklists fetch` and `sync` choose people locally from collection credits and explicit positive
DJ preferences. Collection support uses owned recordings, plays, ratings and addition dates;
one DJ preference adjustment is added. Blocks, per-source cooldowns, collection
exploration and productive-search limits remain enforced. Remix ownership supports its credited
remixer rather than endorsing the original artist's selections. Indirect collection credits
can enter exploration; source-only people need a positive DJ preference or manual addition.

New Dig, dry-runs and Artists use this same local plan. Selection makes no model requests and
has no assessment cache or search guidance. Named `--artist` requests preserve supplied order
and skip feeds. Runs retain selected people separately from actual searches and factual finds.
Decisions remains responsible for song fit and requested intent, independently of
search selection. [Selection behaviour](docs/search-selection.md).

Completed dig imports move their selectors into history even when some songs remain withheld.
Use **Retry missing assessments** in the task panel, or `assessments retry`, to retry those
answers separately without fetching sets, syncing collections or refreshing the taste context.


## Personal genre buckets

Collection sync treats Rekordbox genre labels as known-good owner tags: new labels enter the
personal vocabulary automatically, and edits refresh their tracks and classification examples.
Existing aliases, groupings, exclusions, retired buckets and track overrides are preserved.
This is local and makes no provider or AI calls.

Settings → Grouping contains collapsible Groups and duos, Merge artists and Merge genres
sections. Headings and help stay visible while the lists are collapsed. Under Merge genres,
add or rename genres, choose the genres included under each name, and remove them in place.
Adding an existing approved genre under another combines them in one step; the merged name
then appears among that genre's included genres. Parent relationships and source-only terms
use CLI/MCP.
Clean installations start empty; Rekordbox is optional. Verified exact
provider buckets and unopposed agreement resolve locally; broad or missing labels use bounded
artist/collection inference. Supported distinct styles can become buckets automatically.

Track details show cached primary genres as display-only badges; recording overrides use CLI/MCP.
Raw collection/provider
metadata and recommendation ranking remain unchanged. Browsing and reviews make no genre calls.

`genres enrich --limit 200` starts or resumes a durable recommendations pass, using the cached recommendation threshold. Repeat for the next portion. `genres recompute` uses saved evidence only.
See [personal track genres](docs/track-genres.md) for policy, budgets, CRUD and profile import.


## Download liked tracks

To download music in the web app, open **Downloads → Queue**. Filter your liked tracks
to narrow the list, then use the download button to queue up to 500 ready tracks matching
the filters, including tracks beyond the visible page. Liking a track never starts a download.
Follow progress in Downloads or use the toast to return there from another screen.
Open **History** to see past downloads.

The backend downloads exact saved Tidal matches, verifies complete audio with ffmpeg, and imports
through bundled Beets. Crate Digger's resolved personal genre supplies the file tags and
`YEAR / GENRE` comment. Unknown genres stay blank. Beets does not run a competing genre classifier.
Retry reuses retained artifacts and import markers. Download again deliberately keeps a new copy.
History records completion at that time; later file moves/deletions are not monitored.
Ownership still comes from rekordbox collection sync.

Both tools and their pinned dependencies are installed in `/opt/acquisition` inside the app image,
separate from the API environment. No downloader container, SSH access or Docker socket is needed.
The image includes ffmpeg/ffprobe. The bundled pins are Beets 2.14.1, Streamrip 2.2.0 at an
exact Git commit, and patched Pillow 13.0.0 through a tested dependency override. On the Mac, `make acquisition-runtime` installs the equivalent
isolated environment for tests; ffmpeg/ffprobe must also be on PATH.

Acquisition defaults disabled. The single **Downloads** section in **Settings → Connections**
has one enable toggle, **Streamrip quality** buttons and a **Download location** folder picker.
The location is the final destination for completed, tagged files. Downloads also appear in Settings → Logs, with the same saved stage traces as download history. The adjacent connection test verifies
Streamrip with the saved Tidal session and checks destination read/write/delete access using a
temporary file. Download settings remain available while digs and enrichment run. Internal importer paths remain
in server configuration. Use the existing **Tidal** sign-in for both listening and downloads. Streamrip has no separate account
or credential file: the Tidal provider renews its session and hands the current access token
privately to each download process. Old `downloaders.streamrip.config_path` values remain accepted
but are ignored. Beets creates its own database at `/data/beets/beets.db` and defaults to
`Artist - Title` naming; an app-owned Beets naming file is optional.

Mount the music destination at `/music` and confirm that the app owns imports to that destination.
Other writers to the same destination must be stopped or use the shared
`<beets-database-stem>.imports.lock` lock. This is a filesystem ownership requirement, not a
dependency on another service. Adopting an old Beets database is an optional, separately reviewed
migration; it is not part of normal setup.

Example server configuration (preserve existing sections):

```yaml
acquisition:
  enabled: true
  exclusive_imports: true  # This app owns imports to the chosen music destination.
  staging: /data/downloads
  slots: 2
downloaders:
  streamrip:
    enabled: true
    quality: 1  # 320kbps AAC
importers:
  beets:
    enabled: true
    config_path: /config/acquisition/beets.yaml
    database: /data/beets/beets.db
    library: /music
```

CLI: `downloads list --tab on-deck`, `downloads list --tab history`,
`downloads show JOB_ID`, `downloads add --track-id ID --request-key UNIQUE_KEY`,
`downloads retry JOB_ID --request-key UNIQUE_KEY` and
`downloads cancel JOB_ID --request-key UNIQUE_KEY`. All accept `--json`.
Mutations call the running backend; they report blocked if it is unavailable.
MCP exposes matching `downloads_*` tools. See [download architecture and cutover](docs/download-queue.md).
