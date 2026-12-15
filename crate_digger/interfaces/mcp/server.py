"""MCP tools for Hermes over streamable HTTP. Thin wrappers over Services, named like the CLI."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from crate_digger.app.runner import Runner
from crate_digger.app.services import Services

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
IDEMPOTENT_WRITE = WRITE.model_copy(update={"idempotent_hint": True})
QUEUE_FIELDS = ("rank", "track_id", "artist", "title", "score", "exploration", "links", "facts")

INSTRUCTIONS = """Crate Digger ranks tracks DJs play that the owner does not own yet.
Read the queue, show a track's breakdown before recommending it, and record the owner's reviews.
Confirm with the owner before changing preferences. Long tasks start a run and
return it at once: poll runs_show until it is done, blocked or failed. One run at a time.
Integration logins are not available here."""


def create_mcp(services: Services, runner: Runner) -> MCPServer:
    server = MCPServer("crate-digger", instructions=INSTRUCTIONS)

    _register_status(server, services, runner)
    _register_queue(server, services)
    _register_names(server, services)
    _register_genres(server, services, runner)
    _register_people(server, services)
    _register_digs(server, services, runner)
    _register_feeds(server, services)
    _register_taste(server, services)
    _register_settings(server, services, runner)
    _register_discovery(server, services, runner)
    _register_assessments(server, services, runner)
    _register_providers(server, services, runner)
    _register_downloads(server, services)

    return server


def _register_status(server: MCPServer, services: Services, runner: Runner) -> None:
    @server.tool(annotations=READ)
    def status() -> dict[str, Any]:
        """Collection, candidate, set, review and model counts, recent runs and next steps."""
        return services.status()

    @server.tool(annotations=READ)
    def integrations_list() -> list[dict[str, Any]]:
        """Every collection, tracklist source, judge backend and provider: enabled, capabilities and
        setup hints."""
        return services.integrations_list()

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def integrations_configure(kind: str, name: str, field: str, value: Any) -> dict[str, Any]:
        """Save one explicitly requested connection field from integrations_list. Applies to future
        tasks without syncing or assessing tracks. Credentials are write-only.
        """
        from crate_digger.app import connections

        if connections.is_path_field(services.config, kind, name, field):
            raise ValueError("Server path settings can only be changed from the browser or CLI.")
        return services.integrations_configure(kind, name, field, value)

    @server.tool(annotations=WRITE)
    def integrations_check(kind: str, name: str) -> dict[str, Any]:
        """Explicitly test saved connection settings. Starts a run; poll runs_show.
        May contact the service; the judge sends one small billed test request.
        Importer checks create, read and remove a temporary destination file.
        Does not sync collections, record reviews or assess tracks.
        """
        return runner.submit("integrations-check", {"kind": kind, "name": name})

    @server.tool(annotations=READ)
    def diagnostics_show() -> dict[str, Any]:
        """Read-only schema/integrity, identity, ownership, link-evidence and cache checks.
        Does not migrate, prune, call providers/judges or reproduce recommendations."""
        return services.diagnostics_show()


def _register_queue(server: MCPServer, services: Services) -> None:
    @server.tool(annotations=READ)
    def queue_list(limit: int = 10, offset: int = 0, genre_id: int | None = None) -> dict[str, Any]:
        """Page cached recommendations. Optional genre_id filters approved tags; 0 is untagged."""
        result = services.queue_list(
            max(1, min(limit, 50)), offline=True, offset=offset, genre_id=genre_id
        )
        result["items"] = [{key: item[key] for key in QUEUE_FIELDS} for item in result["items"]]
        return services.delivered(result, "mcp")

    @server.tool(annotations=READ)
    def outcomes_history(
        track_id: int | None = None, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """Factual discovery, collection, successful-find, delivery/display and review chronology.
        Tool delivery is observable; owner display, listening and purchase causation are unknown.
        """
        return services.outcomes_history(track_id, limit, offset)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def outcomes_display(presentation_id: str, track_ids: list[int]) -> dict[str, Any]:
        """Record a web client's observed visibility receipt. Only for an existing web
        presentation: never infer owner display or listening from an MCP tool response.
        """
        return services.outcomes_display(presentation_id, track_ids)

    @server.tool(annotations=READ)
    def tracks_show(track_id: int) -> dict[str, Any]:
        """Score contributions (they sum to the score) and the facts behind one track."""
        return services.tracks_show(track_id)

    @server.tool(annotations=READ)
    def tracks_reviewed(
        verdict: Literal["up", "down", "dismiss"] | None = None, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """Newest-first reviewed tracks and their facts, optionally filtered by verdict."""
        return services.tracks_reviewed(verdict, limit, offset)

    @server.tool(annotations=READ)
    def tracks_history(
        track_id: int | None = None,
        month: str | None = None,
        verdict: Literal["up", "down", "dismiss", "clear"] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Every verdict and clear, optionally filtered by track, YYYY-MM month and verdict."""
        return services.tracks_history(track_id, month, verdict, limit, offset)

    @server.tool(annotations=WRITE)
    def tracks_review(
        track_id: int,
        verdict: Literal["up", "down", "dismiss", "clear"],
    ) -> dict[str, Any]:
        """Record the owner's review and update local ranking without paid API calls."""
        return services.tracks_review(track_id, verdict)


