# Download queue, live progress and Beets import

Implementation plan — 21 October 2026. Proposed work; no download behaviour or NAS deployment
has changed. This supersedes the earlier proposal for a separate acquisition service.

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
  taste, judges a track, writes rekordbox or changes a provider playlist.

The durable record means **successfully acquired at that time**, not **currently present on disk**.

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

Reuse the saved streamrip login through a controlled configuration copy. Prove that concurrent jobs
cannot race token refresh or overwrite credentials: serialise refresh/config writes, and keep output
folder/database overrides local to each invocation. Do not assume the existing `tidalapi` session
is compatible. Keep subprocess credentials out of argv and emitted events.

Pin the NAS build's exact streamrip revision and the narrow lyrics-error workaround after testing;
the reported `2.2.0` alone does not identify its development revision. Use isolated downloader and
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

Run the Beets import CLI/bridge as a child of Crate Digger in the same container, with the existing
Beets database and music library mounted at consistent paths. This removes the need for Docker socket
access, SSH execution or another job API. The existing Beets web container can remain a reader.

At cutover, stop the old Beets watcher and coordinate all writers to that library through one shared
import lock. A lock used by Crate Digger alone does not stop a legacy watcher or manual import. Do not
enable acquisitions until exclusive managed import ownership is established; document how occasional
manual maintenance acquires the same lock. Preserve the old stack/config for rollback.

### Import contract

1. Persist the import intent before starting Beets. Pass the exact verified artifact and job UUID;
   never ask Beets to scan the entire incoming directory.
2. Import a singleton with noninteractive settings. Preserve existing naming, tagging and genre
   preferences, overriding only the job-specific safety requirements. In particular use **copy**, with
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

Current genre enrichment runs after imports across the library. For this pipeline, scope enrichment
to the imported item and preserve its rules. Optional remote metadata enrichment failure should be
reported separately, without downloading again or claiming the audio import failed. If enrichment
writes the audio file, perform the final verification afterwards.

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
enqueue only on explicit requests and cannot start login or playlist changes. Update the Hermes
skill when adding tools. All CLI commands retain `--json`, read/write/print help and exit conventions.

UI work uses the current React/Vite tree, not the retired ES modules. Add Download to track actions,
selection-based bulk download and a Downloads view with Active, Needs attention and History filters.
Show stage, real progress, actionable errors, Retry/Cancel and Download again on historical tracks.
Expose an Include previously downloaded bulk option without changing recommendation ranking.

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

Container changes: install pinned isolated runtimes plus ffmpeg/ffprobe; mount private acquisition
staging, protected streamrip config, Beets config/database and the writable music collection. Keep
`/music` identical in both containers so Beets' existing absolute paths remain valid. Keep rekordbox
read-only. Run as UID/GID 568 and verify permissions before worker activation. No Docker socket mount.

Cutover is a separate deployment step after implementation passes isolated tests:

1. Back up both databases with SQLite-aware backups, configuration and current deployment definitions.
2. Test the complete pipeline with disposable application/Beets databases, copied settings and fixture
   audio in temporary staging/library roots. Never test crash recovery against the live collection.
3. Record the exact downloader revision, Beets/plugin dependencies, enrichment configuration and
   required lyrics fix. Pin reproducibly instead of rebuilding from a moving `dev` or `latest` tag.
4. Drain old downloads/imports. Stop the old watcher and retire the old web downloader as a writer.
   Keep files and history intact; retaining the Beets web reader does not require its watcher.
5. Import historical download IDs with provenance. Corroborate existing Beets entries once where
   possible; unresolved IDs remain labelled historical/unverified, without alerts or automatic downloads.
   They may suppress normal bulk requests as historical evidence, but must not be represented as newly
   verified success. Download again bypasses that history. Do not infer providers from colliding bare
   numeric IDs without evidence.
6. Enable the integrated worker, exercise one explicitly chosen real acquisition and one deliberate
   repeat, then confirm restart recovery and Caddy SSE delivery. Live downloads are a later activation
   action, not part of preparing this plan.
7. Rollback disables/drains the coordinator before restoring the old watcher. Preserve new receipts
   and library additions; reverting a database alone must not orphan or undo imported music silently.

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
  and cache-only reads retain their invariants. No judge or playlist calls occur during acquisition.
- Tests use fakes and generated fixture audio, not real service credentials or live music. Include a
  small real Beets integration suite on a disposable library and pinned bridge contract checks.

For implementation changes, run `make format`, `make lint` and `make test`, rebuilding tracked web
assets. Add focused Python/React/browser tests alongside their feature slices and a container smoke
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
