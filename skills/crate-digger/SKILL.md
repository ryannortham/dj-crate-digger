---
name: crate-digger
description: Crate Digger music discovery over MCP. Use for track recommendations or saved crates, review history, producer, remixer or DJ preferences, traits, taste notes, followed feeds, known people, identity and data-quality repair, and sync, tracklist fetch or evaluation runs.
---

Crate Digger is the system of record for the owner's actionable taste: reviews, preferences, traits, notes and learned weights. Keep conversational context in Honcho; write taste changes only when explicitly instructed. Development/debugging and criticism of recommendations do not authorise live data changes. Tool names match the owner's CLI: tool `tracklists_fetch` is `crate-digger tracklists fetch`.

## Recommending

1. Call `queue_list` (default `limit` 10, `offset` 0) to page the universal current ranking. Every page uses the same relevance-and-freshness order. Reads use cached assessments; sync updates them.
2. Before recommending a track, call `tracks_show` and describe it with its facts: DJ sets, charts and playlists listing it, each source's `signals` (such as 1001tracklists plays), DJs, events, owned tracks played alongside. Every reason comes from those facts or the contribution breakdown. Current recommendations have no exploration slots. Historical saved lists can retain that old slot metadata.
3. Share the item's provider `links` (such as Tidal) when present.

Check `assessment.status` and `assessment.withheld` in current-list responses. Tracks missing
current fit or active trait answers are withheld. Explain `partial` or `blocked` readiness;
an empty blocked list means assessments are needed, not that no music was found. Do not
substitute unassessed library tracks or start paid assessment without an explicit dig request.

## Making crates and returning links

Use the current list for recommendations. Only call the legacy `crates_create` tool when the owner explicitly asks to save a separate selection, then poll `runs_show` until terminal.
Use its successful `result.url` as the owner's review link. Requests are stored with the crate,
never as taste. Examples:

- "Find new drum and bass": `crates_create(intent="new drum and bass")`.
- "What has this selector been playing?": `crates_create(selector="Selector name")`. If stored
  sets are missing, run `tracklists_fetch(artists=["Selector name"])`, wait for completion, then
  create the crate.
- "Good songs at Let It Roll 2026": `crates_create(event="Let It Roll 2026")`; `event` matches
  stored event names or tracklist titles. For a supplied set link, use `tracklists_add(url=...)`
  first. Fetching a new festival page is not supported.
- "Tracks from drum and bass sets": `crates_create(genre="Drum & Bass")`, matching stored set
  genres; use `intent` instead when the request describes the music itself.

Optional `name` labels the crate; `limit` sets its size. Filters may be combined. No match or an
unavailable judge for an intent fails without saving a crate: report the run's reason, and only
share a link returned by a successful result. `crates_list` and `crates_show` reopen saved lists
in their original order with today's verdicts. Successful syncs update the current list without creating a crate. Ordinary queue reads save none.

Crate links contain no token. An unenrolled device asks the owner to open the private token link
printed by `crate-digger serve` once; keep that token out of the shared crate URL.

## Reading stored evidence

- `tracks_show` reads cached assessments only, never spending API calls. Uncached assessment features stay unknown. It includes `appearances`: every stored tracklist, with its kind, curators, event, date, URL and `counted` flag. Count only counted sets when explaining the `sets` total. Queue facts include `last_seen` from counted tracklists.
- `tracks_reviewed` pages through current reviews newest first; optionally filter `verdict` by `up`, `down` or `dismiss`.
- `tracks_history` reads every verdict and clear; filter by `track_id`, `month` (`YYYY-MM`) or
  `verdict`, including `clear`. Results include the crate origin and current verdict, plus a
  then-versus-now summary for the matching tracks.
