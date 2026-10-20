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
Confirm with the owner before changing preferences, traits or notes. Long tasks start a run and
return it at once: poll runs_show until it is done, blocked or failed. One run at a time.
Provider playlist changes and logins are not available here."""


def create_mcp(services: Services, runner: Runner) -> MCPServer:
    server = MCPServer("crate-digger", instructions=INSTRUCTIONS)

    @server.tool(annotations=READ)
    def status() -> dict[str, Any]:
        """Collection, candidate, set, review and model counts, recent runs and next steps."""
        return services.status()

    @server.tool(annotations=READ)
    def integrations_list() -> list[dict[str, Any]]:
        """Every collection, tracklist source, judge backend and provider: enabled, capabilities and
        setup hints."""
        return services.integrations_list()

    @server.tool(annotations=READ)
    def diagnostics_show() -> dict[str, Any]:
        """Read-only schema/integrity, identity, ownership, link-evidence and cache checks.
        Does not migrate, prune, call providers/judges or reproduce recommendations."""
        return services.diagnostics_show()

    @server.tool(annotations=READ)
    def queue_list(limit: int = 10, offset: int = 0) -> dict[str, Any]:
        """Page the current list ranked by relevance and freshness. Reads cached assessments only."""
        result = services.queue_list(max(1, min(limit, 50)), offline=True, offset=offset)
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
    def people_search(query: str, limit: int = 10) -> dict[str, Any]:
        """Explicitly search stored people and connected catalogues; writes no data or taste."""
        return services.people_search(query, limit)

    @server.tool(annotations=READ)
    def people_history(
        source: str | None = None, search: str = "", limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """Latest search per person: sets, frozen recommendations and current reviews. Cache-only."""
        return services.people_history(source, search, limit, offset)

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

    @server.tool(annotations=READ)
    def crates_list(
        kind: Literal["regular", "requested"] | None = None, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """Saved crates, newest first, with track counts and token-free review links."""
        return services.crates_list(kind, limit, offset)

    @server.tool(annotations=READ)
    def crates_show(crate_id: int) -> dict[str, Any]:
        """A saved crate's original track order, current verdicts and review link."""
        return services.delivered(services.crates_show(crate_id), "mcp", crate_id)

    @server.tool(annotations=WRITE)
    def crates_create(
        name: str | None = None,
        intent: str | None = None,
        selector: str | None = None,
        event: str | None = None,
        genre: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Start a run saving a crate from stored candidates. Filters match a selector, event
        or tracklist title, and set genre. Intent needs the judge. Poll runs_show; a successful
        result includes the review link. No match or failed intent saves no crate.
        """
        return runner.submit(
            "crates-create",
            {
                "name": name,
                "intent": intent,
                "selector": selector,
                "event": event,
                "genre": genre,
                "limit": limit,
            },
        )

    @server.tool(annotations=READ)
    def people_show(
        person_id: int, role: Literal["producer", "remixer", "dj"], limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """One role's evidence, recent tracklists and reviewed tracks, with paging."""
        return services.people_show(person_id, role, limit, offset)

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

    @server.tool(annotations=READ)
    def prefs_list(
        role: Literal["producer", "remixer", "dj"] | None = None,
    ) -> list[dict[str, Any]]:
        """Independent producer, remixer and DJ preferences."""
        return services.prefs_list(role)

    @server.tool(annotations=READ)
    def traits_list() -> list[dict[str, Any]]:
        """Owner-defined traits with weights and thresholds."""
        return services.traits_list()

    @server.tool(annotations=READ)
    def settings_list() -> dict[str, Any]:
        """Taste settings, including the owner's notes."""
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
    def tracks_review(
        track_id: int,
        verdict: Literal["up", "down", "dismiss", "clear"],
        crate_id: int | None = None,
    ) -> dict[str, Any]:
        """Record the owner's review of a track. The model retrains afterwards."""
        return services.tracks_review(track_id, verdict, crate_id)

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

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def traits_set(
        name: str,
        question: str,
        weight: float = 0.0,
        exclude_above: float | None = None,
        require_above: float | None = None,
    ) -> list[dict[str, Any]]:
        """Create or update a trait (weight -1 to 1). Requires owner confirmation."""
        return services.traits_set(
            name=name,
            question=question,
            weight=weight,
            exclude_above=exclude_above,
            require_above=require_above,
        )

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def traits_remove(name: str) -> list[dict[str, Any]]:
        """Remove a trait. Requires owner confirmation."""
        return services.traits_remove(name)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def settings_set(key: Literal["notes", "search_target_notes"], value: str) -> dict[str, Any]:
        """Replace taste notes or search guidance. Search guidance affects only selector
        assessments, not track ranking. Requires confirmation of the full replacement text."""
        return services.settings_set(key, value)

    @server.tool(annotations=WRITE)
    def sync(
        artists: list[str] | None = None, source: str | None = None, prepare_only: bool = False
    ) -> dict[str, Any]:
        """Start a run: collection sync, then tracklists fetch, updating the current ranking on
        successful completion. Explicit artists are searched in the supplied order,
        without automatic reselection or feeds. prepare_only updates the collection and assesses
        suggestions without searching sets; incompatible with artists. Poll runs_show for the outcome."""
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
        Automatic plans assess all eligible people in cached batches of up to 50 using stored
        raw taste/person facts. DJ adjustments act once; blocks, cooldowns and exploration remain.
        Missing/invalid answers or disabled/unavailable judging use the whole-source fallback.

        prepare_only assesses suggestions without searching sources; incompatible with artists.
        dry_run returns each source's plan and current cache coverage, plus followed feeds,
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

    @server.tool(annotations=WRITE)
    def model_train() -> dict[str, Any]:
        """Apply latest review examples and retrain; uncached assessments can spend API calls.
        Ordinary review writes retrain from the cache only."""
        return runner.submit("model-train", {})

    @server.tool(annotations=WRITE)
    def model_eval(judge: bool = True) -> dict[str, Any]:
        """Start a run of the evaluation gate (per-signal and leave-one-out AUC)."""
        return runner.submit("model-eval", {"judge": judge})

    @server.tool(annotations=WRITE)
    def links_match(provider: str | None = None, force: bool = False) -> dict[str, Any]:
        """Start a run linking the top of the queue to each enabled provider (or just one);
        playlists are untouched. force rechecks successful links and recent misses/errors.
        Failed lookups preserve old links; confirmed misses invalidate them. Partial results
        remain in the failed run."""
        return runner.submit("links-match", {"provider": provider, "force": force})

    @server.tool(annotations=WRITE)
    def links_backfill(
        provider: str, track_ids: list[int] | None = None, force: bool = False
    ) -> dict[str, Any]:
        """Start a refresh of missing media references for explicit tracks or the cached queue.
        Reads source pages with normal challenge/backoff handling, without paid judging or
        playlist changes. Poll runs_show; failures and blocked pages are reported.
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

    return server
