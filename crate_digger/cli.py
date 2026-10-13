from __future__ import annotations

import json
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import typer

from crate_digger.config import AppConfig, build_effective_config
from crate_digger.curation.bifrost import DryRunCurator, StructuredLLMCurator
from crate_digger.db import Database
from crate_digger.events import WorkflowObserver
from crate_digger.loaders.soundcloud import SoundCloudResolver
from crate_digger.loaders.tidal import TidalLoader
from crate_digger.pipeline import Pipeline
from crate_digger.presentation import (
    emit_cards,
    emit_json,
    emit_pretty_json,
    emit_rows,
    emit_section,
    emit_success,
    print_line,
)
from crate_digger.reporting import candidate_report_rows, investigation_rows, report_caption
from crate_digger.workflow import DigOptions, WorkflowRunner

# Suppress DeprecationWarning from tidalapi
warnings.filterwarnings("ignore", category=DeprecationWarning, module="tidalapi")

app = typer.Typer(
    no_args_is_help=True,
    help="Local rekordbox-assisted crate digging workflow for discovery, curation and reporting.",
)
OutputFormat = typer.Option(
    "table",
    "--format",
    help="Render output as a terminal table, CSV, or JSON.",
)
ContextOutputFormat = typer.Option(
    "table",
    "--format",
    help="Render output as a summary table, pretty-printed JSON, or raw JSON.",
)


def _pipeline(
    config: AppConfig,
    dry_run: bool = False,
    *,
    with_curator: bool = False,
) -> Pipeline:
    """Build runtime collaborators from one effective configuration object."""
    db = Database(config.database.path)
    loader = TidalLoader(config.tidal, db)
    if dry_run:
        return Pipeline(config, loader=loader, curator=DryRunCurator())

    if not with_curator:
        return Pipeline(config, loader=loader)

    provider_config = (
        config.google_ai if config.curation.provider == "google_ai" else config.bifrost
    )
    pipeline = Pipeline(config, loader=loader)
    run_context_json = pipeline.curation_context_json() if config.curation.use_run_context else None
    pipeline.curator = StructuredLLMCurator(
        provider_config,
        run_context_json=run_context_json,
        recommendation_score_cutoff=config.curation.recommendation_score_cutoff,
        selector_policy=config.curation.selector_recommendations,
    )
    return pipeline


@app.command("init-db")
def init_db(config: Path | None = None) -> None:
    """Create or migrate the local SQLite database used by the app."""
    pipeline = _pipeline(build_effective_config(config))
    pipeline.init_db()
    typer.echo("Initialised database")


@app.command("scan-library")
def scan_library_cmd(config: Path | None = None) -> None:
    """Scan the configured music folder and upsert owned tracks into the local database."""
    cfg = build_effective_config(config)
    if not cfg.library.music_path.exists():
        typer.echo(f"Music path does not exist: {cfg.library.music_path}")
        raise typer.Exit(code=1)
    count = Pipeline(cfg).scan_library()
    typer.echo(f"Scanned {count} library tracks")


@app.command("import-rekordbox")
def import_rekordbox(config: Path | None = None) -> None:
    """Import Rekordbox tracks and rebuild collection and role evidence."""
    cfg = build_effective_config(config)
    if cfg.rekordbox.source == "master_db" and not cfg.rekordbox.master_db_path.exists():
        typer.echo(f"rekordbox master DB does not exist: {cfg.rekordbox.master_db_path}")
        raise typer.Exit(code=1)
    if cfg.rekordbox.source == "xml" and not cfg.rekordbox.xml_path.exists():
        typer.echo(f"rekordbox XML does not exist: {cfg.rekordbox.xml_path}")
        raise typer.Exit(code=1)
    count = Pipeline(cfg).import_rekordbox()
    typer.echo(f"Imported {count} rekordbox tracks")


@app.command("rekordbox-locate")
def rekordbox_locate(config: Path | None = None, output_format: str = OutputFormat) -> None:
    """Show the configured Rekordbox paths and whether each source file currently exists."""
    cfg = build_effective_config(config)
    master_status = _path_status("master_db", cfg.rekordbox.master_db_path)
    copy_status = _path_status("local_copy", cfg.rekordbox.local_copy_path)
    xml_status = _path_status("xml", cfg.rekordbox.xml_path)
    rows = [
        {
            "source": "configured",
            "path": cfg.rekordbox.source,
            "modified": "",
            "exists": "",
            "note": _rekordbox_freshness_note(master_status, xml_status),
        },
        master_status,
        copy_status,
        xml_status,
    ]
    emit_rows(rows, output_format, title="rekordbox Locations")