- `people_list` searches names and filters by `role` (`producer`, `remixer` or `dj`) and `preference`. The DJ directory includes every collection credit, known selector and DJ preference, independently of the next search plan or cooldowns. `collection_tracks`, `owned_productions` and `owned_remixes` describe collection relationships; DJ `owned_tracks` counts owned recordings played in their sets. `search_waits` explains active automatic-search cooldowns. `people_show(person_id, role)` returns that role's tracklists and reviewed tracks.
- `people_history(source=..., search=..., limit=..., offset=...)` reads each person's latest search, exact newly loaded sets and frozen recommendation membership, with today's reviews. Null sets or recommendations mean details were not recorded, not zero results. Reads never contact providers or judges. Counts deduplicate equivalent recordings.
- `people_search(query=..., limit=...)` explicitly searches stored names and connected provider catalogues, including people outside the collection. It returns profile identities and photos without saving taste or collection data. Namesakes remain separate; choose the intended profile rather than treating a name match as verified identity. Provider errors retain stored matches.
- These lists accept `limit` (1–200) and `offset` and return `items` and `total`. Continue paging when the owner asks for all results.

## Identity and data quality

Use `diagnostics_show` for read-only schema/integrity, ownership, identity/credit, source URL,
stored link-evidence and cache-coverage checks. It never migrates, prunes, judges or contacts
providers. An incompatible/unavailable database is reported explicitly. Equivalent IDs are
retained intentionally; stored fit coverage does not prove exact-current-input cache validity.
Do not turn missing judgements into dislikes or claim that a stored link was checked live.
Recommendation replay is separate and is not implemented by this tool.

`tracks_show.identity` explains equivalent IDs and any matched owned recording. Queue/crate
eligibility and discovery yield use this same identity. Historical crates keep their IDs/order.
For duplicate or malformed records, call `identity_repair(dry_run=true)` to inspect equivalence,
credit changes and review/preference/link conflicts without writes or network calls. When the
owner asks to fix the data, call `identity_repair(dry_run=false)` and poll `runs_show`; the result
includes a recovery backup path. Report unresolved conflicts. Ambiguous preference moves and
conflicting raw observations stop repair. A new `tracks_review` verdict on any equivalent ID
resolves conflicting current reviews; prior history stays intact. Use the owner's verdict.

## Repairing and finding listening links

For a wrong provider link, use `links_match(provider=..., force=true)` and poll the run. Force
rechecks successful links as well as misses. Errors keep old links; a confirmed miss invalidates
one. Failed runs retain per-track results, so report partial success accurately. Stored link
`evidence` describes the checked candidate or source reference; null means an unverified legacy
link. Link confidence does not establish ownership.

Optional SoundCloud resolves source references for tracks lacking a preferred listening link.
For requested tracks missing references, run `links_backfill(provider="soundcloud", track_ids=[...])`
and poll; omitted IDs use the cached queue. It loads only relevant source pages and honours
challenge/backoff handling, without paid judging. Then use `links_match(provider="soundcloud")`.
Share returned external links. Embedded playback is not implemented. These tools never change
playlists.

## Recording reviews

Call `tracks_review` with `up`, `down` or `dismiss` only when the owner explicitly instructs you to save that review (`clear` undoes one). Criticism during app development or evaluation is not permission to edit live reviews. Include `crate_id` when reviewing a saved crate. Each call appends history, so reconcile an uncertain response with `tracks_history` before retrying. Map "love it" or "add it" to `up`, "not for me" or "avoid stuff like this" to `down`, and "skip" or "not now" to `dismiss`. A review retrains local weights from cached answers without paid calls; report the new popularity direction only if asked. Review examples stay stable until a successful `sync` or explicit `model_train` applies them. Those operations can require new assessments; do not invoke them after every review.

## Changing taste

`prefs_set`, `prefs_remove`, `traits_set`, `traits_remove` and `settings_set` change future rankings, so each one needs explicit owner confirmation first: restate the exact change (name, role, value, or the full notes text) and wait for a yes.

