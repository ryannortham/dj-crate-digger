---
name: crate-digger
description: Crate Digger music discovery over MCP. Use for track recommendations, review history, producer, remixer or DJ preferences, followed feeds, known people, identity and data-quality repair, explicit track downloads and acquisition history, and sync, tracklist fetch or evaluation runs.
---

Crate Digger is the system of record for the owner's actionable taste: reviews, preferences and learned weights. Keep conversational context in Honcho; write taste changes only when explicitly instructed. Development/debugging and criticism of recommendations do not authorise live data changes. Tool names match the owner's CLI: tool `tracklists_fetch` is `crate-digger tracklists fetch`.

## Recommending

1. Call `queue_list` (default `limit` 10, `offset` 0) to page the universal current ranking. Optional `genre_id` filters approved tags before pagination; `0` selects untagged tracks. Every page preserves the same relevance-and-freshness order. Reads use cached assessments; sync updates them.
2. Before recommending a track, call `tracks_show` and describe it with its facts: DJ sets, charts and playlists listing it, each source's `signals` (such as 1001tracklists plays), DJs, events, owned tracks played alongside. Every reason comes from those facts or the contribution breakdown. Current recommendations have no exploration slots.
3. Share the item's provider `links` (such as Tidal) when present.

Check `assessment.status` and `assessment.withheld` in current-list responses. Tracks missing
current fit answers are withheld. Explain `partial` or `blocked` readiness;
an empty blocked list means assessments are needed, not that no music was found. Do not
substitute unassessed library tracks or start paid assessment without an explicit dig request.

Completed dig imports move selectors into history even when assessments remain withheld.
Call `assessments_show` to read current cached readiness without API calls.
When the owner asks to retry missing assessments, call `assessments_retry` and poll `runs_show`.
This can spend API calls, reuses valid answers and preserves frozen taste; it does not fetch
sets, sync collections or retrain. Report any remaining withheld tracks.

## Reading stored evidence

- `tracks_show` reads cached assessments only, never spending API calls. Uncached assessment features stay unknown. It includes `appearances`: every stored tracklist, with its kind, curators, event, date, URL and `counted` flag. Count only counted sets when explaining the `sets` total. Queue facts include `last_seen` from counted tracklists.
- `tracks_reviewed` pages through current reviews newest first; optionally filter `verdict` by `up`, `down` or `dismiss`.
- `tracks_history` reads every verdict and clear; filter by `track_id`, `month` (`YYYY-MM`) or
  `verdict`, including `clear`. Results include the current verdict, plus a
  then-versus-now summary for the matching tracks.
- `people_add(name, provider?, external_id?, artwork_url?)` saves a visible artist profile, optionally with a selected catalogue identity, without changing taste or preparing a dig. Repeated adds reuse the same person.
- `people_list` searches names and filters by `role` (`producer`, `remixer` or `dj`) and `preference`. The DJ directory includes every collection credit, known selector and DJ preference, independently of the next search plan or cooldowns. `collection_tracks`, `owned_productions` and `owned_remixes` describe collection relationships; DJ `owned_tracks` counts owned recordings played in their sets. `search_waits` explains active automatic-search cooldowns. `people_show(person_id, role)` returns that role's collection, tracklists, reviewed tracks and `recommendations` combining current and reviewed tracks with recorded recommendation receipts, in score order. They use cached assessments only, put unassessed reviewed tracks last and paginate after filtering to the person. Track `recommended_at` is the first recorded delivery or the completion of a dig that saved the recommendation; `reviewed_at` is the current review timestamp. Tracks without a recorded recommendation date are omitted; missing review dates are null.
- `people_history(source=..., search=..., limit=..., offset=...)` reads each person's latest successfully completed dig, exact newly loaded sets and frozen recommendation membership, with today's reviews. Preparation searches and failed, blocked or running digs do not replace completed history. Null sets or recommendations mean details were not recorded, not zero results. Reads never contact providers or judges. Counts deduplicate equivalent recordings.
- `people_search(query=..., limit=..., catalogue=True)` returns stored names ordered by selector trust, then up to three connected catalogue suggestions, ranked by exact name, prefix and name closeness. Set `catalogue=False` for database-only results without provider calls. External suggestions matching a stored name are hidden without verifying or attaching their profile; catalogue results never change stored profile metadata. Distinct catalogue identities remain separate when no stored name matches. Results include photos and profile identities without saving data; provider errors retain stored matches.
- These lists accept `limit` (1–200) and `offset` and return `items` and `total`. Continue paging when the owner asks for all results.