@app.command("extract")
def extract(
    source: str = typer.Option(
        "1001tracklists",
        "--source",
        help="Extractor backend to run. Only 1001tracklists is currently supported.",
    ),
    config: Path | None = None,
    anchors: int | None = typer.Option(
        None,
        help="Override how many productive ranked anchor artists to search before stopping.",
    ),
    anchor_backfill: int | None = typer.Option(
        None,
        "--anchor-backfill",
        help="Try this many extra ranked artists when target anchors have no eligible new sets.",
    ),
    min_anchor_priority: float | None = typer.Option(
        None,
        "--min-anchor-priority",
        help="Minimum priority score to consider an artist as an anchor.",
    ),
    sets_per_anchor: int | None = typer.Option(
        None,
        help="Maximum new tracklist pages to load for each productive anchor artist.",
    ),
    max_age_days: int | None = typer.Option(
        None,
        help="Skip tracklists older than this many days when the date can be determined.",
    ),
    skip_undated: bool = typer.Option(
        False,
        "--skip-undated",
        help="Discard search results whose date cannot be parsed instead of loading them anyway.",
    ),
    include_known: bool = typer.Option(
        False,
        "--include-known",
        help="Revisit tracklists already stored in the database instead of skipping known URLs.",
    ),
    ignore_anchor_cooldown: bool = typer.Option(
        False,
        "--ignore-anchor-cooldown",
        help="Ignore recent anchor-search cooldowns and force a fresh search pass.",
    ),
    no_captcha_pause: bool = typer.Option(
        False,
        "--no-captcha-pause",
        help="Do not wait for manual CAPTCHA solving if 1001tracklists triggers a browser check.",
    ),
) -> None:
    """Extract candidate tracks from 1001tracklists using ranked collection artists as anchors.

    Examples:
      crate-digger extract --source 1001tracklists
      crate-digger extract --anchors 25 --anchor-backfill 5 --sets-per-anchor 2
      crate-digger extract --max-age-days 92 --ignore-anchor-cooldown
    """
    if source != "1001tracklists":
        raise typer.BadParameter("Only 1001tracklists is implemented")
    tracklist_overrides = {
        key: value
        for key, value in {
            "max_anchor_artists": anchors,
            "max_anchor_backfill_artists": anchor_backfill,
            "min_anchor_priority": min_anchor_priority,
            "max_tracklists_per_search": sets_per_anchor,
            "max_tracklist_age_days": max_age_days,
            "skip_undated_tracklists": True if skip_undated else None,
            "skip_known_tracklists": False if include_known else None,
            "respect_anchor_cooldown": False if ignore_anchor_cooldown else None,
            "pause_for_captcha": False if no_captcha_pause else None,
        }.items()
        if value is not None
    }
    cfg = build_effective_config(
        config,
        {"playwright": {"headless": False}, "tracklists_1001": tracklist_overrides},
    )
    pipeline = Pipeline(cfg)
    count, stats = pipeline.extract_1001tracklists_with_stats(progress=_extract_progress)
    _emit_extract_summary(count, stats)


@app.command("extract-fixture")
def extract_fixture(fixture: Path, config: Path | None = None) -> None:
    """Parse a saved 1001tracklists HTML fixture and insert discoveries into the local database."""
    count = _pipeline(build_effective_config(config)).extract_fixture(
        str(fixture), source_url=f"fixture://{fixture.name}"
    )
    typer.echo(f"Inserted {count} fixture discoveries")


@app.command("curate")
def curate(
    config: Path | None = None,
    dry_run: bool = False,
    limit: int | None = typer.Option(
        None,
        help="Maximum pending candidates to evaluate in this run.",
    ),
    quiet: bool = typer.Option(
        False,
        help="Hide per-candidate progress lines and only print the final summary.",
    ),
    no_run_context: bool = typer.Option(
        False,
        "--no-run-context",
        help="Disable the shared stable run context that is normally sent before each candidate.",
    ),
) -> None:
    """Evaluate pending candidates with the configured provider or the dry-run curator.

    Examples:
      crate-digger curate --dry-run
      crate-digger curate --limit 25
      crate-digger curate --limit 10 --no-run-context
    """
    cfg = build_effective_config(
        config, {"curation": {"use_run_context": False}} if no_run_context else None
    )
    results = _pipeline(cfg, dry_run=dry_run, with_curator=True).curate(
        dry_run=dry_run,
        limit=limit,
        progress=None if quiet else _curation_progress,
    )
    _emit_curation_summary(results)


@app.command("recurate")
def recurate(
    config: Path | None = None,
    rejected: bool = typer.Option(
        True,
        help="Re-evaluate previously rejected candidates. This is the only supported mode today.",
    ),
    dry_run: bool = False,
    limit: int | None = typer.Option(
        None,
        help="Maximum rejected candidates to re-evaluate in this run.",
    ),
    quiet: bool = typer.Option(
        False,
        help="Hide per-candidate progress lines and only print the final summary.",
    ),
    no_run_context: bool = typer.Option(
        False,
        "--no-run-context",
        help="Disable the shared stable run context that is normally sent before each candidate.",
    ),
) -> None:
    """Re-run curation on rejected candidates after prompt or policy changes."""
    if not rejected:
        raise typer.BadParameter("Only --rejected re-curation is currently supported")
    cfg = build_effective_config(
        config, {"curation": {"use_run_context": False}} if no_run_context else None
    )
    results = _pipeline(cfg, dry_run=dry_run, with_curator=True).curate(
        dry_run=dry_run,
        limit=limit,
        recurate_rejected=True,
        progress=None if quiet else _curation_progress,
    )
    _emit_curation_summary(results)