- Producer, remixer/editor and DJ roles are independent. New producer preferences apply to original productions; remixer preferences apply to credited versions. Existing producer preferences with `all_credits` scope retain their broad effect until explicitly changed. A DJ `block` stops their sets counting as evidence and stops searching them. Confirm which role the owner means.
- Traits are yes/no questions about a track with a weight from -1 to 1 and optional `exclude_above` or `require_above` thresholds. Traits only take effect when the judge is enabled.
- Feeds are charts and playlists a source publishes repeatedly, such as a genre's top 100. `feeds_list` shows those followed; with `available=true` it also lists what each source offers. `feeds_follow` and `feeds_unfollow` change what `tracklists_fetch` reads, so confirm the source and feed first.
- `settings_set` accepts `notes` (track taste) or `search_target_notes` (selector search guidance), replacing only that field's whole text. Read `settings_list`, then confirm the full replacement text. Search guidance changes selector assessments only; saving makes no paid calls.

## Runs

`runs_show` includes ordered, timestamped saved progress and failure context after restart.
The last 200 events of each of the newest 100 runs are retained; run summaries remain.
Pruning occurs only on event/run writes. `events_truncated` marks a partial tail; older runs
or runs predating event storage may have no saved events. Interrupted runs retain their last
useful progress and are marked failed. Credentials are redacted; device-login instructions
are transient and disappear after completion/restart. Use the owner's current login session
instead of treating a historical connection notice as an active device code.

A **search target** is a person a source searches to find tracklists, independently of their
producer/DJ roles. Each source keeps its own search checks and cooldowns. Settings use the
`search_target_*` names, including `search_target_exploration_share`; `settings_list` returns
the current names. Fetch arguments such as `artists` and result fields such as `person_id`,
`plan` and `searched` are unchanged.

To suggest a dig list, call `sync(prepare_only=true, source=...)` and poll its run. This updates
the collection and assesses all eligible people without searching sets, changing preferences or
saving a crate. `tracklists_fetch(prepare_only=true)` uses the stored collection instead. Both
retain source backoff; combine neither with named artists. Present judged suggestions plus
waiting people and their next-eligible dates. If coverage is incomplete, explain the unavailable
assessment and offer a manually chosen list; do not present fallback counts as taste matches.
Normal judged suggestions require Promising (3/4) or an explicit positive DJ preference.
Every eligible collection credit can be explored regardless of assessment score or past set count.
Assessments rank these people rather than vetoing them. With exploration enabled, collection
exploration also fills places left by too few strong picks. Source-only people require an explicit positive DJ preference or manual addition. Honour blocks, cooldowns and a zero
exploration share. Describe exploratory picks as unproven, never as established taste matches.

For a reviewed dig list, pass `sync(artists=[...], source=...)` in the agreed order. This updates
the collection, searches exactly those names and updates the current list on success. Explicit
lists skip automatic person reassessment, reselection and feeds; they attempt the whole list
rather than stopping at the automatic productive-search limit. Source backoff/challenges still
apply. Empty lists are rejected, never interpreted as automatic selection. Removing a person
from one dig changes only that request, not their persistent preference. Criticism of a suggested
list is not an instruction to save dislikes for everyone on it.

