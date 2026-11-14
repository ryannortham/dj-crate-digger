"""Typer CLI: noun-verb commands over Services. Results go to stdout, progress to stderr."""

from __future__ import annotations

import json
import os
import stat
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, NoReturn

import typer

from crate_digger.app.config import load_config
from crate_digger.app.progress import Progress, describe
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.interfaces.cli import display

HELP = """Crate Digger finds tracks DJs play that you don't own, ranked by your own reviews.

**First run, in order:**

1. `status` – creates the database and lists what is missing; `integrations list` shows what
each collection, source, provider and the judge need; `feeds follow` adds charts and
playlists to fetch.
2. `sync --headed` – marks owned tracks from your enabled collections, then fetches tracklists
from each enabled source in a visible browser; solve any challenge once and the saved profile lets
later runs go headless.
3. `queue list` – the ranked review queue; or `serve` for the review page at
http://127.0.0.1:8000.

**Routine, every few days:** `sync`, then `queue list` and `tracks review ID up|down|dismiss`
(or the review page).

**Output:** stdout carries the result, a readable summary or the full result with `--json`;
stderr carries timestamped progress. Exit codes: 0 done, 1 failed, 2 blocked. Commands never
prompt, except `--headed` waiting for you to solve a challenge.

The judge ranks by fit when its backend is ready (for the default backend, an API key);
without it the queue reflects only freshness and preferences."""

app = typer.Typer(help=HELP, no_args_is_help=True, rich_markup_mode="markdown")
GROUPS = {
    "collection-hosts": "Native collection host status and identity-preserving migration.",
    "owner": "Container-side owner setup and password recovery.",
    "downloads": "Explicit track acquisitions, progress and import history.",
    "genres": "Personal genre buckets, evidence and bounded enrichment.",
    "outcomes": "Factual discovery, collection and recommendation observations.",
    "diagnostics": "Read-only stored-data integrity and coverage checks.",
    "identity": "Recording identity, derived credit repairs and ambiguity reports.",
    "collection": "Your owned tracks.",
    "tracklists": "DJ sets, charts and playlists, with the tracks in them.",
    "feeds": "Charts and playlists you follow, read by `tracklists fetch`.",
    "queue": "The ranked review queue.",
    "tracks": "One track: its score breakdown and your review.",
    "affinities": "Independent producer and selector affinities and manual adjustments.",
    "prefs": "Producer and DJ preferences.",
    "people": "Known producers and selectors, with factual evidence.",
    "names": "Keep artist names together and merge explicitly chosen variants.",
    "settings": "Taste settings stored in the database.",
    "links": "Links from queue tracks to track providers.",
    "artwork": "Stored covers and portraits for selected tracks.",
    "integrations": "Collections, sources, the judge and providers: state, setup, login.",
    "model": "Learned weights: training and the evaluation gate.",
    "assessments": "Retry incomplete current track assessments.",
    "runs": "Recorded runs of long tasks.",
    "digs": "Prepare sets, choose selectors and start a dig without fetching twice.",
}
groups = {name: typer.Typer(help=text, no_args_is_help=True) for name, text in GROUPS.items()}
for name, group in groups.items():
    app.add_typer(group, name=name)

JsonOption = Annotated[bool, typer.Option("--json", help="Print the full result as JSON.")]
DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Show what would happen; change nothing.")
]
HeadedOption = Annotated[
    bool,
    typer.Option(
        "--headed",
        help="Visible browser; if a challenge appears, solve it and press Enter. "
        "Use for the first run.",
    ),
]
LimitOption = Annotated[int, typer.Option("--limit", help="Rows to show.")]
Role = Literal["producer", "remixer", "dj"]
state: dict[str, Any] = {}


@app.callback()
def main(
    config: Annotated[
        Path | None, typer.Option("--config", "-c", help="Config file (default config.yaml).")
    ] = None,
) -> None:
    state.clear()
    state["config"] = config


def services() -> Services:
    if "services" not in state:
        try:
            config = load_config(state.get("config"))
        except ValueError as error:
            fail(f"invalid config: {error}")
        state["services"] = Services(config)
    return state["services"]


def show(data: Any, as_json: bool, render: Callable[[Any], str]) -> None:
    typer.echo(json.dumps(data, indent=2, default=str) if as_json else render(data))


def printer() -> Progress:
    def progress(event: str, payload: dict[str, Any]) -> None:
        typer.echo(f"[{datetime.now():%H:%M:%S}] {describe(event, payload)}", err=True)

    return progress


@groups["collection-hosts"].command("list")
def collection_hosts_list(as_json: JsonOption = False) -> None:
    """**Reads** stored collection host and library status without network requests.

    **Writes** nothing. **Prints** host status and local instance identities, never credentials.
    """
    show(
        attempt(lambda: services().collection_hosts_list()),
        as_json,
        lambda result: json.dumps(result, indent=2),
    )


@groups["collection-hosts"].command("migrate")
def collection_hosts_migrate(
    local: str,
    connection: str,
    collection: str,
    apply: Annotated[bool, typer.Option("--apply")] = False,
    as_json: JsonOption = False,
) -> None:
    """**Reads** one fresh remote snapshot and rehearses migration on a disposable database.

    **Writes** a backup, instance mapping and imported data only with --apply.
    **Prints** rehearsal or migration result. Pair, Test and Save the host in Connections first.
    """
    show(
        attempt(
            lambda: services().collection_hosts_migrate(local, connection, collection, not apply)
        ),
        as_json,
        lambda result: json.dumps(result, indent=2),
    )


@groups["collection-hosts"].command("rollback")
def collection_hosts_rollback(instance: str, as_json: JsonOption = False) -> None:
    """**Reads** the saved migration mapping.

    **Writes** the restored local adapter and history namespace, preserving reviews and tracks.
    **Prints** restored instance and backup location. No collection sources are changed.
    """
    show(
        attempt(lambda: services().collection_hosts_rollback(instance)),
        as_json,
        lambda result: json.dumps(result, indent=2),
    )


@groups["outcomes"].command("history")
def outcomes_history(
    track_id: Annotated[int | None, typer.Option(help="Only this recording's chronology.")] = None,
    limit: LimitOption = 50,
    offset: Annotated[int, typer.Option(help="Rows to skip.")] = 0,
    as_json: JsonOption = False,
) -> None:
    """Factual outcome chronology, including equivalent recording IDs.

    **Reads** discovery, collection, recommendation, successful-find and review observations.
    **Writes** nothing. **Prints** a page of events, timestamps and linked IDs.
    """
    show(
        attempt(lambda: services().outcomes_history(track_id, limit, offset)),
        as_json,
        display.outcomes_history,
    )


