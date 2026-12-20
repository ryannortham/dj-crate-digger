# Download queue, live progress and Beets import

Implementation plan — 21 October 2026, updated 5 November 2026. Implementation is present
with acquisition disabled by default; deployment remains separate. The Tidal provider owns the shared account session; the app owns its Beets database. Legacy NAS services are not runtime dependencies.
This supersedes the earlier proposal for a separate acquisition service.

The app bundles Beets 2.14.1 and Streamrip at commit
`189acda489927719aa8591f6acdd7d67aecf929b` in an isolated environment. The acquisition lock
uses Pillow 13.0.0 through an explicit override of Streamrip's older constraint; the artwork API
and real import bridge have isolated compatibility tests. The old NAS Beets 2.9.0 is historical
deployment evidence, not the app's runtime pin. Managed import uses the Beets Library API directly
to preserve the selected recording and authoritative genre without rematching it. Destination
intent and item markers are committed before copying; legacy enrichment/plugins are not invoked.

Current validation: shared-session authentication was verified against the live Tidal account,
including catalogue metadata and an audio reference. The isolated audio smoke test passes through
queue, decoding, Beets import, final receipt and cleanup. The full backend and frontend unit suites
pass. Browser coverage includes the combined Downloads settings, the shared General controls and
all existing screens; exact run results are recorded in the task's check logs. On 5 November 2026,
a live single-track transfer of Pirapus — EVERYNITE completed using the existing Tidal session at
High AAC quality. Audio verification, authoritative Drum & Bass tagging, Beets import, final-file
verification and staging cleanup all passed; history recorded success and bulk eligibility was
suppressed. Container image smoke testing and deployed proxy SSE acceptance remain separate checks.

## Contents

