"""MCP tools for Hermes over streamable HTTP. Thin wrappers over Services."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from crate_digger.services import Jobs, Services

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
IDEMPOTENT_WRITE = WRITE.model_copy(update={"idempotent_hint": True})
# Tidal playlist changes and v1 import are deliberately not available over MCP.
MCP_JOBS = ("sync", "harvest", "import-set", "train", "eval", "tidal-lookup")

INSTRUCTIONS = """Crate Digger ranks tracks DJs play that the owner does not own yet.
Read the queue, explain a track before recommending it, and record the owner's reviews.
Confirm with the owner before changing preferences, traits or notes. Long tasks run as jobs:
start one, then poll job_status until it is done, blocked or failed. Only one job runs at a time."""


def create_mcp(services: Services, jobs: Jobs) -> MCPServer:
    server = MCPServer("crate-digger", instructions=INSTRUCTIONS)

    @server.tool(annotations=READ)
    def queue(size: int = 10, intent: str | None = None) -> dict[str, Any]:
        """Ranked review queue. intent re-scores every candidate for this request only."""
        result = services.queue(max(1, min(size, 50)), intent)
        result["items"] = [
            {
                key: item[key]
                for key in (
                    "rank",
                    "track_id",
                    "artist",
                    "title",
                    "score",
                    "exploration",
                    "tidal_url",
                    "facts",
                )
            }
            for item in result["items"]
        ]
        return result

    @server.tool(annotations=READ)
    def explain(track_id: int) -> dict[str, Any]:
        """Score contributions (they sum to the score) and the facts behind one track."""
        return services.explain(track_id)

    @server.tool(annotations=READ)
    def status() -> dict[str, Any]:
        """Collection, candidate, review and model counts plus recent runs."""
        return services.status()

    @server.tool(annotations=READ)
    def preferences(role: Literal["producer", "dj"] | None = None) -> list[dict[str, Any]]:
        """Producer and DJ preferences. The two roles are independent."""
        return services.prefs(role)

    @server.tool(annotations=READ)
    def traits() -> list[dict[str, Any]]:
        """Owner-defined traits with weights and thresholds."""
        return services.traits()

    @server.tool(annotations=READ)
    def job_status(run_id: int) -> dict[str, Any]:
        """Status of a job: running, done, blocked or failed, with its result."""
        run = jobs.status(run_id)
        if run is None:
            raise ValueError(f"No run {run_id}")
        return run

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def review(track_id: int, verdict: Literal["up", "down", "dismiss", "clear"]) -> dict[str, Any]:
        """Record the owner's review of a track. The model retrains afterwards."""
        return services.review(track_id, verdict)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def set_preference(
        name: str,
        role: Literal["producer", "dj"],
        preference: Literal["block", "less", "more", "favourite", "clear"],
    ) -> list[dict[str, Any]]:
        """Set or clear a producer or DJ preference. Requires owner confirmation."""
        if preference == "clear":
            return services.clear_pref(name, role)
        return services.set_pref(name, role, preference)

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def save_trait(
        name: str,
        question: str,
        weight: float = 0.0,
        exclude_above: float | None = None,
        require_above: float | None = None,
    ) -> list[dict[str, Any]]:
        """Create or update a trait (weight -1 to 1). Requires owner confirmation."""
        return services.save_trait(
            name=name,
            question=question,
            weight=weight,
            exclude_above=exclude_above,
            require_above=require_above,
        )

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def update_notes(notes: str) -> dict[str, Any]:
        """Replace the owner's taste notes. Requires owner confirmation."""
        return services.set_setting("notes", notes)

    @server.tool(annotations=WRITE)
    def start_job(
        kind: Literal["sync", "harvest", "import-set", "train", "eval", "tidal-lookup"],
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Start a background job and return its run; poll job_status for the outcome."""
        if kind not in MCP_JOBS:
            raise ValueError(f"Job {kind} is not available over MCP")
        params = {key: value for key, value in (params or {}).items() if key != "interactive"}
        return jobs.submit(kind, params)

    return server