class CliWorkflowObserver(WorkflowObserver):
    def on_section_start(self, index: int, title: str) -> None:
        emit_section(index, title)

    def on_success(self, message: str) -> None:
        emit_success(message)

    def on_extract_summary(self, extracted: int, stats: Any) -> None:
        _emit_extract_summary(extracted, stats)

    def on_table_output(self, rows: list[dict[str, Any]], title: str, caption: str) -> None:
        emit_rows(rows, "table", title=title, caption=caption)

    def on_curation_summary(self, results: list[Any]) -> None:
        _emit_curation_summary(results)

    def on_report_snapshot(self, snapshot: dict[str, Any]) -> None:
        _render_report_snapshot(snapshot, "table", details=True)

    def on_curation_progress(self, index: int, total: int, status: str, message: str) -> None:
        _curation_progress(index, total, status, message)

    def on_tidal_lookup_progress(self, event: str, payload: dict[str, Any]) -> None:
        _tidal_lookup_progress(event, payload)

    def on_extract_progress(self, event: str, payload: dict[str, Any]) -> None:
        _extract_progress(event, payload)

    def on_enrich_progress(self, index: int, total: int, status: str, candidate: str) -> None:
        if status == "start":
            if index == 0:
                print_line(f"   {candidate}...")
            return
        style = (
            "green" if status == "enriching" else "yellow" if status == "rate_limited" else "red"
        )
        print_line(f"   [cyan][{index}/{total}][/cyan] [{style}]{status}[/] {candidate}")


@app.command("dig")
def dig(
    config: Path | None = None,
    dry_run: bool = False,
    skip_extract: bool = typer.Option(
        False,
        "--skip-extract",
        help=(
            "Skip live 1001tracklists extraction and continue with whatever "
            "discoveries are already stored."
        ),
    ),
    skip_curate: bool = typer.Option(
        False,
        "--skip-curate",
        help="Leave pending candidates unevaluated.",
    ),
    curate_limit: int | None = typer.Option(
        None,
        help="Cap how many candidates can be curated after extraction.",
    ),
    report_limit: int | None = typer.Option(
        None,
        help="Cap the final investigation report to this many approved or pending tracks.",
    ),
    extract_anchors: int = typer.Option(
        10,
        help="Target this many productive anchor artists during extraction for this run.",
    ),
    extract_backfill: int = typer.Option(
        5,
        help="Search this many extra ranked artists if anchors have no eligible new sets.",
    ),
    sets_per_anchor: int = typer.Option(
        1,
        help="Maximum new set pages per productive source. Keeps repeated selector playlists from dominating a dig.",
    ),
    no_run_context: bool = typer.Option(
        False,
        "--no-run-context",
        help="Disable the shared stable run context that is normally sent before each candidate.",
    ),
    no_save_reports: bool = typer.Option(
        False,
        "--no-save-reports",
        help=(
            "Skip saving the final investigation snapshot for later review in reports/report-view."
        ),
    ),
    skip_tidal_lookup: bool = typer.Option(
        False,
        "--skip-tidal-lookup",
        help=(
            "Skip lookup-only Tidal URL enrichment for tracks that make the "
            "final investigation report."
        ),
    ),
    force_tidal: bool = typer.Option(
        False,
        "--force-tidal",
        help="Re-run Tidal lookup even when a cached match already exists for a report track.",
    ),
    no_captcha_pause: bool = typer.Option(
        False,
        "--no-captcha-pause",
        help=(
            "Do not pause for manual browser checks if 1001tracklists triggers CAPTCHA protection."
        ),
    ),
    ignore_anchor_cooldown: bool = typer.Option(
        False,
        "--ignore-anchor-cooldown",
        help="Ignore recent anchor-search cooldowns and force a fresh extraction pass.",
    ),
    no_html: bool = typer.Option(
        False,
        "--no-html",
        help="Skip generating and opening the HTML investigation report at the end of the run.",
    ),
) -> None:
    """Run the guided end-to-end workflow: scan, import, extract, curate, enrich, and report.

    Use --skip-curate to leave pending candidates unevaluated.

    Examples:
      crate-digger dig
      crate-digger dig --skip-extract --skip-curate --dry-run
      crate-digger dig --extract-anchors 10 --extract-backfill 5
    """
    cfg = build_effective_config(
        config,
        {
            "playwright": {"headless": False},
            "tracklists_1001": {
                "max_anchor_artists": extract_anchors,
                "max_anchor_backfill_artists": extract_backfill,
                "max_tracklists_per_search": sets_per_anchor,
                "pause_for_captcha": not no_captcha_pause,
                "respect_anchor_cooldown": not ignore_anchor_cooldown,
            },
            "curation": {"use_run_context": not no_run_context},
        },
    )
    pipeline = _pipeline(cfg, dry_run, with_curator=not skip_curate)
    observer = CliWorkflowObserver()
    runner = WorkflowRunner(pipeline, observer)
    plan_id = None
    if not dry_run:
        plan_id = int(
            str(
                pipeline.create_discovery_plan(
                    extract_anchors,
                    extract_backfill,
                    sets_per_anchor,
                )["id"]
            )
        )

    options = DigOptions(
        plan_id=plan_id,
        dry_run=dry_run,
        skip_extract=skip_extract,
        skip_curate=skip_curate,
        curate_limit=curate_limit,
        report_limit=report_limit,
        extract_anchors=extract_anchors,
        extract_backfill=extract_backfill,
        sets_per_anchor=sets_per_anchor,
        no_save_reports=no_save_reports,
        skip_tidal_lookup=skip_tidal_lookup,
        force_tidal=force_tidal,
        no_html=no_html,
    )

    print_line("[bold]DJ Crate Digger[/bold]")
    summary = runner.run_dig(options)
    report_path = summary.pop("report_path", None)

    emit_section(10, "Done")
    emit_rows(
        [{"metric": key, "value": value} for key, value in summary.items()],
        "table",
        title="Run Summary",
    )

    if report_path:
        from crate_digger.html_reporter import open_report

        open_report(Path(report_path))