## Identity and data quality

`collection_hosts_list` reads saved native host status and stable local collection instance IDs.
It never contacts hosts or returns credentials. Pairing, testing, library selection and disconnect
belong in the owner's Connections screen, not MCP. `collection_sync(collection=...)` accepts the
local instance ID from this list. Offline/disconnected hosts retain their previous imported data;
remote revocation pending is not confirmation that remote access has been revoked.

For split composite names or duplicate artist names, use `names_list`, then preview
`names_set(name="Truth x Lies", dry_run=true)` to keep the full name together. For variants,
pass explicit complete names in `variants`, for example `name="Hyperbeam"` with
`variants=["OMNOM pres. HYPERBEAM", "OMNOM (Hyperbeam)"]`. Individual members are separate
people: keeping Truth x Lies together does not merge all Truth or Lies credits or preferences.
Apply the requested correction with `dry_run=false` after inspecting `credit_changes` and
`conflicts`. Saving backs up the database, reparses affected credits and retains raw inputs,
reviews and frozen assessments without network calls. Conflicting settings block the save.
`names_remove(name, dry_run=true)` previews removing a whole-name or merge rule; pass
`variant="..."` to remove one alias. Apply with false after reviewing the credit changes.
Removal reparses raw credits; combined settings and search history stay with the main name.
Restoring the recovery backup is required to undo those historical settings/history moves.

Use `diagnostics_show` for read-only schema/integrity, ownership, identity/credit, source URL,
stored link-evidence and cache-coverage checks. It never migrates, prunes, judges or contacts
providers. An incompatible/unavailable database is reported explicitly. Equivalent IDs are
retained intentionally; stored fit coverage does not prove exact-current-input cache validity.
Do not turn missing judgements into dislikes or claim that a stored link was checked live.
Recommendation replay is separate and is not implemented by this tool.

`tracks_show.identity` explains equivalent IDs and any matched owned recording. Queue
eligibility and discovery yield use this same identity.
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

For a requested recheck of missing links, use `links_match(provider=..., track_ids=[...],
missing_only=true, force=true)` in batches of at most 200 IDs. Explicit IDs replace queue/history
selection; missing-only preserves successful links on equivalent recordings too. Each run retains
provider request limits. Requeue `deferred` outcomes in a new batch; report failures separately.

Optional SoundCloud resolves source references for tracks lacking a preferred listening link.
For requested tracks missing references, run `links_backfill(provider="soundcloud", track_ids=[...])`
and poll; omitted IDs use the cached queue. It loads only relevant source pages without paid
judging. A source challenge ends the current attempt; retries can run immediately.
Then use `links_match(provider="soundcloud")`.
Share returned external links. Embedded playback is not implemented.

## Recording reviews

Call `tracks_review` with `up`, `down` or `dismiss` only when the owner explicitly instructs you to save that review (`clear` undoes one). Criticism during app development or evaluation is not permission to edit live reviews. Each call appends history, so reconcile an uncertain response with `tracks_history` before retrying. Map "love it" or "add it" to `up`, "not for me" or "avoid stuff like this" to `down`, and "skip" or "not now" to `dismiss`. Reviews update local ranking without paid calls. Activity mode applies bounded review deltas while preserving fitted weights and paid song fits; other modes retrain from cached answers. Individual review examples stay frozen until successful `sync` or explicit `model_train`. Those operations can require new assessments; do not invoke them after every review.

## Changing taste

`prefs_set` and `prefs_remove` change future rankings, so each one needs explicit owner confirmation first: restate the exact change (name, role and value) and wait for a yes.