- [Scope and user behaviour](#scope-and-user-behaviour)
- [Architecture](#architecture)
- [Persistent state and duplicate prevention](#persistent-state-and-duplicate-prevention)
- [Download execution and verification](#download-execution-and-verification)
- [Reliable Beets hand-off](#reliable-beets-hand-off)
- [SSE progress](#sse-progress)
- [Interfaces and UI](#interfaces-and-ui)
- [Deployment and migration](#deployment-and-migration)
- [Implementation sequence](#implementation-sequence)
- [Acceptance checks](#acceptance-checks)

## Scope and user behaviour

Build acquisition into Crate Digger's existing backend and container. The existing application
SQLite database owns job state and acquisition history. Start with explicitly selected Tidal
tracks using saved provider matches. No artist, album or playlist downloads in the first release.

- **Download** queues selected tracks. Liking, digging and navigating never initiate downloads.
- Default bulk lists exclude owned recordings and successful acquisitions. Show pending jobs as
  in progress; failures remain available for retry rather than becoming completed acquisitions.
- **Download again** deliberately creates a new acquisition, including for owned recordings.
  It bypasses historical suppression, but never duplicates an already active job.
- **Retry** continues a failed job from its last verified stage. It does not create a new acquisition.
- **Cancel** stops pending work safely; it does not delete previously imported library files.
- Completion means the requested audio was verified, imported and verified at its final library
  location. An accepted request, process exit code or missing staging file is not completion.
- Verification happens during the job only. After completion, moving, renaming or deleting files
  causes no checks, alerts, reopened jobs or automatic replacement downloads.
- Download history is independent of reviews and queue order. It never sets `tracks.owned`, alters
  taste, judges a track or writes rekordbox.

The durable record means **successfully acquired at that time**, not **currently present on disk**.

Downloads also appear in **Settings → Logs**. Each entry tracks retries and completion.
Expand a download to see the same saved progress as in Downloads. Reading logs never starts
or resumes a download through the dig Runner. Existing jobs receive activity entries on migration; pagination uses start time and run ID
so backfilled history stays in chronological order.

## Architecture

```mermaid
flowchart LR
    UI[Crate Digger browser] -->|Commands| API[Existing FastAPI backend]
    API -->|SSE| UI
    API --> DB[(Existing application SQLite)]
    Worker[Acquisition coordinator] <--> DB
    Worker --> Rip[Streamrip child processes]
    Rip --> Stage[Private per-job staging]
    Stage --> Verify[Audio verification]
    Verify --> Beets[One Beets import child]
    Beets --> Library[Music collection and Beets database]
    Beets -->|Import receipt| Worker
```

### Execution ownership

Start and stop the coordinator in FastAPI's lifespan. Run one coordinator per application
database, enforced by an OS lock held for its lifetime. Keep one Uvicorn worker initially;
refuse a second acquisition coordinator rather than allowing two independent queues.

Do not put acquisitions through `Runner` or its long-operation lock: downloading must coexist
with sync, matching and training. Use short SQLite transactions and WAL, already enabled by the
database. Network transfer, decoding and importing happen outside transactions and the API event
loop. Submission and identity repair coordinate through SQLite transactions and identity rechecks,
not the existing operation lock, which may already be held by a long-running dig.

Start with two download slots, one verification slot and one import slot. Limit streamrip's
internal connections as well, so total concurrency is bounded. A single track failure releases
its slot without stopping unrelated jobs. Authentication failure blocks that backend's pending
work with one clear connection status instead of repeatedly attempting the same broken login.

Child processes belong to the coordinator's process groups. Shutdown stops new claims, requests
graceful termination, waits a bounded interval and reaps children. On restart, recover unfinished
jobs before accepting them for another execution. Never recover or inspect completed jobs.

### Modules and integration rules

| Area | Proposed changes |
| --- | --- |
| `acquisition/` | Protocols, selection, state transitions, coordinator and recovery |
| `integrations/streamrip/` | Pinned downloader adapter and structured child-process bridge |
| `integrations/beets/` | Import adapter, receipt plugin/bridge and recovery operations |
| `db/downloads.py` | Jobs, request idempotency, history queries and retained events |
| `db/migrations.py` | Append migration; never edit earlier migrations |
| `app/services.py` | Shared `downloads_*` actions for all adapters |
| `interfaces/api/app.py` | Lifespan, download endpoints and authenticated SSE |
| `interfaces/cli/` and `interfaces/mcp/server.py` | Thin command/tool adapters |
| `ui/src/features/downloads.tsx` | Queue, historical acquisitions and per-track actions |
| `ui/src/lib/` | Download types, streaming client and cache updates |

Add two narrowly defined plugin kinds, `downloader` and `importer`, with one implementation each:
streamrip and Beets. Extend the registry, typed config, connection health/check handling and UI
kind mapping. Do not disguise either as a collection or catalogue provider; collections remain
read-only. Keep third-party imports under `integrations/` and extend Ruff's vendor restrictions.
Update `AGENTS.md` when this architecture is implemented.

Infrastructure config contains acquisition enablement, private staging path, concurrency and
bounded retry settings, plus `downloaders.streamrip` and `importers.beets` settings. New integrations
default disabled. Credentials stay in protected files; UI responses and progress never contain
tokens, signed media URLs or full external config. Existing connection settings remain intact.

## Persistent state and duplicate prevention

Keep state in the existing `crate_digger.db` on its persistent `/data` mount. No Redis, message
broker or second acquisition database is required.

### Records

- `download_jobs`: one acquisition intent, immutable job UUID and source selection, original
  track ID, identity evidence, provider/external ID, requested quality, normal/again mode,
  status/stage, revision, retry count/due time, errors, timestamps and verification/import receipts.
  A successful row is the authoritative acquisition history; a separate success table is unnecessary.
- `download_requests`: unique client request key, canonical request hash and saved per-track
  results. A repeated HTTP request returns the original result, including after completion;
  reusing its key with different arguments returns a conflict.
- `download_events`: increasing sequence, job/revision, event type, redacted payload and timestamp.
  Store meaningful state transitions atomically with the corresponding job update.
- A small legacy-history record set, only if needed during cutover, preserves imported historical
  provider IDs and their evidence without claiming they passed the new verification contract.

Use status `queued`, `running`, `blocked`, `failed`, `cancelled` or `succeeded`, separately from
stage `download`, `verify_download`, `import` or `verify_import`. Persist the last verified
checkpoint and retry history. Retry exhaustion is visible; do not loop indefinitely.

### Submission rules

In one short write transaction:

1. Validate supplied track IDs and resolve recording equivalence with `TrackIdentity`.
2. Require an unambiguous existing match on a supported enabled provider. Missing or conflicting
   matches return a per-track reason; do not search, guess the first result or silently substitute.
3. Return an existing active job for an equivalent recording or the same provider/external ID.
4. For normal requests, return an existing successful acquisition or an owned-track exclusion.
   For `again`, bypass these historical checks only.
5. Save jobs, request outcomes and initial events together, then wake the coordinator.

Use database constraints for active provider/external-ID uniqueness and the selected recording
key, plus transaction-level equivalence checks. Raw track IDs remain the durable references:
`TrackIdentity.representative` is derived and can change, so an old representative ID must not
be the sole deduplication key. Re-resolve equivalence before execution and during identity repair;
coalesce newly overlapping pending work and reconcile any already running equivalent jobs before
claiming another. Preserve history when identity groups merge or split.

Failed/cancelled jobs do not suppress future acquisition. The UI offers Retry for a failed job;
a deliberate new Download may create a fresh intent once no active job exists. A repeated request
key still returns the original job. `again` cannot bypass ambiguity or an active-job constraint.

## Download execution and verification

### Streamrip bridge

Run a pinned streamrip runtime as a child process for each exact provider track ID. Use a small
adapter inside `integrations/streamrip/` to emit structured progress and a final artifact manifest;
do not parse Rich terminal output as an API. Importing streamrip internals is confined to this
bridge and covered by compatibility tests against its pinned revision.

The stock CLI is still a useful diagnostic tool, but cannot be the completion contract: inspected
source can log item errors without failing the whole process. The bridge must identify the exact
output path, provider metadata/duration, actual codec/quality and download outcome. Capture bytes
only through an observable callback; never invent percentages from elapsed time or log messages.

Each job writes under a private job/attempt directory, outside the old Beets watch path. Preserve
provider identity in the job manifest, not just the filename. Partial files are never published for
import. Reject paths outside the job root and unexpected multiple audio outputs.

Crate Digger decides whether to acquire. Isolate or disable streamrip's download-ID suppression for
managed jobs so it cannot silently skip an authorised `again` or a retry whose earlier file is gone.
Do not clear the legacy shared database. Keep any child history per job, never shared across providers.

Downloads reuse the existing Tidal provider connection. The provider serialises session loading
and renewal across backend workers and atomically saves refreshed credentials. The coordinator
passes only the current access token and account ID to Streamrip through private stdin, outside
persisted jobs, requests, events and command arguments. Streamrip uses that access token without
its own OAuth login or refresh, and never writes an account configuration. Old Streamrip credential
paths are accepted but ignored. Output and database settings remain local to each invocation.

The bridge validates the provider track ID and positive, finite duration on the same catalogue
response that Streamrip parses. It translates Tidal's `HI_RES_LOSSLESS` catalogue label to the
pinned parser's `HI_RES` spelling and tolerates absent cover, copyright and ISRC tags. The
requested stream quality stays unchanged. A connection loss, timeout or HTTP 500, 502, 503 or
504 during a provider API read gets one further attempt after a second. Throttling, unavailable
tracks and malformed metadata do not trigger automatic retries. The worker maps known failure
codes to fixed messages and discards vendor exception text. Retry never repeats a committed import.

Pin the app's Streamrip revision and lyrics workaround independently of any legacy installation;
a reported `2.2.0` alone does not identify an older development build. Use isolated downloader and
importer environments in the image if their dependencies conflict with the app's lockfile.

### Verification checkpoint

Require a regular, non-empty audio file at the manifest path, inspect it with ffprobe, and decode
the complete audio stream with ffmpeg configured to report decoding failures. Compare decoded
duration against provider metadata using a documented codec-aware tolerance; reject previews,
truncation and unsupported/unverifiable output. Pin the initial duration tolerance after fixture
measurements, rather than accepting any decodable prefix as a complete song.

Persist size, duration, codec, sample rate/bit depth where relevant, checksum and provider identity
as the verified-download receipt. Record quality fallback honestly. A FLAC container does not make
a lossy source lossless. File validation proves integrity; the saved provider match establishes the
requested recording, including remix/version.

Use a narrow initial contract: absent trustworthy identity/duration evidence blocks completion.
After verification, close all writers and publish the verified checkpoint atomically. Cross-filesystem
copying uses a destination temporary file, verification and rename, not an assumed atomic move.

## Reliable Beets hand-off

### Recommended deployment

Run the Beets bridge as a child of Crate Digger in the same container. Its database lives under
the app's existing /data mount; optional naming configuration lives under /config/acquisition.
Mount only the chosen music destination at /music. The bundled runtime initialises its own database,
and the existing Tidal connection supplies download authentication. There is no
dependency on legacy Streamrip/Beets containers, their configurations, SSH or Docker socket access.

Reuse of an existing Beets database is optional and requires a separately reviewed migration and
backup. Any legacy reader of such a database must be upgraded to the same version before reopening it.

Before enabling imports, confirm exclusive write ownership of the selected music destination.
If other tools write to that same directory, stop them or coordinate them through the shared import
lock. A new app-owned destination needs no legacy-service cutover. Preserve old deployment state
only when deliberately migrating a shared library.

### Import contract

1. Persist the import intent before starting Beets. Pass the exact verified artifact and job UUID;
   never ask Beets to scan the entire incoming directory.
2. Import a singleton with noninteractive settings. Preserve existing naming and non-genre tagging
   preferences. Crate Digger's resolved personal genre is authoritative, as specified below.
   In particular use **copy**, with
   source deletion disabled, until Crate Digger commits successful completion.
3. Attach a namespaced job UUID and provider ID to the Beets item before its first database insertion.
   Use a small plugin/bridge and verify this ordering against the pinned version; setting a field only
   after insertion leaves an unidentifiable-record crash window.
4. Observe completed filesystem/tag operations and committed Beets state. Produce a structured receipt
   with job UUID, Beets item ID and final path. Callback delivery or a zero exit status alone is insufficient.
5. Query the committed Beets item by job UUID and verify its final path is inside the music root, outside
   staging, and contains valid complete audio with the expected identity and duration. Verify after all
   required tag-writing stages finish. Tag changes can change the file checksum; do not require byte
   equality with the pre-import file.
6. Commit `succeeded`, its receipt and completion event together in Crate Digger. Only then remove the
   job-owned staging copy. A failed staging cleanup does not undo a completed acquisition.

### Authoritative genre tags

Crate Digger's resolved personal genre is the source of truth for managed acquisitions, including
deliberate overrides and the existing recording-equivalence rules. Beets handles file import and
tag writing; it must not independently classify these tracks, choose a Discogs genre or replace the
resolved bucket with provider metadata. Do not run the legacy `enrich_genres.py` over managed imports.

Read the resolved assignment locally at the tagging stage, without provider or judge calls. Write
that bucket's display name to the Beets item's genre field and the audio file's genre tag. Preserve
the `YEAR / GENRE` comment convention when both values are available, using the same authoritative
genre. Record the applied bucket ID, label and assignment provenance in the import receipt so the
tagging decision is auditable. Verify the final tags and audio after all tag-writing stages finish.

If no genre is resolved, leave the genre unset and do not synthesise a genre-bearing comment or
fall back to Beets/Discogs classification. This does not fail an otherwise valid audio import.
Apply this policy only to the acquired item; do not retag the existing collection. Later bucket or
override changes do not silently rewrite completed files; retrospective retagging needs a separate
explicit action. These exports never feed back into ranking or change imported collection genres.

### Duplicate and deliberate repeat semantics

- Retrying the **same job** looks up its Beets job marker and resumes/reconciles that import; it must
  not create another library item or another completed file.
- A normal job encountering an existing item may accept it only with strong recording evidence and
  successful file verification. A title/artist duplicate message is not enough. Ambiguity retains the
  staged file and reports an actionable import failure.
- **Download again** must actually download and retain the new acquisition. Override Beets' duplicate
  skip for that job; retain both copies with collision-safe naming when an older file exists. Do not
  overwrite or remove existing library files. A stale older database entry does not veto a new copy.
- Replacement/upgrading in place is outside the first release; it needs a separate explicit policy.

### Crash recovery

There is no atomic transaction spanning application SQLite, Beets SQLite and audio files. Use the
durable job marker, retained source and receipts to reconcile these boundaries, not an exactly-once
claim based on process exit.

| Interruption | Recovery |
| --- | --- |
| Partial download | Stop/reap old writer; discard only its partial output and retry the transfer |
| File finished before checkpoint | Inspect this job's manifest/artifact, verify and adopt it if valid |
| Verified download, import not started | Reuse the verified artifact |
| Beets inserted an item before copying | Find its job marker; finish/reconcile that item using the retained source |
| Copy finished before Beets saved final path | Reconcile the job-owned destination intent/receipt; do not blindly import again |
| Beets finished before Crate Digger recorded success | Resolve the marked item, verify final file and commit success |
| Success committed before staging cleanup | Clean job-owned staging later; never repeat acquisition |
| User changes a completed file afterwards | Do nothing; Download again remains available |

The adapter spike must prove recovery around Beets' pre-copy item insertion and post-copy path save.
Persist destination intent before file manipulation and capture any collision-adjusted path before
copying; use a durable adapter journal if Beets' hooks alone cannot express that boundary. If recovery
is ambiguous, retain evidence and block that job instead of deleting files or creating duplicates.

Cancellation during import first terminates/reaps the child, then reconciles side effects. If import
already completed and verifies, report success; otherwise report cancellation with its retained
checkpoint. Never report clean cancellation while an unaccounted library write is still running.

## SSE progress

Backend implementation uses one durable queue-wide event sequence and per-job revisions. Commit
job changes and events atomically, then notify a shared condition to wake stream readers. Unlike
the existing per-run half-second polling, each connection waits for committed changes or its
heartbeat deadline. Register/read the notification generation before the snapshot to avoid lost
wakeups. Stream readers always drain SQLite, including after reconnect; notifications carry no
authoritative state. Persist trace stage timestamps and outcomes independently of retained events.
Keep subprocess execution outside request lifetimes and recover interrupted checkpoints before
claiming work. Test simultaneous jobs, restart, snapshot races, expired cursors, slow clients and
completion during connection setup. Package pinned Streamrip and Beets runtimes and ffmpeg inside
the application image; no external downloader service, SSH or Docker socket is required.

Expose `GET /api/downloads/events` on the existing FastAPI service. One stream per open application
page covers all jobs. Use streaming `fetch` with the existing `X-Crate-Digger-Web: 1` header and
same-origin session cookie; native `EventSource` cannot send that required header. Bearer clients
remain supported. Do not add credentials to URLs or loosen the current authentication checks.

Protocol:

- First connection receives a snapshot and cursor from one consistent database read. Register the
  wake subscription before reading, then drain committed events newer than that cursor so a concurrent
  transition cannot fall between the snapshot and subscription.
- Events carry `id`, type, job ID, job revision, timestamp and redacted state/progress. The React cache
  ignores stale/duplicate revisions. Terminal updates include enough data to update history immediately.
- Reconnect with `Last-Event-ID`; replay retained events in sequence, then continue live. If the cursor
  is expired or invalid after a database restore, send a fresh snapshot/reset instead of leaving a gap.
- Persist state/event before publishing an in-process wake signal. SQLite is authoritative; a notification
  only wakes readers. All job writes go through the coordinator-owned service, including CLI mutations.
- Throttle byte progress to at most one update per second per job, retaining the latest checkpoint.
  Stage boundaries and terminal outcomes are never coalesced away. Display a percentage only with a
  trustworthy total; otherwise show stage, received bytes when known, and elapsed time.
- Send heartbeat comments about every 15 seconds. Disable proxy response buffering/caching and test
  through the real Caddy route. Heartbeats keep the stream alive; they are not status polling.
- Bound slow-client buffers; disconnect and let replay/snapshot recover instead of blocking workers.
- On connection loss, show Reconnecting while preserving last known job state. Renew the browser
  session on 401 using the existing API flow, then reconnect with backoff. Do not resubmit jobs.

Retain a bounded replay window, initially the newest 10,000 events, pruning on writes. Keep job
summaries, acquisition receipts and request idempotency independently of event retention. SSE
requests use short read transactions, never one database transaction for an entire connection.

## Interfaces and UI

Use one action name at each layer; queue work remains separate from ordinary `runs`.

| CLI | Service / MCP | API |
| --- | --- | --- |
| `downloads add` | `downloads_add` | `POST /api/downloads` |
| `downloads list` | `downloads_list` | `GET /api/downloads` |
| `downloads show` | `downloads_show` | `GET /api/downloads/{id}` |
| `downloads retry` | `downloads_retry` | `POST /api/downloads/{id}/retry` |
| `downloads cancel` | `downloads_cancel` | `POST /api/downloads/{id}/cancel` |

`downloads add` accepts explicit ordered track IDs, a request key and an `again` flag. Results list
accepted jobs and per-track skipped/blocked reasons; do not turn a partially accepted batch into an
ambiguous error. Retry/cancel mutations also use idempotent request keys. Events retain canonical
action kinds such as `downloads-add`; do not register long-lived jobs with `Runner.KINDS`.

CLI mutations call the running backend, which invokes the same service methods as UI/MCP. If the
backend is unavailable, report blocked; do not start an unowned background worker or write queue
rows with no way to wake the coordinator. CLI reads can use read-only local state. MCP commands
enqueue only on explicit requests and cannot start login. Update the Hermes
skill when adding tools. All CLI commands retain `--json`, read/write/print help and exit conventions.

### Downloads navigation and selection

Add **Downloads** as a first-class destination in the left sidebar, alongside the existing library
destinations rather than under Settings. Preserve the collapsed-sidebar tooltip and mobile navigation
patterns. Show a small active-count badge while work is queued/running and an attention indicator
for blocked/failed jobs; completion clears the active count without removing history.

The Downloads destination has two tabs: **On Deck** and **History**. There is no Active or
Needs attention tab; queued/running work and actionable failures live in the progress sidebar.
Connections has one **Downloads** section with one enable toggle, named Streamrip quality
buttons and a **Download location** folder picker. Enabling downloads enables the configured
downloader and importer together, preserving their other settings. Disabling the feature retains
the internal connection configuration. The location is the final destination after tagging;
Beets configuration and database paths stay internal. Downloads is visible only when this toggle is on.
On Deck lists liked tracks with a saved Tidal match, artwork, artist, title, personal genre
and reviewed date. Filtering happens before pagination. Rows have no selection checkboxes,
status column or download action column. **Download loaded tracks (N)** queues all eligible
loaded tracks, up to 500 per submission. Liking alone never queues work.

The progress sidebar shows queued and running jobs, plus actionable failures/blocks, and remains
available from either tab. History retains terminal outcomes, with status filters. Each row shows
the track, stage and available actions.
Retry resumes a failed job; Cancel stops pending/active work; **Download again** deliberately queues
a new acquisition from history, including owned tracks. Normal bulk selection excludes acquired or
owned recordings; deliberate repeat selection is explicit and cannot duplicate an active job.

### Progress traces and toasts

Use the same shared Trace primitives, stage icons, expandable details, elapsed-time presentation,
motion and error-detail styling as New Dig. Adapt download state to that presentation; do not force
download jobs into dig run records. Selecting a job opens its trace in the desktop detail sidebar
and the existing mobile detail presentation. Initial stages are **Downloading**, **Checking audio**,
**Importing and tagging** and **Checking library file**. Waiting jobs show Queued. The tagging stage
uses the authoritative genre policy above, without a separate model-assessment stage.

Trace stages show real transfer bytes/percentages only when available, otherwise a spinner and
stage description. Completed stages show checks and duration; failed/blocked stages expand to show
the reason and Retry or connection-settings action. Completion requires verified final import.
Keep a completed trace collapsed by default and available from History.

Follow New Dig's toast behaviour: while Downloads is visible, show progress inline; elsewhere,
update one persistent aggregate progress toast rather than creating a toast for every track or byte
update. For example: "Downloading tracks · 3 of 8 complete · 2 downloading" with **View downloads**.
Dismissal hides the toast without cancelling jobs; the sidebar indicator remains. New submissions
can surface a fresh progress toast. Concurrent dig and download toasts use the shared toast stack.

On completion, update the observed progress toast to a short-lived success summary. For partial
failure or blocked work, show a persistent attention summary with **View downloads**, preserving
successful items. Avoid per-track notification storms and replaying completion toasts on reload.
When the stream disconnects, preserve the last known state and show "Reconnecting… Downloads
continue"; do not present a transport error as a failed acquisition. Reuse shared error toasts for
submission failures and avoid duplicate error notifications for the same event.

Create a dedicated download provider/hook and TanStack Query cache updates from SSE. Do not attach
downloads to the existing run polling controller or disable digging while downloads run. Preserve
review undo, optimistic reconciliation and playback. Connection errors must not look like failed jobs.
Persist client request keys until submission is reconciled, so a lost response or page reload cannot
silently produce a new repeat-download request.

## Deployment and migration

Observed on the NAS during investigation:

- `streamrip` uses `streamrip-web-gui:custom`, reports streamrip 2.2.0 and binds port 30060.
- Config and its download databases are in `/mnt/tank/Apps/Streamrip/Config`.
- Streamrip output and Beets input share `/mnt/tank/Downloads/Tidal`.
- Beets 2.9.0 uses `/mnt/tank/Apps/Beets/Config/beets.db`; its library is
  `/mnt/tank/Media/Music/Collection` mounted as `/music`.
- The Beets watcher waits 30 seconds, scans the whole input and moves files. It cannot serve as
  the new completion protocol. Streamrip's wrapper has process-local state and two Gunicorn workers.
- The legacy streamrip database had 49 recorded IDs. These are historical claims, not proof that
  49 files remain present or were verified by the proposed pipeline.

Container changes: install pinned isolated runtimes plus ffmpeg/ffprobe. Private staging and the
Beets database use /data; the existing provider session and optional naming config keep their configured locations.
Only the writable music destination needs an additional mount. Keep rekordbox read-only.
Run as UID/GID 568 and verify destination permissions before activation. No Docker socket mount.

Normal setup is self-contained:

1. Build the application image with its locked acquisition environment and ffmpeg/ffprobe.
2. Use the app's /config and /data mounts and choose its /music destination.
3. Enable the downloader/importer and acquisition settings, confirming exclusive import ownership
   of that destination. Beets starts with its own database and default naming; configuration is optional.
4. Connect Tidal through Settings → Connections, or keep the existing sign-in. Downloads reuse
   that provider session; there is no Streamrip sign-in or second credential file.
5. Validate the pipeline using disposable databases and generated audio. Live account authorisation,
   one chosen real acquisition and proxy SSE validation remain explicit activation checks.

Adopting old Beets data or historical download IDs is an optional migration, not a setup dependency.
For that separate operation, take SQLite-aware backups, reconcile provenance without claiming old
IDs are newly verified acquisitions, drain competing writers, and align any retained Beets reader's
version. Rollback must preserve new receipts and music additions rather than restoring a database
alone and orphaning imported files.

## Implementation sequence

| Phase | Deliverable | Exit criterion |
| --- | --- | --- |
| 1. Adapter proof | Pinned streamrip progress/artifact bridge and Beets marker/receipt prototype | Exact output identification, token concurrency and import crash windows demonstrated on isolated fixtures |
| 2. Durable queue | Append-only schema migration, repository, idempotency, identity checks and state machine | Duplicate races, retry, repeat and historical completion semantics pass tests |
| 3. Worker | Lifespan ownership, bounded stages, verified artifacts, process shutdown and recovery | Interruptions at each boundary recover without duplicate acquisition or false success |
| 4. Beets integration | Exclusive writer lock, copy-before-commit import, receipts and scoped enrichment | Post-copy/pre-receipt crash reconciles; intentional repeat retains a new copy |
| 5. Interfaces and SSE | Services, API, CLI/MCP commands, replay/reset stream and redaction | Auth, replay races, expired cursors, slow clients and session renewal verified |
| 6. UI | Per-track/bulk actions, queue/history and pushed progress | Reload/disconnection retains state; digging, reviewing and playback stay usable |
| 7. Packaging and cutover | Image/mounts, connection checks, docs, migration and rollback procedure | Isolated end-to-end passes; live activation remains explicit and reviewable |

Resolve the adapter proof before building UI around assumed progress or Beets receipts. Keep all
feature behaviour disabled until the queue, verification and recovery stages work end to end.

## Acceptance checks

- Concurrent submissions of the same track or equivalent recording create one active job. Replayed
  request keys return the same result; differing request bodies conflict without creating work.
- Successful history suppresses normal bulk download after review changes or reranking. Download
  again works for completed and owned tracks; it bypasses both streamrip and Beets historical skips.
- Two downloads overlap, with bounded connection use; only one import writes the library. A failed
  track does not stop another track, and downloads do not occupy the dig Runner lock.
- No-match, unavailable track, expired credentials, refused quality, disk-full, corrupt/truncated audio,
  stalled child and Beets failure all produce accurate non-success outcomes with bounded retries.
- Kill the process before/after every job checkpoint, Beets item insertion, copy, final-path save,
  receipt, success commit and cleanup. Recovery neither loses the verified source nor blindly repeats
  side effects. A cancelled import is reconciled before reporting its final state.
- SSE reconnect replays missed transitions; duplicate events are harmless. Snapshot/subscription races,
  retention resets, server restart, session expiry and reverse-proxy buffering have explicit tests.
- Closed browser, API timeout and failed event delivery never cancel or duplicate acquisition.
- Renaming, moving or deleting a completed file produces no job changes, alerts or filesystem scans.
- Existing provider matching, recording identity, review undo, collection ownership, run event retention
  and cache-only reads retain their invariants. No judge calls occur during acquisition.
- Managed imports write Crate Digger's resolved genre, including deliberate overrides, to Beets and
  file tags. Conflicting provider/Discogs genres cannot overwrite it. An unresolved genre stays unset;
  the legacy genre enrichment script is not invoked and existing collection files are not retagged.
- Tests use fakes and generated fixture audio, not real service credentials or live music. Include a
  small real Beets integration suite on a disposable library and pinned bridge contract checks.

For implementation changes, follow [focused verification](verification.md), rebuilding tracked web
assets once when needed. Add focused Python/React/browser tests alongside their feature slices and a container smoke
test for installed binaries, non-root mounts and restart handling. Do not format unrelated work when
preparing this documentation-only plan.

## Evidence and references

- Current repository: `app/runner.py`, `interfaces/api/app.py`, `db/identity.py`, `db/__init__.py`,
  `ui/src/lib/api.ts`, `ui/src/features/runs.tsx`, `Dockerfile` and `compose.yaml`.
- Read-only NAS inspection: running container configuration, streamrip bridge source, Beets 2.9.0
  importer `tasks.py`/`stages.py`, watcher script and sanitised configuration summaries.
- [Streamrip CLI and manifest support](https://github.com/nathom/streamrip/blob/v2.2.0/streamrip/rip/cli.py).
- [Streamrip execution and error handling](https://github.com/nathom/streamrip/blob/v2.2.0/streamrip/rip/main.py).
- [Beets importer settings](https://beets.readthedocs.io/en/v2.9.0/reference/config.html).
- [Beets plugin event reference](https://beets.readthedocs.io/en/v2.14.1/dev/plugins/events.html).
  Use the installed/pinned implementation to establish transaction ordering; newer event documentation
  is supporting context, not evidence that a callback alone guarantees durable completion.