def _register_names(server: MCPServer, services: Services) -> None:
    @server.tool(annotations=READ)
    def names_list() -> dict[str, Any]:
        """List protected complete artist names and explicit merged variants. No network calls."""
        return services.names_list()

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def names_set(
        name: str, variants: list[str] | None = None, dry_run: bool = True
    ) -> dict[str, Any]:
        """Preview corrected artist credits and conflicts; dry_run=False saves atomically with
        a database backup. Variants are explicit full-name aliases, never component artists.
        Keeps raw names, reviews and frozen assessments; never judges or fetches.
        """
        return services.names_set(name, variants, dry_run)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def names_remove(name: str, dry_run: bool = True, variant: str | None = None) -> dict[str, Any]:
        """Preview/remove a name rule, or one variant, with a backup. Rebuilds raw credits;
        combined settings and history stay with the main name. Never judges or fetches.
        """
        return services.names_remove(name, dry_run, variant)


def _register_people(server: MCPServer, services: Services) -> None:
    @server.tool(annotations=WRITE)
    def people_add(
        name: str,
        provider: str | None = None,
        external_id: str | None = None,
        artwork_url: str | None = None,
    ) -> dict[str, Any]:
        """Save an artist profile and optional provider identity. No taste changes or dig."""
        return services.people_add(name, provider, external_id, artwork_url)

    @server.tool(annotations=READ)
    def people_list(
        role: Literal["producer", "remixer", "dj"] | None = None,
        preference: str | None = None,
        search: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Known people by independent role, ordered by factual evidence, with paging."""
        return services.people_list(role, preference, search, limit, offset)

    @server.tool(annotations=READ)
    def people_search(query: str, limit: int = 10, catalogue: bool = True) -> dict[str, Any]:
        """Search stored people by selector trust, then optional catalogues; writes nothing."""
        return services.people_search(query, limit, catalogue)

    @server.tool(annotations=READ)
    def people_history(
        source: str | None = None, search: str = "", limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """Latest completed dig per person: sets, frozen recommendations and current reviews. Cache-only."""
        return services.people_history(source, search, limit, offset)

    @server.tool(annotations=READ)
    def people_show(
        person_id: int, role: Literal["producer", "remixer", "dj"], limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """One role's evidence, recent tracklists and reviewed tracks, with paging."""
        return services.people_show(person_id, role, limit, offset)


def _register_digs(server: MCPServer, services: Services, runner: Runner) -> None:
    @server.tool(annotations=READ)
    def digs_show(source: str | None = None) -> dict[str, Any]:
        """Read the persistent pending dig and prepared sets, without network calls."""
        return services.digs_show(source)

    @server.tool(annotations=WRITE)
    def digs_prepare(source: str | None = None, refresh: bool = False) -> dict[str, Any]:
        """Queue sets and artist images without importing or judging. Poll digs_show while pending.
        Uses local selection, source cooldowns, cached images and a 24-hour search cache;
        refresh rechecks source discovery.
        """
        result = services.digs_prepare(source, refresh, enqueue_only=True)
        runner.wake_digs()
        return result

    @server.tool(annotations=WRITE)
    def digs_add(name: str, source: str | None = None, refresh: bool = False) -> dict[str, Any]:
        """Add a manual selector immediately and prepare their sets in the background.
        Overrides their automatic cooldown, reuses fresh searches. Poll digs_show for results.
        """
        result = services.digs_add(name, source, refresh)
        runner.wake_digs()
        return result

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def digs_remove(person_id: int, source: str | None = None) -> dict[str, Any]:
        """Remove a pending selector without changing preferences or cooldowns."""
        return services.digs_remove(person_id, source)

    @server.tool(annotations=WRITE)
    def digs_review(
        person_id: int,
        verdict: Literal["up", "down", "dismiss", "clear"],
        source: str | None = None,
    ) -> dict[str, Any]:
        """Explicit selector feedback: up/down changes DJ priority; dismiss sets a cooldown.
        Down/dismiss excludes their sets. Clear restores previous feedback. Requires owner intent.
        """
        result = services.digs_review(person_id, verdict, source)
        runner.wake_digs()
        return result

    @server.tool(annotations=WRITE)
    def digs_start(source: str | None = None) -> dict[str, Any]:
        """Start a run importing exactly the included prepared sets, then assess tracks.
        Syncs ownership without repeating source searches/downloads. Poll runs_show.
        """
        return runner.submit("digs-start", {"source": source})


def _register_feeds(server: MCPServer, services: Services) -> None:
    @server.tool(annotations=READ)
    def tracklists_list(limit: int = 20) -> list[dict[str, Any]]:
        """Stored tracklists (sets, charts, playlists), newest first, with track and owned counts."""
        return services.tracklists_list(max(1, min(limit, 100)))

    @server.tool(annotations=READ)
    def feeds_list(source: str | None = None, available: bool = False) -> dict[str, Any]:
        """Feeds the owner follows (charts and playlists read by tracklists_fetch); with
        available, also every feed the enabled sources offer."""
        return services.feeds_list(source, available)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def feeds_follow(source: str, feed: str) -> dict[str, Any]:
        """Follow a feed from feeds_list(available=true). Requires owner confirmation."""
        return services.feeds_follow(source, feed)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def feeds_unfollow(source: str, feed: str) -> dict[str, Any]:
        """Stop following a feed. Requires owner confirmation."""
        return services.feeds_unfollow(source, feed)


def _register_taste(server: MCPServer, services: Services) -> None:
    @server.tool(annotations=READ)
    def affinities_show(person_id: int, operation_id: str | None = None) -> dict[str, Any]:
        """Read role values, frozen collection aggregates and provenance; no judge calls."""
        return services.affinities_show(person_id, operation_id)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def affinities_set(
        person_id: int, role: Literal["producer", "selector"], adjustment: float
    ) -> dict[str, Any]:
        """Save an offset from automatic affinity in [-2,2]; zero restores automatic. No judge calls."""
        return services.affinities_set(person_id, role, adjustment)

    @server.tool(annotations=WRITE)
    def affinities_step(
        person_id: int,
        role: Literal["producer", "selector"],
        direction: Literal[-1, 1],
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Atomically step one role by ±0.1, clamped to [-1,1]. Reuse operation_id on retry.

        Song mode reranks locally. Artist-only mode waits for explicit assessment refresh.
        Reads, reviews, undo and these controls never make judge calls.
        """
        return services.affinities_step(person_id, role, direction, operation_id)

    @server.tool(annotations=READ)
    def prefs_list(
        role: Literal["producer", "remixer", "dj"] | None = None,
    ) -> list[dict[str, Any]]:
        """Independent producer, remixer and DJ preferences."""
        return services.prefs_list(role)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def prefs_set(
        name: str,
        role: Literal["producer", "remixer", "dj"],
        preference: Literal["block", "less", "more", "favourite"],
    ) -> list[dict[str, Any]]:
        """Set a producer, remixer or DJ preference. Requires owner confirmation."""
        return services.prefs_set(name, role, preference)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def prefs_remove(name: str, role: Literal["producer", "remixer", "dj"]) -> list[dict[str, Any]]:
        """Remove a producer, remixer or DJ preference. Requires owner confirmation."""
        return services.prefs_remove(name, role)


def _register_settings(server: MCPServer, services: Services, runner: Runner) -> None:
    @server.tool(annotations=READ)
    def settings_list() -> dict[str, Any]:
        """Numeric and structured taste settings."""
        return services.settings_list()

    @server.tool(annotations=READ)
    def runs_list(limit: int = 10) -> list[dict[str, Any]]:
        """Recent runs, newest first."""
        return services.runs_list(max(1, min(limit, 50)))

    @server.tool(annotations=READ)
    def runs_show(run_id: int) -> dict[str, Any]:
        """A run's status (running, done, blocked or failed), progress events and result."""
        return runner.show(run_id)

    @server.tool(annotations=WRITE)
    def runs_cancel(run_id: int) -> dict[str, Any]:
        """Cancel a sign-in awaiting approval. Other run kinds cannot be cancelled.

        Preserves existing sessions. Poll runs_show until result.cancelled is true;
        a sign-in whose session is already saved completes normally.
        """
        return services.runs_cancel(run_id)


def _register_discovery(server: MCPServer, services: Services, runner: Runner) -> None:
    @server.tool(annotations=READ)
    def collection_hosts_list() -> dict[str, Any]:
        """Read stored native collection host status and instance IDs, without network requests or secrets.
        Pairing and connection management require the owner's browser session in Connections."""
        return services.collection_hosts_list()

    @server.tool(annotations=WRITE)
    def sync(
        artists: list[str] | None = None, source: str | None = None, prepare_only: bool = False
    ) -> dict[str, Any]:
        """Start a run: collection sync, then tracklists fetch, updating the current ranking on
        successful completion. Explicit artists are searched in the supplied order,
        without automatic reselection or feeds. prepare_only updates the collection and prepares
        a local search plan without searching sets; incompatible with artists. Poll runs_show for the outcome."""
        return runner.submit(
            "sync", {"artists": artists, "source": source, "prepare_only": prepare_only}
        )

    @server.tool(annotations=WRITE)
    def collection_sync(collection: str | None = None) -> dict[str, Any]:
        """Start a run marking owned tracks from every enabled collection, or just this one."""
        return runner.submit("collection-sync", {"collection": collection})

    @server.tool(annotations=WRITE)
    def tracklists_fetch(
        artists: list[str] | None = None,
        source: str | None = None,
        dry_run: bool = False,
        prepare_only: bool = False,
    ) -> dict[str, Any]:
        """Start a run fetching new tracklists from each enabled source (or only `source`):
        the people in its plan (or these artists), then the followed feeds that are due.
        Plans use collection support and explicit DJ preferences locally.
        Blocks, cooldowns and collection exploration remain. No judge is used.

        prepare_only prepares a local plan without searching sources; incompatible with artists.
        dry_run returns each source's local plan, plus followed feeds,
        without judging, provider calls, cache writes or a run. Explicit artists bypass selection.
        """
        if dry_run:
            return services.tracklists_fetch(
                artists, source, dry_run=True, prepare_only=prepare_only
            )
        return runner.submit(
            "tracklists-fetch", {"artists": artists, "source": source, "prepare_only": prepare_only}
        )

    @server.tool(annotations=WRITE)
    def tracklists_add(
        url: str | None = None, text: str | None = None, title: str | None = None
    ) -> dict[str, Any]:
        """Start a run adding one tracklist from a URL on an enabled source, or a DJ set's
        'Artist - Title' lines."""
        return runner.submit("tracklists-add", {"url": url, "text": text, "title": title})


def _register_assessments(server: MCPServer, services: Services, runner: Runner) -> None:
    @server.tool(annotations=READ)
    def assessments_show() -> dict[str, Any]:
        """Read cached assessment readiness; no judging, fetching or writes."""
        return services.assessments_show()

    @server.tool(annotations=WRITE)
    def assessments_retry() -> dict[str, Any]:
        """Retry missing current track assessments, reusing valid answers and frozen taste.
        Can spend API calls; does not sync collections, fetch sets or retrain the model."""
        return runner.submit("assessments-retry", {})

    @server.tool(annotations=WRITE)
    def model_train() -> dict[str, Any]:
        """Apply latest review examples and retrain; uncached assessments can spend API calls.
        Ordinary review writes update local ranking without paid API calls."""
        return runner.submit("model-train", {})

    @server.tool(annotations=WRITE)
    def model_eval(judge: bool = True) -> dict[str, Any]:
        """Start a run of the evaluation gate (per-signal and leave-one-out AUC)."""
        return runner.submit("model-eval", {"judge": judge})


def _register_providers(server: MCPServer, services: Services, runner: Runner) -> None:
    @server.tool(annotations=READ)
    def artwork_show(
        track_ids: list[int] | None = None, person_ids: list[int] | None = None
    ) -> dict[str, Any]:
        """Read stored covers and portraits for 1–200 track or person IDs; no network or judging."""
        return services.artwork_show(track_ids, person_ids)

    @server.tool(annotations=WRITE)
    def artwork_enrich(
        track_ids: list[int] | None = None, person_ids: list[int] | None = None
    ) -> dict[str, Any]:
        """Start a bounded run filling images and cached biographies for 1–200 track or person IDs.
        Respects saved miss/error cooldowns. Poll runs_show and artwork_show for arrivals.
        """
        return runner.submit("artwork-enrich", {"track_ids": track_ids, "person_ids": person_ids})

    @server.tool(annotations=WRITE)
    def links_match(
        provider: str | None = None,
        force: bool = False,
        track_ids: list[int] | None = None,
        missing_only: bool = False,
    ) -> dict[str, Any]:
        """Start a run linking the top of the queue to each enabled provider (or just one).
        force rechecks successful links and recent misses/errors.
        track_ids selects 1–200 explicit tracks instead of queue/history selection.
        missing_only preserves existing matches, including equivalent recordings, even with force.
        Failed lookups preserve old links; confirmed misses invalidate them. Partial results
        remain in the failed run."""
        return runner.submit(
            "links-match",
            {
                "provider": provider,
                "force": force,
                "track_ids": track_ids,
                "missing_only": missing_only,
            },
        )

    @server.tool(annotations=WRITE)
    def links_backfill(
        provider: str, track_ids: list[int] | None = None, force: bool = False
    ) -> dict[str, Any]:
        """Start a refresh of missing media references for explicit tracks or the cached queue.
        Reads source pages without paid judging. A challenge stops this attempt; retries can run immediately.
        Poll runs_show; failures and blocked pages are reported.
        """
        return runner.submit(
            "links-backfill", {"provider": provider, "track_ids": track_ids, "force": force}
        )

    @server.tool(annotations=WRITE)
    def identity_repair(dry_run: bool = True) -> dict[str, Any]:
        """Preview identity/credit repairs and conflicts without writes or network. With
        dry_run=false start a backed-up repair run; poll runs_show. Preserves historical IDs.
        """
        if dry_run:
            return services.identity_repair(dry_run=True)
        return runner.submit("identity-repair", {"dry_run": False})


def _register_genres(server: MCPServer, services: Services, runner: Runner) -> None:
    @server.tool(annotations=READ)
    def genres_list() -> dict[str, Any]:
        """Read personal buckets, concepts, aliases, source-only exclusions and cached coverage."""
        return services.genres_list()

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def genres_set(resource: str, values: dict) -> dict[str, Any]:
        """Create/update bucket, policy, alias, parent, group, exclusion or merge. Local recompute only."""
        return services.genres_set(resource, values)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def genres_remove(resource: str, values: dict) -> dict[str, Any]:
        """Remove a genre relationship/exclusion or retire a bucket. No network calls."""
        return services.genres_remove(resource, values)

    @server.tool(annotations=WRITE)
    def genres_import(profile: dict) -> dict[str, Any]:
        """Explicitly import personal active_seed_buckets and source_only_concepts. No network calls."""
        return services.genres_import(profile)

    @server.tool(annotations=WRITE)
    def genres_enrich(
        track_ids: list[int] | None = None,
        limit: int = 200,
        restart: bool = False,
        force: bool = False,
    ) -> dict[str, Any]:
        """Start bounded provider/model genre enrichment. No IDs resumes a frozen recommendations manifest.
        Only current recommendations qualify, even with explicit IDs or force. Defaults to 200
        recordings; provider and model budgets still apply. Poll runs_show.
        """
        return runner.submit(
            "genres-enrich", dict(track_ids=track_ids, limit=limit, restart=restart, force=force)
        )

    @server.tool(annotations=WRITE)
    def genres_recompute() -> dict[str, Any]:
        """Recompute deterministic genre assignments from cached facts only. No paid calls."""
        return runner.submit("genres-recompute", {})

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def tracks_genre(track_id: int, bucket_id: int | None = None) -> dict[str, Any]:
        """Set a personal recording genre override; null clears it. Applies to equivalent recordings."""
        return services.tracks_genre(track_id, bucket_id)


def _register_downloads(server: MCPServer, services: Services) -> None:
    @server.tool(annotations=READ)
    def downloads_list(
        tab: str = "on-deck", limit: int = 50, offset: int = 0, search: str = ""
    ) -> dict:
        """Read liked On Deck tracks or acquisition History; no downloads, judging or file checks."""
        return services.downloads_list(tab, limit, offset, search)

    @server.tool(annotations=READ)
    def downloads_show(job_id: str) -> dict:
        """Read a stored download trace and receipts without checking completed files."""
        return services.downloads_show(job_id)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def downloads_add(track_ids: list[int], request_key: str, again: bool = False) -> dict:
        """Explicitly queue exact saved matches for download and Beets import. Requires owner request.
        Liking never queues files. Reuse request_key after a lost response; again deliberately
        creates a new acquisition but cannot duplicate active work. No login or judging.
        """
        return services.downloads_add(track_ids, request_key, again)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def downloads_retry(job_id: str, request_key: str) -> dict:
        """Explicitly retry a failed/blocked job from retained checkpoints, without duplicate import."""
        return services.downloads_retry(job_id, request_key)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def downloads_cancel(job_id: str, request_key: str) -> dict:
        """Cancel queued/running acquisition without deleting imported music."""
        return services.downloads_cancel(job_id, request_key)