@app.command("tidal-auth")
def tidal_auth(config: Path | None = None) -> None:
    """Authenticate with Tidal and save a reusable local session file."""
    cfg = build_effective_config(config)
    TidalLoader(cfg.tidal, Database(cfg.database.path)).authenticate()
    typer.echo("Saved Tidal session")


@app.command("lookup-soundcloud")
def lookup_soundcloud(
    config: Path | None = None,
    backfill: bool = typer.Option(False, "--backfill", help="Revisit current queue pages."),
    force: bool = typer.Option(False, "--force", help="Ignore the one-day retry cooldown."),
) -> None:
    """Resolve 1001Tracklists-associated SoundCloud media for the current queue."""
    cfg = build_effective_config(
        config,
        {"playwright": {"headless": False}, "tracklists_1001": {"pause_for_captcha": True}},
    )
    db = Database(cfg.database.path)
    db.init()
    resolver = SoundCloudResolver(cfg.tracklists_1001, db, cfg.playwright)
    recent_days = cfg.curation.discovery_recent_days
    queue_rows = db.soundcloud.current_queue_candidates(recent_days=recent_days)
    candidate_ids = sorted({int(row["id"]) for row in queue_rows})
    if backfill:
        source_pages = {str(row["source_url"]) for row in queue_rows}
        typer.echo(
            f"Backfilling {len(candidate_ids)} current recommendation tracks "
            f"across {len(source_pages)} source pages"
        )
        result = resolver.backfill(force=force, recent_days=recent_days)
    else:
        result = resolver.lookup_candidates(candidate_ids, force=force)
    typer.echo(
        f"SoundCloud: matched={result.matched} missed={result.missed} "
        f"failed={result.failed} skipped={result.skipped}"
    )


@app.command("sync-entities")
def sync_entities(
    config: Path | None = None,
    limit: int = typer.Option(0, help="Number of entities to sync (0 for all)."),
) -> None:
    """Sync artist/selector metadata (URLs, photos) from Tidal."""
    cfg = build_effective_config(config)
    pipeline = Pipeline(cfg)
    synced = pipeline.sync_stale_entities(limit=limit)
    typer.echo(f"Synced {synced} entities.")


@app.command("sync-tidal")
def sync_tidal(config: Path | None = None, dry_run: bool = False) -> None:
    """Sync approved tracks into the configured Tidal review playlist."""
    cfg = build_effective_config(config)
    count = TidalLoader(cfg.tidal, Database(cfg.database.path)).sync(dry_run=dry_run)
    typer.echo(f"Tidal sync processed {count} tracks")


@app.command("lookup-tidal")
def lookup_tidal(
    config: Path | None = None,
    limit: int = typer.Option(
        50,
        help=(
            "Look up Tidal matches for up to this many tracks from the current investigation list."
        ),
    ),
    dry_run: bool = False,
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Show per-track lookup progress, misses, and score decisions.",
    ),
) -> None:
    """Look up Tidal matches for the current investigation list without syncing a playlist.

    Examples:
      crate-digger lookup-tidal
      crate-digger lookup-tidal --limit 20
      crate-digger lookup-tidal --dry-run --debug
    """
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = investigation_rows(db, cfg, limit, details=True)
    candidate_ids = [int(row["candidate_id"]) for row in rows]
    count = TidalLoader(cfg.tidal, db).lookup_candidates(
        candidate_ids,
        dry_run=dry_run,
        progress=_tidal_lookup_progress if debug else None,
    )
    action = "would process" if dry_run else "matched"
    typer.echo(f"Tidal lookup {action} {count} tracks")


@app.command("run")
def run(config: Path | None = None, dry_run: bool = False) -> None:
    """Run the compact pipeline entrypoint: scan, import, optional extract, then curate."""
    cfg = build_effective_config(config)
    summary = _pipeline(cfg, dry_run=dry_run, with_curator=True).run(dry_run=dry_run)
    typer.echo(json.dumps(summary, indent=2))


@app.command("demo")
def demo(config: Path | None = None) -> None:
    """Seed a tiny local demo dataset and run dry curation."""
    summary = _pipeline(build_effective_config(config), dry_run=True).demo()
    typer.echo(json.dumps(summary, indent=2))