- Producer, remixer/editor and DJ roles are independent. New producer preferences apply to original productions; remixer preferences apply to credited versions. Existing producer preferences with `all_credits` scope retain their broad effect until explicitly changed. A DJ `block` stops their sets counting as evidence and stops searching them. Confirm which role the owner means.
- Feeds are charts and playlists a source publishes repeatedly, such as a genre's top 100. `feeds_list` shows those followed; with `available=true` it also lists what each source offers. `feeds_follow` and `feeds_unfollow` change what `tracklists_fetch` reads, so confirm the source and feed first.

### Artist affinity tuning

`affinities_show(person_id)` reads current producer/selector review values, collection
aggregates and recording provenance. `affinities_set(person_id, role, adjustment)` saves
an offset from automatic evidence in [-2,2]. Zero restores automatic. Reviews trim any
excess offset at either limit of [-1,1] so the next opposing vote moves trust immediately. `affinities_step(person_id, role, direction,
operation_id)` atomically steps by ±0.1. Use producer or selector and direction -1 or 1.
Reuse the same operation ID after an uncertain response; `affinities_show` with that ID
reports whether it applied. Save only the requested person/role change.

Song assessment is the sole taste engine. Reviews and manual tuning apply bounded local
deltas without paid calls or cache invalidation. Assessments use a fixed internal discovery policy; free-text taste settings are retired.
Affinities do not change search selection. Read `docs/local-feedback.md` for baseline rules.

## Runs

`runs_show` includes ordered, timestamped saved progress and failure context after restart.
When the owner asks to cancel a sign-in, call `runs_cancel(run_id)` and poll `runs_show`
until `result.cancelled` is true. Only sign-ins can be cancelled; an already saved
session completes normally. Existing account sessions are preserved.
The last 200 events of each of the newest 100 runs are retained; run summaries remain.
Pruning occurs only on event/run writes. `event_history` is `complete`, `partial`, `expired`
or `unavailable`; `events_truncated` is true for partial or expired history. Inspect stored
`params`, `result` and `error` when events are missing. Missing events on older runs without
sequence metadata have an unknown cause. Interrupted runs retain their last
useful progress and are marked failed. Credentials are redacted; device-login instructions
are transient and disappear after completion/restart. Use the owner's current login session
instead of treating a historical connection notice as an active device code.

A **search target** is a person a source searches to find tracklists, independently of their
producer/DJ roles. Each source keeps its own search checks and cooldowns. Settings use the
`search_target_*` names, including `search_target_exploration_share`; `settings_list` returns
the current names. Fetch arguments such as `artists` and result fields such as `person_id`,
`plan` and `searched` are unchanged.

For the prepared-set workflow, call `digs_prepare(source=...)`, then poll `digs_show` until
`pending` is false. Preparation uses the local selector plan and downloads complete sets without
importing or judging tracks. `digs_show` is cache-only and includes actual set titles, dates and
readiness. Report failed/blocked checks separately from selectors with no new sets.

`digs_add(name, source=...)` adds a manual selector immediately and queues their search. Poll
`digs_show` for the same row to fill in. Fresh searches are reused for 24 hours by default.
Manual additions override individual cooldowns. A source challenge ends the current attempt;
retries can run immediately.
`digs_prepare(refresh=true)` explicitly rechecks discovery while reusing prepared page contents.
Preparation also caches artist images within each provider’s normal budget. A successful dig
queues the next batch for background preparation; this never imports tracks or calls the judge.
`pending` tracks set readiness; `busy` can remain true while artist images finish caching.

Use `digs_review(person_id, verdict, source)` only for explicit owner feedback: `up` raises DJ
priority, `down` lowers it and excludes their sets, `dismiss` excludes them and sets a skip
cooldown, and `clear` undoes the last feedback. Producer/remixer preferences are independent.
`digs_remove` excludes a selector without changing taste or cooldown. Criticism while developing
the app is not permission to save live feedback.

When the owner starts the prepared dig, call `digs_start(source=...)` and poll `runs_show`.
It updates ownership, imports exactly the included prepared sets and refreshes recommendations,
without repeating source searches or downloads. Skipped sets remain cached for later. If
assessment fails after import, retry `digs_start`; the saved import is reused.

`sync(prepare_only=true)` and `tracklists_fetch(prepare_only=true)` remain local planning tools
without source searches or judging. Plain `sync` retains collection/fetch/ranking behaviour;
use `digs_start` to consume a prepared selection. Explicit `sync(artists=[...], source=...)`
searches the supplied names in order without feeds or automatic reselection.