@groups["outcomes"].command("display")
def outcomes_display(
    presentation_id: str,
    track_id: Annotated[list[int], typer.Option(help="Track actually visible in the web client.")],
    as_json: JsonOption = False,
) -> None:
    """Record a web client's observed visibility receipt, idempotently.

    **Reads** an existing web presentation. **Writes** displayed receipts only for delivered IDs.
    **Prints** the receipt. CLI output and MCP delivery alone never establish owner display.
    """
    show(
        attempt(lambda: services().outcomes_display(presentation_id, track_id)),
        as_json,
        lambda data: f"Recorded display receipt for {data['displayed']} tracks.",
    )


@groups["diagnostics"].command("show")
def diagnostics_show(as_json: JsonOption = False) -> None:
    """Inspect stored data without changing it or calling integrations.

    **Reads** the configured database schema, integrity, identities, ownership, credits,
    source URLs, stored link evidence, judgement coverage and event retention.
    **Writes** nothing: no database creation, migration, pruning, judging or provider calls.
    **Prints** findings and coverage, or the full report with --json. Exit 0 when checks pass,
    1 for findings and 2 when the database is unavailable or its schema is incompatible.
    """
    result = attempt(
        lambda: Services(load_config(state.get("config")), migrate=False).diagnostics_show()
    )
    show(result, as_json, display.diagnostics_show)
    if result["status"] != "ok":
        raise typer.Exit(2 if result["status"] in {"incompatible", "unavailable"} else 1)


def fail(message: object) -> NoReturn:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


def attempt(action: Callable[[], Any]) -> Any:
    """Run a service call, turning expected errors into a message and exit code 1."""
    try:
        return action()
    except (KeyError, ValueError, FileNotFoundError, RuntimeError) as error:
        fail(error.args[0] if isinstance(error, KeyError) and error.args else error)


def start(kind: str, params: dict[str, Any], as_json: bool) -> None:
    """Run a long task as a recorded run; exit 1 when it fails and 2 when it is blocked."""
    run = attempt(lambda: Runner(services()).run(kind, params, printer()))
    show(run, as_json, display.runs_show)
    if run["status"] == "failed":
        raise typer.Exit(1)
    if run["status"] == "blocked":
        raise typer.Exit(2)


@app.command()
def status(as_json: JsonOption = False) -> None:
    """Counts, model state, recent runs and the next setup steps.

    **Reads** the database, creating it on first use.

    **Writes** nothing else.

    **Prints** owned tracks, candidates, tracklists, reviews, the model, recent runs and what to run
    next.
    """
    show(attempt(services().status), as_json, display.status)


@groups["identity"].command("repair")
def identity_repair(dry_run: DryRunOption = False, as_json: JsonOption = False) -> None:
    """Repair derived keys and credits, retaining every historical ID.

    **Reads** stored identities, observations and preferences; no network requests.
    **Writes** corrected keys/credits and unambiguous preference moves, with a backup and run.
    With --dry-run opens read-only, without migration, backup or run writes.
    **Prints** changes, equivalent records, ambiguities and conflicts; apply refuses preference
    or raw-observation conflicts. Conflicting historical reviews remain reported and untrained.
    """
    if dry_run:
        result = attempt(
            lambda: Services(load_config(state.get("config")), migrate=False).identity_repair()
        )
        show(result, as_json, display.identity_repair)
    else:
        start("identity-repair", {"dry_run": False}, as_json)


@app.command()
def sync(
    headed: HeadedOption = False,
    dry_run: DryRunOption = False,
    as_json: JsonOption = False,
    prepare_only: Annotated[
        bool,
        typer.Option(help="Prepare a local search plan without searching sets or ranking tracks."),
    ] = False,
    artist: Annotated[
        list[str] | None,
        typer.Option("--artist", "-a", help="Search these people in order; repeatable. No feeds."),
    ] = None,
    source: Annotated[
        str | None, typer.Option("--source", help="Search only this tracklist source.")
    ] = None,
) -> None:
    """Collection sync, then tracklists fetch, recorded as one run.

    With --prepare-only, print the local search plan without searching sources
    or training/ranking tracks. Cannot combine with --artist.

    **Reads** every enabled collection, then every enabled tracklist source. After a successful
    fetch, applies current review examples and asks the judge for uncached assessments.

    **Writes** owned tracks, new tracklists with every track, and a run record. A successful
    sync updates the current ranked list. Refreshes taste examples and learned weights.

    **Prints** collection counts and each search target and feed with the tracklists stored; progress lines
    go to stderr. Includes the current recommendation count. Exit code 2 when a source blocks
    the search.

    **Next** `queue list`.
    """
    if dry_run:
        show(
            attempt(
                lambda: services().sync(
                    dry_run=True, artists=artist, source=source, prepare_only=prepare_only
                )
            ),
            as_json,
            display.sync,
        )
        return
    start(
        "sync",
        {"headed": headed, "artists": artist, "source": source, "prepare_only": prepare_only},
        as_json,
    )