@app.command("status")
def status(config: Path | None = None) -> None:
    """Print current database counts without scanning, extracting, or curating anything."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    typer.echo(f"Database: {cfg.database.path}")
    typer.echo("Status only reports current state; it does not scan, extract or curate.")
    typer.echo(json.dumps(db.status(), indent=2))


@app.command("run-log")
def run_log(
    run_id: int | None = typer.Option(
        None,
        "--run-id",
        help="Run to inspect. Defaults to the most recent run.",
    ),
    config: Path | None = None,
) -> None:
    """Show durable lifecycle events for a dig, including curation failures."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    selected_run_id = run_id if run_id is not None else db.observability.latest_run_id()
    if selected_run_id is None:
        raise typer.BadParameter("No dig runs have been recorded")
    run_record = db.observability.run_record(selected_run_id)
    if run_record is None:
        raise typer.BadParameter(f"Unknown run: {selected_run_id}")
    emit_pretty_json(
        {
            "run": run_record,
            "events": db.observability.run_events(selected_run_id),
        }
    )


@app.command("diagnostics")
def diagnostics(config: Path | None = None) -> None:
    """Print a detailed read-only baseline of migration-sensitive state."""
    cfg = build_effective_config(config)
    snapshot = Database(cfg.database.path).diagnostics.snapshot()
    typer.echo(json.dumps(snapshot, indent=2))


@app.command("prune-unknowns")
def prune_unknowns(config: Path | None = None) -> None:
    """Remove candidate tracks whose title is still an unknown ID placeholder."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    count = db.candidates.prune_unknown_candidates()
    typer.echo(f"Pruned {count} unknown ID candidates")


@app.command("context-preview")
def context_preview(
    config: Path | None = None,
    output_format: str = ContextOutputFormat,
    run_id: int | None = typer.Option(None, "--run-id"),
    cohort_id: int | None = typer.Option(None, "--cohort-id"),
    save: bool = typer.Option(
        False,
        "--save",
        help="Save the generated context as a report snapshot for later inspection.",
    ),
) -> None:
    """Preview the stable curation context that can be sent before each candidate evaluation."""
    from crate_digger.curation.evidence import SCORER_POLICY_VERSION
    from crate_digger.curation.prompts import (
        EVIDENCE_GROUNDED_SCORER_PROMPT,
        SYSTEM_PROMPT,
    )

    cfg = build_effective_config(config)
    if run_id is not None and cohort_id is not None:
        raise typer.BadParameter("Use either --run-id or --cohort-id, not both")
    pipeline = _pipeline(cfg)
    context = cast(dict[str, Any], pipeline.curation_context())
    preview_payload: dict[str, Any] = context
    scorer_preview = (
        cfg.curation.policy == SCORER_POLICY_VERSION
        or cfg.curation.shadow_policy == SCORER_POLICY_VERSION
        or cohort_id is not None
    )
    if scorer_preview:
        try:
            preview_payload = pipeline.evidence_request_preview(
                run_id=run_id,
                cohort_id=cohort_id,
            )
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
    if save:
        db = Database(cfg.database.path)
        db.init()
        report_id = db.reports.save_report_snapshot(
            "context-preview",
            "Curation Context",
            output_format,
            {"window_days": cfg.curation.discovery_recent_days},
            {"context": context, "request": preview_payload},
        )
        print_line(f"Saved report snapshot {report_id}")
    if output_format == "json":
        emit_json(preview_payload)
        return
    if output_format == "pretty":
        emit_pretty_json(preview_payload)
        return
    if output_format != "table":
        raise typer.BadParameter("context-preview supports table, pretty, or json")
    if output_format == "table":
        emit_section(1, "System Prompt & Core Rules")
        typer.echo(EVIDENCE_GROUNDED_SCORER_PROMPT if scorer_preview else SYSTEM_PROMPT)

        emit_section(2, "Candidate Payload Structure")
        if scorer_preview:
            typer.echo(
                "The provider receives complete candidate evidence and returns the final "
                "0-100 score; approval and rank are derived by the application:"
            )
            emit_pretty_json(preview_payload)
            typer.echo("\n")
        else:
            typer.echo("The agent receives one bounded closed cohort with full candidate context:")
            typer.echo(" - candidate_id, artist, title, and the serialized scorecard")
            typer.echo(" - producer/selector/track feedback and baseline score inputs")
            typer.echo(" - typed eligibility, role evidence, circulation, and exposure\n")

        db = Database(cfg.database.path)
        db.init()
        # Fetch a full batch to show what is actually sent to the agent
        candidate_rows = (
            []
            if scorer_preview
            else db.candidates.unevaluated_candidates(
                cfg.curation.effective_provider_batch_size,
                recent_days=cfg.curation.candidate_recent_days,
            )
        )
        if candidate_rows:
            from crate_digger.models import CandidatePayload

            payloads = []
            for row in candidate_rows:
                signal = db.candidates.candidate_signal(
                    row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
                )
                artist_priority = db.library.get_artist_priority(row["artist"])
                feedback = {
                    "track": db.feedback.get_candidate_feedback(row["id"]),
                    "producer": 0,
                    "selector": 0,
                }
                payload = CandidatePayload.from_db_row(dict(row), signal, artist_priority, feedback)
                payload = payload.model_copy(
                    update={
                        "scorecard": db.candidates.candidate_scorecard(
                            row["id"],
                            signal,
                            artist_priority,
                            feedback,
                            taste_profile=cfg.taste_profile.model_dump(),
                        )
                    }
                )
                payloads.append(payload.model_dump(mode="json"))

            typer.echo(f"Full Batch Candidate Payload (Size: {len(payloads)}):")
            emit_pretty_json(payloads)
            typer.echo("\n")

        emit_section(3, "Dynamic Library Context (Appended to prompt)")

    rows = [
        {"section": "source_summary", "items": len(context["source_summary"])},
        {
            "section": "selector_coverage_diagnostics",
            "items": len(context["selector_coverage_diagnostics"]["rows"]),
        },
        {
            "section": "top_artists",
            "items": len(context["collection_profile"]["top_artists"]),
        },
        {
            "section": "top_played_tracks",
            "items": len(context["collection_profile"]["top_played_tracks"]),
        },
        {
            "section": "recent_outcomes",
            "items": len(context["recent_outcomes"]),
        },
    ]
    emit_rows(rows, output_format, title="Dynamic Context Data")


@app.command("reports")
def reports(config: Path | None = None, limit: int = 50, output_format: str = OutputFormat) -> None:
    """List saved report snapshots that can be reopened later with report-view."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = [
        {
            "id": row["id"],
            "generated_at": row["generated_at"],
            "type": row["report_type"],
            "title": row["title"],
            "format": row["output_format"],
            "parameters": row["parameters"],
        }
        for row in db.reports.report_snapshot_rows(limit)
    ]
    emit_rows(rows, output_format, title="Saved Reports")