Long tasks start a run and return it at once: `sync` (collection, then tracklists), `collection_sync` (optional `collection` to sync just one), `tracklists_fetch` (optional `artists`, which searches people only, and `source` to fetch just one source), `tracklists_add` (`url`, or `text` of a DJ set's `Artist - Title` lines with a `title`), `model_train`, `model_eval` (`judge=false` for code-only signals) and `links_match` (optional `provider`; links the top of the queue to each provider). Poll `runs_show` until the status is `done`, `blocked` or `failed`, waiting about 30 seconds between polls; its `events` carry readable progress lines and `result` the outcome. Library runs share one lock; sign-ins and connection tests run independently per integration. Report a busy error rather than retrying in a loop. `tracklists_fetch` with `dry_run` returns whom it would search, and why, without starting a run.

Assessment runs reuse exact-input answers. Results include `spend` for new requests and tokens, with a configured cost estimate.

`status.setup` reports cache-only first-install guidance from the same integration health hints.
Use Settings → Connections for setup; do not test credentials or run a dig automatically.

If a run fails or `status` lists next steps, `integrations_list` shows each collection and the judge backend with any setup it still needs; pass those hints to the owner rather than guessing. A failed `collection_sync` names the collection it could not read; the others were still saved.

For an explicit connection configuration request, read `integrations_list` for editable `fields`,
then call `integrations_configure(kind, name, field, value)` for each requested field. It saves
configuration without running tasks or changing taste. Secret fields are write-only; direct the
owner to Settings → Connections to enter keys privately. Environment and mounted secrets stay
managed on the server. Download settings (downloader/importer) can be saved while library runs
continue; wait for an active library run before changing other connection settings.
For an explicit request to test access, call `integrations_check(kind, name)` and poll the returned
run with `runs_show`. This contacts the selected service; the judge sends one small, billable
test request. Importer checks create, read and remove a temporary file in the download location.
It does not sync, assess library tracks, or change taste.
`integrations_list` supplies local setup hints only; an empty hint list does not prove access.

`blocked` means a source served a challenge page; the result names it under `sources`, and the other sources still ran. Report the challenge; another attempt can run immediately. The owner can run `crate-digger sync --headed` at the Mac to solve a challenge. Integration logins are not available over MCP; the owner runs `crate-digger integrations login NAME` at the Mac.

## Artwork and embedded listening

Queue, track and reviewed reads expose stored link `artwork_url` and `embed_url`.
Credits, `dj_people` and `curator_people` carry `person_id`, `name` and provider `artwork`.
People reads include the same photos. Reads never call a provider. Sync
optionally enriches current recommendations, then people; `links_match` also refreshes legacy
artwork. The shared request budget can defer items, and optional failures preserve current recommendations. Report enrichment failures/deferred counts and login hints. Do not claim full playback
from a catalogue login: the web embed has its own Tidal browser sign-in and supports previews.

For missing images and provider biographies on specific tracks or people, `artwork_enrich(track_ids=[...])` starts a bounded run
for those tracks and their credited people/selectors. Use `person_ids=[...]` to enrich
standalone people, including Next on deck. Supply 1–200 IDs across both lists. Existing images stay;
saved misses and errors respect provider cooldowns. Poll `runs_show` for completion and
`artwork_show(track_ids=[...], person_ids=[...])` for stored images and profile links arriving
during the run. Recommendations and Next on deck start this work automatically for their
loaded tracks or selected people; ordinary reads stay cache-only.

## Factual outcomes

`outcomes_history(track_id=..., limit=..., offset=...)` shows discovery, first collection
observations, delivered/displayed recommendations, frozen successful-find bases and review
changes across equivalent IDs. Baselines, uncertain dates and ambiguous identity are explicit.
Ownership and collection adoption never imply a review or become learner labels. A successful
find's historical review or exact cached assessment remains even after ownership or a clear;
current review conflicts and superseded assessment inputs are reported separately.

`queue_list` records MCP delivery only, not owner display or listening. `outcomes_display` accepts a web client's
actual visibility receipt for its existing presentation; do not call it based on an MCP reply.
Delivery does not prove that Hermes recommended every item to the owner. Reads through
`runs_show` do not manufacture exposures. Never infer purchase causation from chronology.

`model_eval(judge=false)` adds descriptive, logical-recording outcome cohorts and explicit
reviewed/unknown denominators. Adoption rates use a mature 90-day window with collection
follow-up; null means insufficient observation, not failure. Review-based AUC and learned
weights remain authoritative. Ranking, exploration and repetition policy are unchanged.

## Judged search targets

`tracklists_fetch`/`sync` choose search targets locally from collection credits and positive
DJ preferences. Collection support plus one DJ adjustment orders picks; exploration, blocks,
individual search cooldowns remain. Owned remixes support their credited makers rather than
endorsing the original artist's selections. Fetched sets and predicted successes do not affect
ordering. Named artists preserve supplied order and bypass selection.

`tracklists_fetch(dry_run=true)` reads the local plan without judging, provider calls or writes.
Search selection has no model assessments or search-guidance setting. Decisions remains enabled
for song recommendations. Runs expose selected people separately from actual searches and finds.
Track ranking and review learning are independent of search selection.


Song assessment with immediate local feedback is always active.
For activity coverage, snapshot refresh rules or batching evaluation, read
`docs/evolving-taste.md`. Ordinary reads/reviews do not refresh snapshots or spend on judging.


### Personal genres

`genres_list` reads buckets, concepts, aliases, parents, source-only exclusions, policy and cached
coverage. `genres_set(resource, values)` edits bucket/policy/alias/parent/group/exclusion/merge;
`genres_remove` removes relationships or retires a bucket. Both recompute locally with no paid
calls. `genres_import(profile)` explicitly imports personal active_seed_buckets and
source_only_concepts; installs start empty. `tracks_genre(track_id, bucket_id)` overrides a
recording and its equivalents; null clears it.

`genres_enrich(track_ids?, limit=200, restart=False, force=False)` submits bounded provider/model
work. Without IDs it resumes a frozen recommendations manifest, in cached score order; restart creates
a new scope including later arrivals. `genres_recompute` runs local rules only. Poll `runs_show`.
Genres are display metadata, separate from taste assessments and ranking. Reads/reviews never
spend on genres. See `docs/track-genres.md` for exact routing, budgets and evidence thresholds.

Genre provider/model work requires the cached recommendation gate: usable assessment and a positive recommendation score. Below-threshold/unassessed or otherwise excluded recordings are skipped even with explicit IDs or force. Resumed genre passes recheck eligibility; existing tags are retained.


## Downloading liked tracks

Use `downloads_list(tab="on-deck")` for current liked tracks and saved acquisition status;
`tab="history"` reads previous jobs. Page with limit/offset. Reads never download, judge or
inspect completed files. Liking a track is taste feedback, not a download request.

For an explicit acquisition request, call `downloads_add(track_ids=[...], request_key="...")`
with exact track IDs and a stable unique request key. Reuse that key after an uncertain response.
Report per-track acceptance, existing jobs and unavailable matches. `again=true` is a deliberate
new acquisition, including for owned/completed tracks, and requires that intent from the owner.
It cannot duplicate active work. Missing or ambiguous saved matches require separate link repair.

Poll `downloads_show(job_id)` for the stored trace, allowing about 30 seconds between reads.
Downloads run independently of dig runs. Completion means verified audio imported to Beets with
Crate Digger's genre tags; it does not establish rekordbox ownership or current file presence.
Use `downloads_retry(job_id, request_key)` or `downloads_cancel(job_id, request_key)` only
on the owner's request. Retry reconciles retained checkpoints; cancellation preserves imported music.
A blocked job may need connection setup. These tools never start login or change deployment ownership.

## Owner authentication

MCP requires the instance API key in `Authorization: Bearer <key>`; browser cookies never
authorise MCP. The owner must finish container-side setup first. Key rotation in Settings →
Security invalidates the old key immediately, including existing streams. Ask the owner to
update the configured credential after rotation; never request their browser password. Owner
setup, recovery and account/key administration are deliberately unavailable through MCP.