@groups["collection"].command("sync")
def collection_sync(
    collection: Annotated[
        str | None,
        typer.Option("--collection", help="Sync only this collection (see `integrations list`)."),
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Mark owned tracks from every enabled collection, in config order.

    A collection that cannot be read keeps its previous tracks while the others save, and the
    run fails naming it. For each field the first collection in config order with a value wins.

    **Reads** each collection, never opening it for writing (databases are read from a copy).

    **Writes** each collection's copies of tracks, the owned flag and merged metadata on tracks,
    and a run record.

    **Prints** the owned-track count and what was read from each collection.

    **Next** `tracklists fetch`, or `sync` to do both.
    """
    start("collection-sync", {"collection": collection}, as_json)


@groups["digs"].command("show")
def digs_show(source: str | None = None, as_json: JsonOption = False) -> None:
    """Show the persistent pending dig.

    **Reads** cached selectors and set summaries. **Writes** nothing.
    **Prints** pending selectors, sets and search status; no network calls.
    """
    show(attempt(lambda: services().digs_show(source)), as_json, display.digs_show)


@groups["digs"].command("prepare")
def digs_prepare(
    source: str | None = None, refresh: bool = False, as_json: JsonOption = False
) -> None:
    """Prepare complete sets and artist images without importing or assessing tracks.

    **Reads** collection-backed plans, preferences, source pages, cached sets and image providers.
    **Writes** a persistent pending dig, search/image caches, cooldowns and a run; no judging.
    **Prints** preparation progress and the resulting selectors and sets.
    """
    start("digs-prepare", {"source": source, "refresh": refresh}, as_json)


@groups["digs"].command("add")
def digs_add(
    name: str, source: str | None = None, refresh: bool = False, as_json: JsonOption = False
) -> None:
    """Add a manual selector and prepare their sets, overriding their automatic cooldown.

    **Reads** the search cache and source pages when stale or explicitly refreshed.
    **Writes** the pending selectors, prepared sets and cached artist images, without importing
    or judging tracks.
    **Prints** the preparation run and its result.
    """
    attempt(lambda: services().digs_add(name, source, refresh))
    start("digs-prepare", {"source": source, "queued_only": True}, as_json)


@groups["digs"].command("remove")
def digs_remove(person_id: int, source: str | None = None, as_json: JsonOption = False) -> None:
    """Remove a selector from the pending dig without feedback.

    **Reads** the pending dig. **Writes** only its selection.
    **Prints** the updated dig; preferences and cooldowns are preserved.
    """
    show(attempt(lambda: services().digs_remove(person_id, source)), as_json, display.digs_show)


@groups["digs"].command("review")
def digs_review(
    person_id: int,
    verdict: Literal["up", "down", "dismiss", "clear"],
    source: str | None = None,
    as_json: JsonOption = False,
) -> None:
    """Like, dislike, skip or undo selector feedback.

    **Reads** pending selectors, DJ preferences and skip cooldowns.
    **Writes** DJ priority for up/down, a cooldown for dismiss, or restores prior state for clear.
    Down and dismiss exclude this selector from the pending dig.
    **Prints** the updated pending dig. No judging or source calls.
    """
    show(
        attempt(lambda: services().digs_review(person_id, verdict, source)),
        as_json,
        display.digs_show,
    )


@groups["digs"].command("start")
def digs_start(source: str | None = None, as_json: JsonOption = False) -> None:
    """Process exactly the included prepared sets and refresh recommendations.

    **Reads** collections and cached set contents; no source searches or page downloads.
    **Writes** owned tracks, included sets/tracks, assessments, ranking and a run.
    **Prints** import and recommendation counts. Excluded sets stay cached for later.
    """
    start("digs-start", {"source": source}, as_json)


@groups["tracklists"].command("fetch")
def tracklists_fetch(
    artist: Annotated[
        list[str] | None,
        typer.Option(
            "--artist", "-a", help="Search this person instead of the plan; repeatable. No feeds."
        ),
    ] = None,
    source: Annotated[
        str | None,
        typer.Option("--source", help="Fetch only this source (see `integrations list`)."),
    ] = None,
    dry_run: DryRunOption = False,
    headed: HeadedOption = False,
    as_json: JsonOption = False,
    prepare_only: Annotated[
        bool,
        typer.Option(help="Prepare a local search plan without searching sets or ranking tracks."),
    ] = False,
) -> None:
    """Fetch new tracklists from each enabled source and store every track in them.

    A source that searches people orders collection support and explicit DJ preferences
    locally, retaining collection exploration, blocks and cooldowns. No judge is used.
    It stops once
    `fetch.max_search_targets` people have yielded tracklists. A source with feeds then reads
    the current edition of each feed you follow (`feeds list`) that it has not read for
    `fetch.feed_cooldown_hours`. A challenge page ends that source's current fetch as blocked;
    the other sources still run. A new fetch can retry immediately.

    With --prepare-only, print the local search plan without searching sources
    or training/ranking tracks. Cannot combine with --artist.

    **Reads** stored collection credits and DJ preferences, and each source's search, feed
    and tracklist pages. Dry-run reads local data only.

    **Writes** tracklists and their tracks with each source's signals (such as global play
    counts), per-source search target cooldowns, feed checks, and a run record.

    **Prints** each source's search targets and feeds with their outcome and the tracklists stored;
    with `--dry-run`, each source's plan and the feeds due. Exit code 2 when any source is
    blocked.

    **Next** `queue list`.
    """
    if dry_run:
        result = attempt(
            lambda: services().tracklists_fetch(
                artist or None, source, dry_run=True, prepare_only=prepare_only
            )
        )
        show(result, as_json, display.tracklists_fetch)
        return
    start(
        "tracklists-fetch",
        {
            "artists": artist or None,
            "source": source,
            "headed": headed,
            "prepare_only": prepare_only,
        },
        as_json,
    )


@groups["tracklists"].command("add")
def tracklists_add(
    url: Annotated[
        str | None,
        typer.Option(help="Tracklist URL on an enabled source (see `integrations list`)."),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="Tracklist text file of 'Artist - Title' lines; - for stdin."),
    ] = None,
    title: Annotated[str | None, typer.Option(help="Set title, e.g. 'DJ @ Venue'.")] = None,
    as_json: JsonOption = False,
) -> None:
    """Add one tracklist from a link on an enabled source, or a pasted DJ set.

    The source whose URL patterns match reads the link. A title given here replaces the
    source's, and its DJs, event and date are read from it as 'DJ @ Venue, Event 2026-04-09'.

    **Reads** the tracklist page, or the file (stdin with `--file -`).

    **Writes** the tracklist and its tracks, and a run record.

    **Prints** the stored tracklist with its track and owned counts.
    """
    if not url and not file:
        fail("Give --url or --file")
    text = None
    if file:
        text = sys.stdin.read() if str(file) == "-" else file.read_text(encoding="utf-8")
    start("tracklists-add", {"url": url, "text": text, "title": title}, as_json)


@groups["tracks"].command("reviewed")
def tracks_reviewed(
    verdict: Annotated[Literal["up", "down", "dismiss"] | None, typer.Option()] = None,
    limit: LimitOption = 50,
    offset: Annotated[int, typer.Option(help="Rows to skip.")] = 0,
    as_json: JsonOption = False,
) -> None:
    """Reviewed tracks, newest first, optionally filtered by verdict.

    **Reads** stored reviews and track facts. **Writes** nothing.
    **Prints** a page of tracks, verdicts and review times.
    """
    show(
        attempt(lambda: services().tracks_reviewed(verdict, limit, offset)),
        as_json,
        display.tracks_reviewed,
    )


@groups["tracks"].command("history")
def tracks_history(
    track_id: Annotated[int | None, typer.Option(help="Only this track's history.")] = None,
    month: Annotated[str | None, typer.Option(help="Review month as YYYY-MM.")] = None,
    verdict: Annotated[Literal["up", "down", "dismiss", "clear"] | None, typer.Option()] = None,
    limit: LimitOption = 50,
    offset: Annotated[int, typer.Option(help="Rows to skip.")] = 0,
    as_json: JsonOption = False,
) -> None:
    """Every review and clear, newest first, with optional month and verdict filters.

    **Reads** append-only review history and current verdicts. **Writes** nothing.
    **Prints** when each verdict was recorded, the verdict today.
    """
    show(
        attempt(lambda: services().tracks_history(track_id, month, verdict, limit, offset)),
        as_json,
        display.tracks_history,
    )


@groups["names"].command("list")
def names_list(as_json: JsonOption = False) -> None:
    """List whole artist names and merged variants.

    **Reads** stored composite names and name variants. **Writes** nothing.
    **Prints** kept names and variants.
    """
    show(attempt(services().names_list), as_json, display.names_list)


@groups["names"].command("set")
def names_set(
    name: str,
    variant: Annotated[
        list[str] | None, typer.Option("--variant", help="Full name to merge; repeatable.")
    ] = None,
    dry_run: DryRunOption = False,
    as_json: JsonOption = False,
) -> None:
    """Keep a complete name together, optionally merging explicit name variants.

    **Reads** stored raw credits, name rules and person settings; no network requests.
    **Writes** name rules and corrected credits/relations atomically, with a database backup.
    --dry-run previews on an in-memory copy without writing the database or a backup.
    **Prints** affected credits, setting conflicts and the backup path when applied.
    """
    show(
        attempt(lambda: services().names_set(name, variant, dry_run)), as_json, display.names_change
    )


@groups["names"].command("remove")
def names_remove(
    name: str,
    variant: Annotated[str | None, typer.Option(help="Remove only this merged variant.")] = None,
    dry_run: DryRunOption = False,
    as_json: JsonOption = False,
) -> None:
    """Remove a name rule or one variant. Combined settings/history stay with the main name.

    **Reads** stored raw credits and name rules. **Writes** corrected credits and removes the
    rule or variant, with a database backup; --dry-run writes nothing.
    **Prints** affected credits and the backup path when applied.
    """
    show(
        attempt(lambda: services().names_remove(name, dry_run, variant)),
        as_json,
        display.names_change,
    )


@groups["people"].command("add")
def people_add(
    name: str,
    provider: Annotated[str | None, typer.Option()] = None,
    external_id: Annotated[str | None, typer.Option()] = None,
    artwork_url: Annotated[str | None, typer.Option()] = None,
    as_json: JsonOption = False,
) -> None:
    """Save an artist profile without changing taste or starting a dig.

    **Reads** stored people and provider configuration. **Writes** the artist profile
    and supplied provider identity. **Prints** the saved artist.
    """
    show(
        attempt(lambda: services().people_add(name, provider, external_id, artwork_url)),
        as_json,
        display.people_add,
    )


@groups["people"].command("list")
def people_list(
    role: Annotated[Role | None, typer.Option()] = None,
    preference: Annotated[str | None, typer.Option()] = None,
    search: Annotated[str, typer.Option(help="Name contains this text.")] = "",
    limit: LimitOption = 50,
    offset: Annotated[int, typer.Option(help="Rows to skip.")] = 0,
    as_json: JsonOption = False,
) -> None:
    """Known producers and selectors, with independent roles and preferences.

    **Reads** credits, counted sets, preferences, reviews and the search plan.
    **Writes** nothing. **Prints** a page ordered by liked tracks, owned tracks and tracklists.
    """
    show(
        attempt(lambda: services().people_list(role, preference, search, limit, offset)),
        as_json,
        display.people_list,
    )


@groups["people"].command("search")
def people_search(
    query: str,
    limit: LimitOption = 10,
    catalogue: Annotated[
        bool, typer.Option(help="Include connected catalogue suggestions.")
    ] = True,
    as_json: JsonOption = False,
) -> None:
    """Find a person in the library and connected catalogues.

    **Reads** stored people and provider search results. **Writes** nothing.
    **Prints** matching names, photos and profile links, including catalogue failures.
    """
    show(
        attempt(lambda: services().people_search(query, limit, catalogue)),
        as_json,
        display.people_search,
    )


@groups["people"].command("history")
def people_history(
    source: Annotated[str | None, typer.Option()] = None,
    search: Annotated[str, typer.Option()] = "",
    limit: LimitOption = 50,
    offset: Annotated[int, typer.Option()] = 0,
    as_json: JsonOption = False,
) -> None:
    """Latest completed dig for each person, with sets and recommended tracks.

    **Reads** completed dig receipts, current reviews and artwork. **Writes** nothing.
    **Prints** completion dates, exact sets and recommendations when recorded; no network calls.
    """
    show(
        attempt(lambda: services().people_history(source, search, limit, offset)),
        as_json,
        display.people_history,
    )


@groups["people"].command("show")
def people_show(
    person_id: int,
    role: Annotated[Role, typer.Option(help="The independent role to inspect.")],
    limit: LimitOption = 50,
    offset: Annotated[int, typer.Option(help="Rows to skip in each list.")] = 0,
    as_json: JsonOption = False,
) -> None:
    """One producer, remixer or selector, with recent tracklists and reviewed tracks.

    **Reads** stored evidence and cached recommendation assessments for this role. **Writes** nothing.
    **Prints** their evidence and pages of tracklists and reviews.
    """
    show(
        attempt(lambda: services().people_show(person_id, role, limit, offset)),
        as_json,
        display.people_show,
    )


@groups["tracklists"].command("list")
def tracklists_list(limit: LimitOption = 20, as_json: JsonOption = False) -> None:
    """Stored tracklists (sets, charts and playlists), most recently fetched first.

    **Reads** the database. **Writes** nothing.

    **Prints** each tracklist's id, kind, date, track and owned counts, and title.
    """
    show(attempt(lambda: services().tracklists_list(limit)), as_json, display.tracklists_list)


@groups["feeds"].command("list")
def feeds_list(
    source: Annotated[
        str | None, typer.Option("--source", help="Only this source's feeds.")
    ] = None,
    available: Annotated[
        bool,
        typer.Option("--available", help="Also ask each source which feeds it offers."),
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Feeds you follow: charts and playlists a source publishes again and again.

    **Reads** the database; with `--available`, each enabled source's feed catalogue.

    **Writes** nothing.

    **Prints** each feed's source, id, kind, label and last check; with `--available`, also
    the feeds you could follow.
    """
    result = attempt(lambda: services().feeds_list(source, available))
    show(result, as_json, display.feeds_list)


@groups["feeds"].command("follow")
def feeds_follow(source: str, feed: str, as_json: JsonOption = False) -> None:
    """Follow a feed so `tracklists fetch` reads its current edition.

    **Reads** the source's feed catalogue to check the feed exists.

    **Writes** the followed feed. **Prints** the feeds you follow.
    """
    result = attempt(lambda: services().feeds_follow(source, feed))
    show(result, as_json, display.feeds_list)


@groups["feeds"].command("unfollow")
def feeds_unfollow(source: str, feed: str, as_json: JsonOption = False) -> None:
    """Stop following a feed; tracklists already fetched stay.

    **Reads** the followed feed. **Writes** its removal. **Prints** the feeds you follow.
    """
    result = attempt(lambda: services().feeds_unfollow(source, feed))
    show(result, as_json, display.feeds_list)


@groups["queue"].command("list")
def queue_list(
    limit: Annotated[
        int | None,
        typer.Option("--limit", help="Maximum rows to print (default: the full ranked list)."),
    ] = None,
    offset: Annotated[int, typer.Option(help="Rows to skip in the current ranking.")] = 0,
    genre_id: Annotated[
        int | None, typer.Option(help="Filter by an approved genre ID; 0 shows untagged tracks.")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """The current list ranked by relevance and freshness.

    **Reads** tracklists, the collection, reviews, preferences and cached assessments.
    Run `sync` to discover and assess new tracks.

    **Writes** a delivery receipt; never calls the judge API.

    **Prints** rank, track id, score and track in the current global order.

    **Next** `tracks show ID` for the reasons, `tracks review ID up|down|dismiss`.
    """
    result = attempt(
        lambda: services().queue_list(
            limit, progress=printer(), offline=True, offset=offset, genre_id=genre_id
        )
    )
    show(result, as_json, display.queue_list)
    attempt(lambda: services().delivered(result, "cli"))


@groups["tracks"].command("show")
def tracks_show(track_id: int, as_json: JsonOption = False) -> None:
    """Score breakdown and facts for one track.

    **Reads** the database and cached judgements only, with no API calls. **Writes** nothing.
    Uncached assessment features remain unknown until the queue or an assessment run fills them.

    **Prints** every contribution, which sum to the score, and the facts behind them.
    """
    show(attempt(lambda: services().tracks_show(track_id)), as_json, display.tracks_show)


@groups["tracks"].command("review")
def tracks_review(
    track_id: int,
    verdict: Literal["up", "down", "dismiss", "clear"],
    as_json: JsonOption = False,
) -> None:
    """Review a track and update local ranking without API calls.

    Sync or `model train` applies the latest review examples to future assessments.

    **Reads** the track. **Writes** review history, the current verdict
    and a new model version.

    **Prints** the verdict recorded and the model version.
    """
    result = attempt(lambda: services().tracks_review(track_id, verdict))
    show(result, as_json, display.tracks_review)


@groups["affinities"].command("show")
def affinities_show(person_id: int, as_json: JsonOption = False) -> None:
    """Read one person's independent artist affinities.

    **Reads** role reviews, frozen collection aggregates and adjustments. **Writes** nothing.
    **Prints** values and provenance; makes no assessment requests.
    """
    show(attempt(lambda: services().affinities_show(person_id)), as_json, display.affinities_show)


@groups["affinities"].command("set")
def affinities_set(
    person_id: int,
    role: Literal["producer", "selector"],
    adjustment: float,
    as_json: JsonOption = False,
) -> None:
    """Save an relative artist-role affinity, including zero.

    **Reads** role evidence. **Writes** one adjustment between -2 and 2; zero restores automatic.
    **Prints** saved affinities; song mode adjusts locally without assessment requests.
    """
    show(
        attempt(lambda: services().affinities_set(person_id, role, adjustment)),
        as_json,
        display.affinities_show,
    )


@groups["affinities"].command("step")
def affinities_step(
    person_id: int,
    role: Literal["producer", "selector"],
    direction: int,
    operation_id: Annotated[str | None, typer.Option(help="Idempotency key for retries.")] = None,
    as_json: JsonOption = False,
) -> None:
    """Step an artist-role affinity by 0.1; direction is 1 or -1.

    **Reads** the saved or automatic affinity. **Writes** one atomic adjustment relative to automatic evidence.
    **Prints** saved affinities; makes no assessment requests.
    """
    show(
        attempt(lambda: services().affinities_step(person_id, role, direction, operation_id)),
        as_json,
        display.affinities_show,
    )


@groups["prefs"].command("list")
def prefs_list(
    role: Annotated[Role | None, typer.Option()] = None,
    as_json: JsonOption = False,
) -> None:
    """Producer and DJ preferences.

    **Reads** the database. **Writes** nothing. **Prints** name, role and preference.
    """
    show(attempt(lambda: services().prefs_list(role)), as_json, display.prefs_list)


@groups["prefs"].command("set")
def prefs_set(
    name: str,
    role: Role,
    preference: Literal["block", "less", "more", "favourite"],
    as_json: JsonOption = False,
) -> None:
    """Set a producer, remixer or DJ preference. The three roles are independent.

    A producer block covers originals (legacy scopes stay broad); a remixer block covers versions.
    A DJ `block` stops their sets counting and stops
    searching them.

    **Reads** nothing else. **Writes** the preference. **Prints** the preferences for that role.
    """
    result = attempt(lambda: services().prefs_set(name, role, preference))
    show(result, as_json, display.prefs_list)


@groups["prefs"].command("remove")
def prefs_remove(
    name: str,
    role: Role,
    as_json: JsonOption = False,
) -> None:
    """Remove a producer, remixer or DJ preference.

    **Reads** the preference. **Writes** its removal. **Prints** the remaining preferences for
    that role.
    """
    show(attempt(lambda: services().prefs_remove(name, role)), as_json, display.prefs_list)


@groups["settings"].command("list")
def settings_list(as_json: JsonOption = False) -> None:
    """Taste settings and their values (README lists what each means).

    **Reads** the database. **Writes** nothing. **Prints** every setting.
    """
    show(attempt(services().settings_list), as_json, display.settings_list)


@groups["settings"].command("set")
def settings_set(
    key: str,
    value: Annotated[str, typer.Argument(help="JSON value.")],
    as_json: JsonOption = False,
) -> None:
    """Change one taste setting.

    **Reads** the current settings. **Writes** the setting after validating it. **Prints** every
    setting.
    """
    try:
        parsed: Any = json.loads(value)
    except json.JSONDecodeError:
        parsed = value
    show(attempt(lambda: services().settings_set(key, parsed)), as_json, display.settings_list)


@groups["artwork"].command("show")
def artwork_show(
    track_id: Annotated[
        list[int] | None, typer.Option("--track-id", help="Track ID; repeat for several.")
    ] = None,
    person_id: Annotated[
        list[int] | None, typer.Option("--person-id", help="Person ID; repeat for several.")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Show cached covers and portraits for selected tracks or people.

    **Reads** stored links and images only. **Writes** nothing.
    **Prints** the stored artwork, or the full result with --json.
    """
    show(
        attempt(lambda: services().artwork_show(track_id, person_id)), as_json, display.artwork_show
    )


@groups["artwork"].command("enrich")
def artwork_enrich(
    track_id: Annotated[
        list[int] | None, typer.Option("--track-id", help="Track ID; repeat for several.")
    ] = None,
    person_id: Annotated[
        list[int] | None, typer.Option("--person-id", help="Person ID; repeat for several.")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Fill covers, portraits and biographies for selected tracks or people within the enrichment budget.

    **Reads** selected tracks, their people and enabled artwork providers; no judging.
    **Writes** links, images, biographies, miss/error cooldowns and a run record.
    **Prints** requests used, failures and deferred lookups.
    """
    start("artwork-enrich", {"track_ids": track_id, "person_ids": person_id}, as_json)


@groups["links"].command("match")
def links_match(
    provider: Annotated[
        str | None,
        typer.Option("--provider", help="Link only this provider (see `integrations list`)."),
    ] = None,
    force: Annotated[
        bool, typer.Option(help="Recheck successful links and recent misses/errors.")
    ] = False,
    track_id: Annotated[
        list[int] | None,
        typer.Option("--track-id", help="Match 1–200 explicit track IDs; repeat for each."),
    ] = None,
    missing_only: Annotated[
        bool, typer.Option(help="Preserve existing matches, including equivalent recordings.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Link the top of the queue to each enabled provider for listening.

    Explicit track IDs replace queue/history selection. Otherwise each provider covers its
    `queue_tracks` top tracks. Missing-only preserves known matches even with force.
    Misses respect `search_cooldown_days` unless forced. Provider request budgets still apply.

    **Reads** selected tracks or the cached queue, and each provider's search. **Writes** links on tracks (misses too), and
    a run record.

    **Prints** matches, misses, replacements, invalidations and per-track failures.
    """
    start(
        "links-match",
        {"provider": provider, "force": force, "track_ids": track_id, "missing_only": missing_only},
        as_json,
    )


@groups["links"].command("backfill")
def links_backfill(
    provider: Annotated[str, typer.Option(help="Enabled reference provider.")],
    track_id: Annotated[
        list[int] | None,
        typer.Option(
            "--track-id", help="Track to refresh; repeat for several. Default: cached queue."
        ),
    ] = None,
    force: Annotated[bool, typer.Option(help="Ignore reference refresh cooldowns.")] = False,
    as_json: JsonOption = False,
) -> None:
    """Refresh missing source media references for requested tracks or the current cached queue.

    **Reads** stored appearances and their source pages through normal loaders; no paid judging.
    **Writes** source references, page observations, refresh checks and a run record.
    **Prints** found references, failures and per-page outcomes.
    """
    start("links-backfill", {"provider": provider, "track_ids": track_id, "force": force}, as_json)


@groups["integrations"].command("list")
def integrations_list(as_json: JsonOption = False) -> None:
    """Every integration: enabled, capabilities and setup hints.

    **Reads** config, local setup hints and saved connection/capability metadata; no network calls.
    **Writes** nothing.

    **Prints** kind, name, label, whether it is enabled, capabilities, setup hints and saved access status.
    """
    show(attempt(services().integrations_list), as_json, display.integrations_list)


@groups["integrations"].command("configure")
def integrations_configure(
    kind: Annotated[
        Literal["collection", "judge", "source", "provider", "downloader", "importer"],
        typer.Argument(help="Integration kind."),
    ],
    name: Annotated[str, typer.Argument(help="Integration name from integrations list.")],
    field: Annotated[str, typer.Argument(help="Editable field key from integrations list --json.")],
    value: Annotated[
        str,
        typer.Argument(
            help="Value as text, or a JSON boolean or number. Use - to read a secret from stdin."
        ),
    ],
    as_json: JsonOption = False,
) -> None:
    """Configure one connection field and apply it to subsequent tasks.

    **Reads** the active config file and validates the selected integration field.
    **Writes** the selected setting and dependent download enablement, or a private secret file. Does not sync or rank.
    **Prints** the updated connection with setup hints; secret values are never printed.
    """
    raw = sys.stdin.read().strip() if value == "-" else value
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = raw
    result = attempt(lambda: services().integrations_configure(kind, name, field, parsed))
    show(result, as_json, lambda item: display.integrations_list([item]))


@groups["integrations"].command("check")
def integrations_check(
    kind: Annotated[
        Literal["collection", "judge", "source", "provider", "downloader", "importer"],
        typer.Argument(),
    ],
    name: Annotated[str, typer.Argument(help="Integration name from integrations list.")],
    as_json: JsonOption = False,
) -> None:
    """Test access using one integration's saved settings.

    **Reads** a database copy or calls the remote service; the judge sends one small billed test.
    **Writes** a run record and access/session files; importer checks create and remove a temporary destination file.
    **Prints** what was verified or why access failed. Does not sync or rank.
    """
    start("integrations-check", {"kind": kind, "name": name}, as_json)


@groups["integrations"].command("login")
def integrations_login(
    name: Annotated[
        str, typer.Argument(help="Integration name; `integrations list` shows which have a login.")
    ],
    as_json: JsonOption = False,
) -> None:
    """Log in to an integration that needs it, with a device link (works headless).

    **Reads** the integration's login, waiting until you open the link.

    **Writes** the integration's session file and a run record.

    **Prints** the login link to stderr, then whether login completed.

    **Next** `links match`.
    """
    start("integrations-login", {"name": name}, as_json)


@groups["assessments"].command("show")
def assessments_show(as_json: JsonOption = False) -> None:
    """Read current assessment readiness without API calls.

    **Reads** stored tracks, frozen taste and cached answers.
    **Writes** nothing. **Prints** ready and withheld track counts.
    """
    show(
        attempt(lambda: services().assessments_show()),
        as_json,
        lambda data: (
            f"{data.get('ready', 0)} tracks ready; {data.get('withheld', 0)} awaiting assessment."
        ),
    )


@groups["assessments"].command("retry")
def assessments_retry(as_json: JsonOption = False) -> None:
    """Retry missing current track assessments separately from a dig.

    **Reads** stored tracks, frozen taste and valid cached answers; no collection or source calls.
    **Writes** missing assessment answers and a run; the frozen taste and model stay unchanged.
    **Prints** recommendation readiness and remaining withheld tracks.
    """
    start("assessments-retry", {}, as_json)


@groups["model"].command("train")
def model_train(as_json: JsonOption = False) -> None:
    """Retrain learned weights from your reviews.

    Song mode updates review deltas locally. This explicit run applies the latest likes and
    dislikes to the taste card and trains weights. Sync does the same after a successful fetch.

    **Reads** reviews (and the judge for reviewed tracks without a cached fit).

    **Writes** the review-example snapshot, cached answers, a new model version and a run record.

    **Prints** the weights and review counts.
    """
    start("model-train", {}, as_json)


@groups["model"].command("eval")
def model_eval(
    no_judge: Annotated[
        bool, typer.Option("--no-judge", help="Code-only signals; no network.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Evaluation gate: per-signal AUC and leave-one-out model comparison.

    **Reads** reviews, factual outcomes and cached or new judge answers. **Writes** a run record.

    **Prints** AUC per signal/model, review rates and factual cohorts with explicit unknowns.
    """
    start("model-eval", {"judge": not no_judge}, as_json)


@groups["runs"].command("list")
def runs_list(limit: LimitOption = 20, as_json: JsonOption = False) -> None:
    """Recent runs of long tasks, newest first.

    **Reads** the database. **Writes** nothing. **Prints** id, kind, status and start time.

    **Next** `runs show ID`.
    """
    show(attempt(lambda: services().runs_list(limit)), as_json, display.runs_list)


@groups["runs"].command("show")
def runs_show(run_id: int, as_json: JsonOption = False) -> None:
    """One run with its parameters, error and result.

    **Reads** the database. **Writes** nothing. **Prints** the run's summary.
    """
    show(attempt(lambda: services().runs_show(run_id)), as_json, display.runs_show)


@groups["runs"].command("cancel")
def runs_cancel(run_id: int, as_json: JsonOption = False) -> None:
    """Cancel a sign-in awaiting approval, preserving existing account sessions.

    **Reads** the selected run. **Writes** its cancellation request.
    **Prints** the updated run; use `runs show ID` to confirm cancellation.
    Other run kinds cannot be cancelled. A saved sign-in completes normally.
    """
    show(attempt(lambda: services().runs_cancel(run_id)), as_json, display.runs_show)


@app.command()
def serve(
    host: Annotated[str | None, typer.Option(help="Default from config, 127.0.0.1.")] = None,
    port: Annotated[int | None, typer.Option(help="Default from config, 8000.")] = None,
) -> None:
    """Run the review page, HTTP API and MCP server until stopped.

    The browser requires owner setup/login; API clients and Hermes use the instance API key.

    **Reads** saved configuration, its installation identity and configured secrets.
    CRATE_DIGGER_CONFIG_TEMPLATE supplies defaults only when configuration is missing.

    **Writes** missing configuration, a database, an installation identity and a random API token
    in persistent storage on first startup, then changes requested by the page and API.

    **Prints** a review page link, then the server log. No credentials appear in the link.
    """
    import uvicorn

    from crate_digger.app.installation import prepare, record
    from crate_digger.interfaces.api.app import create_app

    config = attempt(lambda: prepare(state.get("config")))
    state["services"] = attempt(lambda: Services(config))
    attempt(lambda: record(config))
    api = attempt(lambda: create_app(services(), config.api.token.read()))
    host, port = host or config.api.host, port or config.api.port
    typer.echo(f"Review page: http://{host}:{port}/", err=True)
    uvicorn.run(
        api,
        host=host,
        port=port,
        proxy_headers=True,
        forwarded_allow_ips=",".join(services().config.api.trusted_proxies),
        timeout_graceful_shutdown=20,
    )


@groups["genres"].command("list")
def genres_list(as_json: JsonOption = False) -> None:
    """Read personal genres. **Reads** cached vocabulary/coverage. **Writes** nothing.
    **Prints** buckets, relationships, policy and backfill progress.
    """
    show(attempt(services().genres_list), as_json, lambda r: json.dumps(r, indent=2))


@groups["genres"].command("set")
def genres_set(resource: str, values: str, as_json: JsonOption = False) -> None:
    """Edit a bucket/policy/alias/parent/group/exclusion/merge with a JSON object.
    **Reads** cached evidence. **Writes** configuration and local assignments.
    **Prints** updated vocabulary; never makes network calls.
    """
    show(
        attempt(lambda: services().genres_set(resource, json.loads(values))),
        as_json,
        lambda r: json.dumps(r, indent=2),
    )


@groups["genres"].command("remove")
def genres_remove(resource: str, values: str, as_json: JsonOption = False) -> None:
    """Remove a relationship/exclusion or retire a bucket, using a JSON object.
    **Reads** saved genres. **Writes** configuration and local assignments.
    **Prints** updated vocabulary; never makes network calls.
    """
    show(
        attempt(lambda: services().genres_remove(resource, json.loads(values))),
        as_json,
        lambda r: json.dumps(r, indent=2),
    )


@groups["genres"].command("import")
def genres_import(file: Path, as_json: JsonOption = False) -> None:
    """Import a personal JSON profile; new installations start empty.
    **Reads** file and cached evidence. **Writes** buckets, exclusions and local assignments.
    **Prints** updated vocabulary; never makes network calls.
    """
    show(
        attempt(lambda: services().genres_import(json.loads(file.read_text()))),
        as_json,
        lambda r: json.dumps(r, indent=2),
    )


@groups["genres"].command("enrich")
def genres_enrich(
    track_id: Annotated[list[int] | None, typer.Option("--track-id")] = None,
    limit: int = 200,
    restart: bool = False,
    force: bool = False,
    as_json: JsonOption = False,
) -> None:
    """Enrich selected recordings or resume a frozen recommendations manifest.
    Only current recommendations qualify, including with explicit IDs or --force.
    **Reads** cached recommendation assessments, provider catalogues and bounded model answers.
    **Writes** evidence, vocabulary, assignments, separate caches and a run.
    **Prints** coverage, budgets, failures and remaining manifest recordings.
    """
    start(
        "genres-enrich",
        dict(track_ids=track_id, limit=limit, restart=restart, force=force),
        as_json,
    )


@groups["genres"].command("recompute")
def genres_recompute(as_json: JsonOption = False) -> None:
    """Recompute locally. **Reads** saved genre evidence. **Writes** local assignments and a run.
    **Prints** coverage and conflicts; never makes network calls.
    """
    start("genres-recompute", {}, as_json)


@groups["tracks"].command("genre")
def tracks_genre(
    track_id: int,
    bucket_id: Annotated[int | None, typer.Option()] = None,
    as_json: JsonOption = False,
) -> None:
    """Set a recording genre override, or clear it when --bucket-id is absent.
    **Reads** equivalent recordings. **Writes** deliberate genre overrides and local assignments.
    **Prints** the effective cached genre; never makes network calls.
    """
    show(
        attempt(lambda: services().tracks_genre(track_id, bucket_id)),
        as_json,
        lambda r: json.dumps(r, indent=2),
    )


def download_request(method: str, path: str, body: dict | None = None):
    """Mutations belong to the running backend; never create a CLI-owned worker."""
    import httpx

    config = load_config(state.get("config"))
    host = "127.0.0.1" if config.api.host == "0.0.0.0" else config.api.host  # noqa: S104 - Convert wildcard listener to loopback client.
    try:
        response = httpx.request(
            method,
            f"http://{host}:{config.api.port}/api/downloads{path}",
            headers={"Authorization": f"Bearer {config.api.token.read()}"},
            json=body,
            timeout=30,
        )
    except httpx.RequestError:
        typer.echo("Downloads blocked: the application backend is unavailable.", err=True)
        raise typer.Exit(2) from None
    if response.is_error:
        error = response.json()
        if error.get("status") == "blocked":
            typer.echo(
                f"Downloads blocked: {error.get('detail', 'Backend is unavailable')}", err=True
            )
            raise typer.Exit(2)
        raise ValueError(error.get("detail", "Download request failed"))
    return response.json()


@groups["downloads"].command("list")
def downloads_list(
    tab: Annotated[str, typer.Option(help="on-deck or history.")] = "on-deck",
    limit: LimitOption = 50,
    offset: Annotated[int, typer.Option(help="Rows to skip.")] = 0,
    as_json: JsonOption = False,
) -> None:
    """Read liked tracks or download history.

    **Reads** local reviews, matches and acquisition records. **Writes** nothing.
    **Prints** a page of tracks or acquisitions; never inspects completed files.
    """
    result = attempt(
        lambda: Services(load_config(state.get("config")), migrate=False).downloads_list(
            tab, limit, offset
        )
    )
    show(result, as_json, display.downloads_list)


@groups["downloads"].command("show")
def downloads_show(job_id: str, as_json: JsonOption = False) -> None:
    """Read one persisted acquisition trace.

    **Reads** local download state and receipts. **Writes** nothing.
    **Prints** the stored job; no provider or filesystem checks.
    """
    result = attempt(
        lambda: Services(load_config(state.get("config")), migrate=False).downloads_show(job_id)
    )
    show(result, as_json, display.downloads_show)


@groups["downloads"].command("add")
def downloads_add(
    track_id: Annotated[list[int], typer.Option(help="Exact track ID; repeat to select several.")],
    request_key: Annotated[
        str, typer.Option(help="Stable request key; reuse after a lost response.")
    ],
    again: Annotated[bool, typer.Option(help="Deliberately acquire another copy.")] = False,
    as_json: JsonOption = False,
) -> None:
    """Queue explicit tracks through the running backend.

    **Reads** saved provider matches and acquisition history. **Writes** queued jobs and,
    in the background, verified audio and Beets imports. **Prints** per-track acceptance or reasons.
    """
    result = attempt(
        lambda: download_request(
            "POST", "", {"track_ids": track_id, "request_key": request_key, "again": again}
        )
    )
    show(result, as_json, display.downloads_add)


@groups["downloads"].command("retry")
def downloads_retry(
    job_id: str,
    request_key: Annotated[str, typer.Option(help="Stable request key.")],
    as_json: JsonOption = False,
) -> None:
    """Resume a failed acquisition through the running backend.

    **Reads** saved checkpoints. **Writes** retry state and resumes the audio/import job.
    **Prints** the accepted job. Never starts a separate worker.
    """
    result = attempt(
        lambda: download_request("POST", f"/{job_id}/retry", {"request_key": request_key})
    )
    show(result, as_json, display.downloads_show)


@groups["downloads"].command("cancel")
def downloads_cancel(
    job_id: str,
    request_key: Annotated[str, typer.Option(help="Stable request key.")],
    as_json: JsonOption = False,
) -> None:
    """Cancel pending work through the running backend.

    **Reads** saved job state. **Writes** a cancellation request; imported files remain.
    **Prints** the job state. Cancellation never deletes library music.
    """
    result = attempt(
        lambda: download_request("POST", f"/{job_id}/cancel", {"request_key": request_key})
    )
    show(result, as_json, display.downloads_show)


@groups["owner"].command("setup-code")
def owner_setup_code(as_json: JsonOption = False) -> None:
    """**Reads** owner state. **Writes** a single-use 15-minute setup code.

    **Prints** the code only to stdout for the operator.
    """
    from crate_digger.app.auth import OwnerAuth

    code = attempt(lambda: OwnerAuth(services().db).setup_code())
    show({"setup_code": code, "expires_in": 900}, as_json, lambda data: data["setup_code"])


@groups["owner"].command("reset-password")
def owner_reset_password(as_json: JsonOption = False) -> None:
    """**Reads** a password from redirected stdin. **Writes** its hash and revokes sessions.

    **Prints** completion status.

    Supply a protected file through stdin. Interactive terminal input and password arguments
    are refused; this command never prompts or echoes the password.
    """
    from crate_digger.app.auth import OwnerAuth

    if sys.stdin.isatty():
        fail("Redirect a protected password file to stdin")
    try:
        metadata = os.fstat(sys.stdin.fileno())
    except (OSError, ValueError):
        metadata = None
    if metadata and stat.S_ISREG(metadata.st_mode) and metadata.st_mode & 0o077:
        fail("Password input files must be private (mode 0600)")
    password = sys.stdin.read(1027).rstrip("\r\n")
    attempt(lambda: OwnerAuth(services().db).change(password=password))
    show({"reset": True}, as_json, lambda _: "Password replaced; all browsers logged out.")