@app.command("recommendation-report")
def recommendation_report(
    cohort_id: int = typer.Option(..., "--cohort-id"),
    config: Path | None = None,
) -> None:
    """Display persisted alignment, diversity, and exposure metrics for one cohort."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    metrics = db.recommendations.cohort_metrics(cohort_id)
    if metrics is None:
        raise typer.BadParameter(f"Unknown cohort: {cohort_id}")
    emit_pretty_json(metrics)


@app.command("recommendation-replay")
def recommendation_replay(
    cohort_id: int | None = typer.Option(None, "--cohort-id"),
    latest: int = typer.Option(3, "--latest", min=1),
    config: Path | None = None,
) -> None:
    """Replay reporting strictly from immutable cohort and exposure snapshots."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    cohort_ids = (
        [cohort_id] if cohort_id is not None else db.recommendations.latest_cohort_ids(limit=latest)
    )
    reports = []
    for selected_id in cohort_ids:
        try:
            comparison = db.recommendations.replay_comparison(selected_id)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        if comparison is not None:
            reports.append(comparison)
    emit_pretty_json(reports)


@app.command("shadow-report")
def shadow_report(
    latest: int = typer.Option(3, "--latest", min=1),
    config: Path | None = None,
) -> None:
    """Display evidence-grounded shadow cohorts and activation gates."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    reports = [
        metrics
        for cohort_id in db.recommendations.latest_cohort_ids(shadow=True, limit=latest)
        if (metrics := db.recommendations.cohort_metrics(cohort_id)) is not None
    ]
    acceptance = db.recommendations.shadow_activation_assertions(
        cohort_limit=latest,
        minimum_candidates=150,
    )
    emit_pretty_json({"cohorts": reports, "acceptance": acceptance})


@app.command("report-view")
def report_view(
    report_id: int,
    config: Path | None = None,
    output_format: str = ContextOutputFormat,
    details: bool = typer.Option(
        False,
        "--details",
        help="Render saved row-based reports as expanded cards instead of a compact table.",
    ),
) -> None:
    """Open a saved report snapshot by ID."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    snapshot = db.reports.report_snapshot(report_id)
    if not snapshot:
        raise typer.BadParameter(f"Unknown report snapshot: {report_id}")
    _render_report_snapshot(snapshot, output_format, details)


def _render_report_snapshot(
    snapshot: dict[str, Any], output_format: str, details: bool = False
) -> None:
    payload = snapshot["payload"]
    if output_format == "json" or output_format == "pretty":
        emit_json(snapshot)
        return
    if not isinstance(payload, dict):
        raise typer.BadParameter("Saved report payload is not renderable")
    rows = payload.get("rows")
    if isinstance(rows, list):
        if details:
            emit_cards(
                [row for row in rows if isinstance(row, dict)],
                label=str(snapshot["report_type"]),
                field_order=_report_card_field_order(str(snapshot["report_type"])),
                hidden_fields=_report_card_hidden_fields(str(snapshot["report_type"])),
            )
            return
        table_rows = [row for row in rows if isinstance(row, dict)]
        if snapshot["report_type"] == "investigation-list":
            table_rows = [
                {
                    "rank": row.get("rank"),
                    "score": row.get("score"),
                    "sets": row.get("sets"),
                    "artist": row.get("artist"),
                    "title": row.get("title"),
                    "selectors": row.get("selectors"),
                    "affinity": row.get("affinity"),
                    "tracklists": ", ".join([item["title"] for item in row.get("tracklists", [])]),
                    "reason": row.get("reason"),
                    "tidal_url": row.get("tidal_url"),
                }
                for row in table_rows
            ]
        emit_rows(
            table_rows,
            output_format,
            title=str(snapshot["title"]),
            caption=f"Generated: {snapshot['generated_at']}",
        )
        return
    emit_json(snapshot)