Long tasks start a run and return it at once: `sync` (collection, then tracklists), `collection_sync` (optional `collection` to sync just one), `tracklists_fetch` (optional `artists`, which searches people only, and `source` to fetch just one source), `tracklists_add` (`url`, or `text` of a DJ set's `Artist - Title` lines with a `title`), `model_train`, `model_eval` (`judge=false` for code-only signals) and `links_match` (optional `provider`; links the top of the queue to each provider without touching playlists). Poll `runs_show` until the status is `done`, `blocked` or `failed`, waiting about 30 seconds between polls; its `events` carry readable progress lines and `result` the outcome. Only one run goes at a time: a busy error means another is running, so report it rather than retrying in a loop. `tracklists_fetch` with `dry_run` returns whom it would search, and why, without starting a run.

Repeated crate requests reuse exact-input assessment answers; creating a crate never adds its request to taste. The result includes `spend` for new requests and tokens, with a configured cost estimate.

If a run fails or `status` lists next steps, `integrations_list` shows each collection and the judge backend with any setup it still needs; pass those hints to the owner rather than guessing. A failed `collection_sync` names the collection it could not read; the others were still saved.

`blocked` means a source served a challenge page and is backing off; the result names it under `sources`, and the other sources still ran. Tell the owner, who can run `crate-digger sync --headed` at the Mac, and do not start another fetch. Provider playlist changes and integration logins are not available over MCP; the owner runs `crate-digger playlist sync` or `crate-digger integrations login NAME` at the Mac.

## Artwork and embedded listening

Queue, track, crate and reviewed reads expose stored link `artwork_url` and `embed_url`.
Credits, `dj_people` and `curator_people` carry `person_id`, `name` and provider `artwork`.
People reads include the same photos. Reads never call a provider. Sync and crate creation
optionally enrich current recommendations (or an explicitly saved selection), then people; `links_match` also refreshes legacy
artwork. The shared request budget can defer items, and optional failures do not fail a saved
crate. Report enrichment failures/deferred counts and login hints. Do not claim full playback
from a catalogue login: the web embed has its own Tidal browser sign-in and supports previews.

## Factual outcomes

`outcomes_history(track_id=..., limit=..., offset=...)` shows discovery, first collection
observations, delivered/displayed recommendations, frozen successful-find bases and review
changes across equivalent IDs. Baselines, uncertain dates and ambiguous identity are explicit.
Ownership and collection adoption never imply a review or become learner labels. A successful
find's historical review or exact cached assessment remains even after ownership or a clear;
current review conflicts and superseded assessment inputs are reported separately.

`queue_list` and `crates_show` record MCP delivery only. A saved crate or returned review URL
proves generation, not owner display or listening. `outcomes_display` accepts a web client's
actual visibility receipt for its existing presentation; do not call it based on an MCP reply.
Delivery does not prove that Hermes recommended every item to the owner. Reads through
`runs_show` do not manufacture exposures. Never infer purchase causation from chronology.

`model_eval(judge=false)` adds descriptive, logical-recording outcome cohorts and explicit
reviewed/unknown denominators. Adoption rates use a mature 90-day window with collection
follow-up; null means insufficient observation, not failure. Review-based AUC and learned
weights remain authoritative. Ranking, exploration and repetition policy are unchanged.

## Judged search targets

Automatic `tracklists_fetch`/`sync` sends raw owner taste and person evidence to the configured
judge in batches of up to 50 independent person-score questions. Normal selection uses a 0–4
rubric and one DJ adjustment. Explicit preference values stay out of evidence; producer and DJ
roles remain independent. Code preserves blocks, cooldowns, exploration and source backoff.

`tracklists_fetch(dry_run=true)` reads exact-current-input cached plans and coverage only;
it never judges, contacts providers or writes answers. Missing/invalid coverage, disabled
judging or backend unavailability causes the whole source's labelled collection-backed fallback.
Fallback normal picks need collection support or an explicit positive DJ preference.
Automatic candidates are collection credits and explicit positive DJ preferences; source-only
people do not enter through fetched sets. Exploration uses direct and indirect collection credits.
Fetched set counts, overlap, selector associations and historical predicted successes affect
neither assessment input nor ordering. Search evidence includes credit roles and versions so an owned remix is not mistaken
for endorsement of the original artist's selections. `search_target_notes` supplies the owner's
search direction separately from track taste. It invalidates only search assessments.
Never describe partial results as a fully judged plan. Named artists bypass model selection;
source backoff skips fresh assessment. Run results expose selected people separately from
actually searched people, logical tracklists/new finds, exploration coverage and spend.
Track ranking and explicit-review learning remain unchanged. Successful-find history remains an outcome record, not artist-selection evidence. A few fetches do not prove better discovery.


The activity taste model is opt-in and defaults to `legacy` while validation is pending.
For activity coverage, snapshot refresh rules or batching evaluation, read
`docs/evolving-taste.md`. Ordinary reads/reviews do not refresh snapshots or spend on judging.
