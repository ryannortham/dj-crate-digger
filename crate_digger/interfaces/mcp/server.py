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
    def queue_list(limit: int = 10, intent: str | None = None) -> dict[str, Any]:
        """Ranked review queue. intent re-scores every candidate for this request only."""
        result = services.queue_list(max(1, min(limit, 50)), intent)
        result["items"] = [{key: item[key] for key in QUEUE_FIELDS} for item in result["items"]]
        return result

    @server.tool(annotations=READ)
    def tracks_show(track_id: int) -> dict[str, Any]:
        """Score contributions (they sum to the score) and the facts behind one track."""
        return services.tracks_show(track_id)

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
    def prefs_list(role: Literal["producer", "dj"] | None = None) -> list[dict[str, Any]]:
        """Producer and DJ preferences. The two roles are independent."""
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

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def tracks_review(
        track_id: int, verdict: Literal["up", "down", "dismiss", "clear"]
    ) -> dict[str, Any]:
        """Record the owner's review of a track. The model retrains afterwards."""
        return services.tracks_review(track_id, verdict)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def prefs_set(
        name: str,
        role: Literal["producer", "dj"],
        preference: Literal["block", "less", "more", "favourite"],
    ) -> list[dict[str, Any]]:
        """Set a producer or DJ preference. Requires owner confirmation."""
        return services.prefs_set(name, role, preference)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def prefs_remove(name: str, role: Literal["producer", "dj"]) -> list[dict[str, Any]]:
        """Remove a producer or DJ preference. Requires owner confirmation."""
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
    def settings_set(key: Literal["notes"], value: str) -> dict[str, Any]:
        """Replace the owner's taste notes, the only setting open here. Requires confirmation."""
        return services.settings_set(key, value)

    @server.tool(annotations=WRITE)
    def sync() -> dict[str, Any]:
        """Start a run: collection sync, then tracklists fetch. Poll runs_show for the outcome."""
        return runner.submit("sync", {})

    @server.tool(annotations=WRITE)
    def collection_sync(collection: str | None = None) -> dict[str, Any]:
        """Start a run marking owned tracks from every enabled collection, or just this one."""
        return runner.submit("collection-sync", {"collection": collection})

    @server.tool(annotations=WRITE)
    def tracklists_fetch(
        artists: list[str] | None = None, source: str | None = None, dry_run: bool = False
    ) -> dict[str, Any]:
        """Start a run fetching new tracklists from each enabled source (or only `source`):
        the people in its plan (or these artists), then the followed feeds that are due.

        dry_run returns each source's plan (whom it would search, in order, and why) and its
        followed feeds, without a run.
        """
        if dry_run:
            return services.tracklists_fetch(artists, source, dry_run=True)
        return runner.submit("tracklists-fetch", {"artists": artists, "source": source})

    @server.tool(annotations=WRITE)
    def tracklists_add(
        url: str | None = None, text: str | None = None, title: str | None = None
    ) -> dict[str, Any]:
        """Start a run adding one tracklist from a URL on an enabled source, or a DJ set's
        'Artist - Title' lines."""
        return runner.submit("tracklists-add", {"url": url, "text": text, "title": title})

    @server.tool(annotations=WRITE)
    def model_train() -> dict[str, Any]:
        """Start a run retraining learned weights from reviews."""
        return runner.submit("model-train", {})

    @server.tool(annotations=WRITE)
    def model_eval(judge: bool = True) -> dict[str, Any]:
        """Start a run of the evaluation gate (per-signal and leave-one-out AUC)."""
        return runner.submit("model-eval", {"judge": judge})

    @server.tool(annotations=WRITE)
    def links_match(provider: str | None = None, force: bool = False) -> dict[str, Any]:
        """Start a run linking the top of the queue to each enabled provider (or just one);
        playlists are untouched. force retries tracks searched recently."""
        return runner.submit("links-match", {"provider": provider, "force": force})

    return server