def _report_card_field_order(report_type: str) -> tuple[str, ...] | None:
    if report_type == "investigation-list":
        return (
            "rank",
            "score",
            "sets",
            "decision",
            "tidal_url",
            "tidal_match",
            "tidal_match_score",
            "selectors",
            "affinity",
            "tracklists",
            "reason",
        )
    return None


def _report_card_hidden_fields(report_type: str) -> tuple[str, ...]:
    if report_type == "investigation-list":
        return ("why",)
    return ()


def _curation_progress(index: int, total: int, status: str, message: str) -> None:
    if status == "start":
        if index == 0:
            print_line(f"   {message}...")
        return
    style = "green" if status == "approved" else "yellow" if status == "failed" else "red"
    print_line(f"   [cyan][{index}/{total}][/cyan] [{style}]{status}[/] {message}")


def _tidal_lookup_progress(event: str, payload: dict[str, object]) -> None:
    index = payload.get("index", "?")
    total = payload.get("total", "?")
    artist = payload.get("artist", "")
    title = payload.get("title", "")
    prefix = f"   [{index}/{total}] {artist} - {title}"
    if event == "candidate_matched":
        print_line(f"{prefix}: matched ({payload.get('score')})")
    elif event == "candidate_rejected":
        print_line(f"{prefix}: below threshold ({payload.get('score')})")
    elif event == "candidate_miss":
        print_line(f"{prefix}: no match")
    elif event == "candidate_error":
        print_line(f"{prefix}: error {payload.get('error')}")


def _extract_progress(event: str, payload: dict[str, object]) -> None:
    stats = payload.get("stats")
    searched = getattr(stats, "searched_artists", "?")
    artist = payload.get("artist", "")
    if event == "artist_start":
        print_line(f"   [{searched}] Searching {artist}")
    elif event == "set_loaded":
        title = payload.get("title", "Unknown Set")
        print_line(f"      loaded '{title}' ({payload.get('tracks', 0)} tracks)")
    elif event == "artist_done":
        old = payload.get("old", 0)
        known = payload.get("known", 0)
        undated = payload.get("undated", 0)
        skips = []
        if isinstance(old, int) and old > 0:
            skips.append(f"{old} old")
        if isinstance(known, int) and known > 0:
            skips.append(f"{known} known")
        if isinstance(undated, int) and undated > 0:
            skips.append(f"{undated} undated")
        if skips:
            print_line(f"      skipped {', '.join(skips)} sets")
        if payload.get("loaded") == 0:
            print_line("      no eligible new sets")
    elif event == "aborted":
        print_line(f"      [yellow]extraction stopped: {payload.get('reason')}[/]")


def _emit_extract_summary(inserted: int, stats: Any) -> None:
    if stats is None:
        emit_success("Extraction stopped: No stats generated")
        return
    if getattr(stats, "aborted", False):
        emit_success(f"Extraction stopped: {stats.abort_reason}")
    emit_rows(
        [
            {"metric": "cooled_down_artists", "value": getattr(stats, "cooled_down_artists", 0)},
            {"metric": "searched_artists", "value": getattr(stats, "searched_artists", 0)},
            {"metric": "productive_artists", "value": getattr(stats, "productive_artists", 0)},
            {"metric": "loaded_sets", "value": getattr(stats, "loaded_sets", 0)},
            {"metric": "known_sets_skipped", "value": getattr(stats, "skipped_known_sets", 0)},
            {"metric": "old_sets_skipped", "value": getattr(stats, "skipped_old_sets", 0)},
            {"metric": "undated_sets_skipped", "value": getattr(stats, "skipped_undated_sets", 0)},
            {"metric": "inserted_discoveries", "value": inserted},
        ],
        "table",
        title="1001tracklists Summary",
    )


@app.command("anchor-checks")
def anchor_checks(
    config: Path | None = None,
    source: str = typer.Option(
        "1001tracklists",
        "--source",
        help="Extractor source to inspect. Only 1001tracklists is currently supported.",
    ),
    limit: int = typer.Option(30, help="Show this many recent anchor-search checks."),
    output_format: str = typer.Option(
        "table",
        "--format",
        help="Render the anchor-check history as a terminal table, JSON, or CSV.",
    ),
) -> None:
    """Show recent per-artist anchor search outcomes and cooldown history."""
    db = Database(build_effective_config(config).database.path)
    db.init()
    emit_rows(
        db.library.anchor_search_check_rows(source, limit), output_format, title="Anchor Checks"
    )


def _emit_curation_summary(results: list[Any]) -> None:
    approved = [result for result in results if result.decision.approved]
    rejected = [result for result in results if not result.decision.approved]
    print_line(
        f"Curated {len(results)} candidates: [green]{len(approved)} approved[/], "
        f"[red]{len(rejected)} rejected[/]"
    )
    if not approved:
        return
    print_line("[bold]Top approvals[/bold]")
    for result in sorted(approved, key=lambda item: item.decision.score, reverse=True)[:10]:
        print_line(f"- {result.artist} - {result.title} ({result.decision.score})")


def _path_status(source: str, path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"source": source, "path": str(path), "modified": "", "exists": "no", "note": ""}
    modified = datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    return {"source": source, "path": str(path), "modified": modified, "exists": "yes", "note": ""}


def _rekordbox_freshness_note(master_status: dict[str, Any], xml_status: dict[str, Any]) -> str:
    if master_status["exists"] != "yes" or xml_status["exists"] != "yes":
        return ""
    if str(xml_status["modified"]) < str(master_status["modified"]):
        return "xml older than master_db"
    return ""


def _candidate_report(
    status: str,
    config: Path | None,
    limit: int,
    output_format: str,
    details: bool,
    save: bool,
) -> None:
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = candidate_report_rows(db, cfg, status, limit, output_format, details)
    if save:
        snapshot_rows = candidate_report_rows(db, cfg, status, limit, "json", True)
        report_id = db.reports.save_report_snapshot(
            "candidates",
            status.title(),
            output_format,
            {
                "status": status,
                "limit": limit,
                "details": details,
                "window_days": cfg.curation.discovery_recent_days,
            },
            {"rows": snapshot_rows},
        )
        print_line(f"Saved report snapshot {report_id}")
    if output_format == "table" and details:
        emit_cards(rows, label=status)
        return
    emit_rows(rows, output_format, title=status.title(), caption=report_caption(cfg))


@app.command()
def rebuild_entities(config: Path | None = None) -> None:
    """Rebuild all entities and links based on the current config's parsing rules."""
    import json

    from crate_digger.normalise import ARTIST_SPLIT_RE, safe_split_artists
    from crate_digger.track_utils import extract_title_credits, selector_from_tracklist_title

    app_config = build_effective_config(config)
    db = Database(app_config.database.path)
    db.init()

    with db.connect() as conn:
        print("Clearing existing links...")
        conn.execute("DELETE FROM candidate_artists")
        conn.execute("DELETE FROM discovery_selectors")

        print("Rebuilding candidate artists...")
        candidates = conn.execute("SELECT id, artist, title FROM candidate_tracks").fetchall()
        for cand in candidates:
            for part in safe_split_artists(cand["artist"], ARTIST_SPLIT_RE):
                if part.strip():
                    ent_id = db.entities._get_or_create_entity(conn, part.strip())
                    if ent_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO candidate_artists (candidate_id, entity_id, role) VALUES (?, ?, ?)",
                            (cand["id"], ent_id, "primary"),
                        )
            for credit_artist, kind in extract_title_credits(cand["title"]):
                for part in safe_split_artists(credit_artist, ARTIST_SPLIT_RE):
                    if part.strip():
                        ent_id = db.entities._get_or_create_entity(conn, part.strip())
                        if ent_id:
                            conn.execute(
                                "INSERT OR IGNORE INTO candidate_artists (candidate_id, entity_id, role) VALUES (?, ?, ?)",
                                (cand["id"], ent_id, kind),
                            )

        print("Rebuilding discovery selectors...")
        discoveries = conn.execute("SELECT id, context_json FROM discoveries").fetchall()
        for disc in discoveries:
            ctx = json.loads(disc["context_json"])
            tl_title = ctx.get("tracklist_title")
            if tl_title:
                raw_selector = selector_from_tracklist_title(str(tl_title))
                if raw_selector:
                    for part in safe_split_artists(raw_selector, ARTIST_SPLIT_RE):
                        if part.strip():
                            ent_id = db.entities._get_or_create_entity(conn, part.strip())
                            if ent_id:
                                conn.execute(
                                    "INSERT OR IGNORE INTO discovery_selectors (discovery_id, entity_id) VALUES (?, ?)",
                                    (disc["id"], ent_id),
                                )

        # Cleanup orphaned entities
        print("Cleaning up orphaned entities...")
        conn.execute(
            """
            DELETE FROM entities 
            WHERE id NOT IN (SELECT entity_id FROM candidate_artists)
            AND id NOT IN (SELECT entity_id FROM discovery_selectors)
            """
        )
    print("Done!")


@app.command("reset-user-feedback")
def reset_user_feedback(config: Path | None = None) -> None:
    """Clear all user-provided feedback while keeping auto-dismiss events."""
    cfg = build_effective_config(config)
    db = Database(cfg.database.path)
    db.init()

    with db.connect() as conn:
        row = conn.execute(
            "SELECT count(*) as count FROM feedback_events WHERE source='user'"
        ).fetchone()
        count = row["count"]
        if count > 0:
            typer.confirm(f"This will delete {count} user feedback events. Continue?", abort=True)
            conn.execute("DELETE FROM feedback_events WHERE source='user'")
            typer.echo(f"Deleted {count} user feedback events.")
        else:
            typer.echo("No user feedback to clear.")
