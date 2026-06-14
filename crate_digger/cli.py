from __future__ import annotations

import json
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any

import typer

from crate_digger.config import load_config
from crate_digger.db import Database
from crate_digger.enums import OutputFormatEnum, TrackSortEnum
from crate_digger.html_reporter import generate_report, open_report
from crate_digger.loaders.tidal import TidalLoader
from crate_digger.extractors.tracklists_1001 import OneThousandOneTracklistsExtractor
from crate_digger.curation.bifrost import OpenAICurator, DryRunCurator, HeuristicCurator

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


def _pipeline(config_path: Path | None, dry_run: bool = False) -> Pipeline:
    config = load_config(config_path)
    db = Database(config.database.path)
    loader = TidalLoader(config.tidal, db)
    
    run_context_json = None
    if config.curation.use_run_context:
        # We need db for run context, but it's simpler to let Pipeline handle context or pass it
        pass
        
    if dry_run:
        curator = DryRunCurator()
    else:
        provider_config = (
            config.google_ai
            if config.curation.provider == "google_ai"
            else config.bifrost
        )
        # Context is loaded dynamically in pipeline, so we pass None here and let pipeline update it? 
        # Actually OpenAICurator takes it in init, so we must load it.
        from crate_digger.pipeline import Pipeline
        # Workaround: just instantiate pipeline, get context, then set curator
        p = Pipeline(config, loader=loader)
        run_context_json = p.curation_context_json() if config.curation.use_run_context else None
        curator = OpenAICurator(provider_config, run_context_json=run_context_json)
        p.curator = curator
        return p
        
    return Pipeline(config, loader=loader, curator=curator)


@app.command("init-db")
def init_db(config: Path | None = None) -> None:
    """Create or migrate the local SQLite database used by the app."""
    pipeline = _pipeline(config)
    pipeline.init_db()
    typer.echo("Initialised database")


@app.command("scan-library")
def scan_library_cmd(config: Path | None = None) -> None:
    """Scan the configured music folder and upsert owned tracks into the local database."""
    cfg = load_config(config)
    if not cfg.library.music_path.exists():
        typer.echo(f"Music path does not exist: {cfg.library.music_path}")
        raise typer.Exit(code=1)
    count = Pipeline(cfg).scan_library()
    typer.echo(f"Scanned {count} library tracks")


@app.command("import-rekordbox")
def import_rekordbox(config: Path | None = None) -> None:
    """Import Rekordbox tracks and rebuild artist-priority scores from the configured source."""
    cfg = load_config(config)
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
    cfg = load_config(config)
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
    cfg = load_config(config)
    cfg.playwright.headless = False
    if anchors is not None:
        cfg.tracklists_1001.max_anchor_artists = anchors
    if anchor_backfill is not None:
        cfg.tracklists_1001.max_anchor_backfill_artists = anchor_backfill
    if min_anchor_priority is not None:
        cfg.tracklists_1001.min_anchor_priority = min_anchor_priority
    if sets_per_anchor is not None:
        cfg.tracklists_1001.max_tracklists_per_search = sets_per_anchor
    if max_age_days is not None:
        cfg.tracklists_1001.max_tracklist_age_days = max_age_days
    if skip_undated:
        cfg.tracklists_1001.skip_undated_tracklists = True
    if include_known:
        cfg.tracklists_1001.skip_known_tracklists = False
    if ignore_anchor_cooldown:
        cfg.tracklists_1001.respect_anchor_cooldown = False
    if no_captcha_pause:
        cfg.tracklists_1001.pause_for_captcha = False
    pipeline = Pipeline(cfg)
    count, stats = pipeline.extract_1001tracklists_with_stats(progress=_extract_progress)
    _emit_extract_summary(count, stats)


@app.command("extract-fixture")
def extract_fixture(fixture: Path, config: Path | None = None) -> None:
    """Parse a saved 1001tracklists HTML fixture and insert discoveries into the local database."""
    count = _pipeline(config).extract_fixture(str(fixture), source_url=f"fixture://{fixture.name}")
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
    """Evaluate pending candidates with Bifrost or the dry-run curator.

    Examples:
      crate-digger curate --dry-run
      crate-digger curate --limit 25
      crate-digger curate --limit 10 --no-run-context
    """
    cfg = load_config(config)
    if no_run_context:
        cfg.curation.use_run_context = False
    results = Pipeline(cfg).curate(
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
    cfg = load_config(config)
    if no_run_context:
        cfg.curation.use_run_context = False
    results = Pipeline(cfg).curate(
        dry_run=dry_run,
        limit=limit,
        recurate_rejected=True,
        progress=None if quiet else _curation_progress,
    )
    _emit_curation_summary(results)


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
        help="Cap how many candidates can be curated after extraction and previewing.",
    ),
    candidate_preview: int = typer.Option(
        20,
        help="Show this many pending candidates in the preview table before curation.",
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
        help="Maximum new set pages to load per productive anchor artist.",
    ),
    include_reported: bool = typer.Option(
        False,
        "--include-reported",
        help=(
            "Include pending tracks that were recently suppressed because they "
            "appeared in saved candidate reports."
        ),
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
    debug_tidal_lookup: bool = typer.Option(
        False,
        "--debug-tidal-lookup",
        help="Show per-track Tidal lookup progress, misses, and failures.",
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
      crate-digger dig --extract-anchors 10 --extract-backfill 5 --sets-per-anchor 1
    """
    cfg = load_config(config)
    cfg.playwright.headless = False
    cfg.tracklists_1001.max_anchor_artists = extract_anchors
    cfg.tracklists_1001.max_anchor_backfill_artists = extract_backfill
    cfg.tracklists_1001.max_tracklists_per_search = sets_per_anchor
    if no_run_context:
        cfg.curation.use_run_context = False
    if no_captcha_pause:
        cfg.tracklists_1001.pause_for_captcha = False
    if ignore_anchor_cooldown:
        cfg.tracklists_1001.respect_anchor_cooldown = False
    pipeline = Pipeline(cfg)
    db = Database(cfg.database.path)
    summary: dict[str, int] = {}

    print_line("[bold]DJ Crate Digger[/bold]")

    emit_section(1, "Scanning library")
    scanned = pipeline.scan_library()
    summary["scanned"] = scanned
    emit_success(f"Scanned {scanned} local tracks")

    emit_section(2, "Importing rekordbox")
    imported = pipeline.import_rekordbox()
    summary["rekordbox_imported"] = imported
    emit_success(f"Imported {imported} rekordbox tracks")

    emit_section(3, "Extracting 1001tracklists")
    if skip_extract:
        summary["extracted"] = 0
        emit_success("Skipped extraction")
    else:
        emit_success("Browser: headed")
        emit_success(
            f"Productive anchors: {extract_anchors}; backfill: {extract_backfill}; "
            f"max searched artists: {extract_anchors + extract_backfill}; "
            f"sets per anchor: {sets_per_anchor}"
        )
        if cfg.tracklists_1001.respect_anchor_cooldown:
            emit_success(
                "Anchor cooldown: enabled "
                f"(empty {cfg.tracklists_1001.anchor_cooldown_empty_hours}h, "
                f"productive {cfg.tracklists_1001.anchor_cooldown_productive_hours}h)"
            )
        extracted, extract_stats = pipeline.extract_1001tracklists_with_stats(
            progress=_extract_progress
        )
        summary["extracted"] = extracted
        _emit_extract_summary(extracted, extract_stats)

    emit_section(4, "Pruning unknown IDs")
    db.init()
    pruned = db.prune_unknown_candidates()
    summary["pruned_unknowns"] = pruned
    emit_success(f"Pruned {pruned} unknown candidates")

    emit_section(5, "Source summary")
    source_rows = [
        {"metric": key, "value": value}
        for key, value in db.source_summary(recent_days=cfg.curation.discovery_recent_days).items()
    ]
    source_rows.insert(0, {"metric": "window_days", "value": cfg.curation.discovery_recent_days})
    emit_rows(source_rows, "table", title="Source Summary", caption=_report_caption(cfg))

    emit_section(6, "Candidate preview")
    candidate_rows = _candidate_report_rows(
        db,
        cfg,
        "pending",
        candidate_preview,
        "table",
        False,
        include_reported,
    )
    emit_rows(candidate_rows, "table", title="Pending", caption=_report_caption(cfg))

    emit_section(7, "Curating")
    if skip_curate:
        summary["curated"] = 0
        emit_success("Skipped curation")
    else:
        # Resolve the effective report limit, falling back to config if not explicitly provided
        effective_report_limit = (
            report_limit if report_limit is not None else cfg.reports.investigation_limit
        )
        existing_investigation_rows = _investigation_rows(db, cfg, effective_report_limit)
        approved_count = sum(
            1 for row in existing_investigation_rows if row.get("decision") == "approved"
        )

        if approved_count >= effective_report_limit:
            summary["curated"] = 0
            emit_success(
                f"Already have {approved_count} approved tracks for report limit "
                f"{effective_report_limit}; skipped curation"
            )
        else:
            actual_curate_limit = curate_limit or cfg.curation.max_candidates_per_run
            emit_success(
                f"Existing approved tracks: {approved_count}; "
                f"curating up to {actual_curate_limit} candidates"
            )
            results = pipeline.curate(
                dry_run=dry_run,
                limit=actual_curate_limit,
                include_reported=include_reported,
                progress=_curation_progress,
            )
            summary["curated"] = len(results)
            _emit_curation_summary(results)

    emit_section(8, "Looking up Tidal URLs")
    investigation_rows = _investigation_rows(db, cfg, effective_report_limit, details=True)
    tidal_matches = 0
    if skip_tidal_lookup or not cfg.tidal.lookup_during_dig:
        emit_success("Skipped Tidal lookup")
    else:
        candidate_ids = [int(row["candidate_id"]) for row in investigation_rows]
        try:
            tidal_matches = TidalLoader(cfg.tidal, db).lookup_candidates(
                candidate_ids,
                progress=_tidal_lookup_progress,
                force=force_tidal,
            )
            emit_success(f"Matched {tidal_matches} Tidal URLs")
            investigation_rows = _investigation_rows(db, cfg, effective_report_limit, details=True)
        except Exception as error:
            if not cfg.tidal.continue_on_error:
                raise
            emit_success(f"Skipped Tidal lookup: {error}")
    summary["tidal_matched"] = tidal_matches

    emit_section(9, "Saving reports")
    summary["report_tracks"] = len(investigation_rows)
    investigation_report_id: int | None = None
    if no_save_reports:
        emit_success("Skipped report snapshots")
        investigation_snapshot = {
            "id": None,
            "report_type": "investigation-list",
            "title": "Tracks To Investigate",
            "output_format": "table",
            "parameters": {
                "limit": effective_report_limit,
                "window_days": cfg.curation.discovery_recent_days,
            },
            "payload": {"rows": investigation_rows},
            "generated_at": "not saved",
        }
    else:
        investigation_report_id = db.save_report_snapshot(
            "investigation-list",
            "Tracks To Investigate",
            "table",
            {"limit": effective_report_limit, "window_days": cfg.curation.discovery_recent_days},
            {"rows": investigation_rows},
        )
        investigation_snapshot = db.report_snapshot(investigation_report_id)
        emit_success(f"Saved investigation report {investigation_report_id}")
        print_line(f"   View later: crate-digger report-view {investigation_report_id} --details")

    emit_section(10, "Tracks to investigate")
    if investigation_snapshot:
        _render_report_snapshot(investigation_snapshot, "table", details=True)
        if not no_html:
            report_path = generate_report(investigation_rows, db=db)
            emit_success(f"Generated HTML report: {report_path}")
            open_report(report_path)

    emit_section(11, "Done")
    emit_rows(
        [{"metric": key, "value": value} for key, value in summary.items()],
        "table",
        title="Run Summary",
    )


@app.command("tidal-auth")
def tidal_auth(config: Path | None = None) -> None:
    """Authenticate with Tidal and save a reusable local session file."""
    cfg = load_config(config)
    TidalLoader(cfg.tidal, Database(cfg.database.path)).authenticate()
    typer.echo("Saved Tidal session")


@app.command("sync-entities")
def sync_entities(
    config: Path | None = None,
    limit: int = typer.Option(0, help="Number of entities to sync (0 for all)."),
) -> None:
    """Sync artist/selector metadata (URLs, photos) from Tidal."""
    cfg = load_config(config)
    pipeline = Pipeline(cfg)
    synced = pipeline.sync_stale_entities(limit=limit)
    typer.echo(f"Synced {synced} entities.")


@app.command("sync-tidal")
def sync_tidal(config: Path | None = None, dry_run: bool = False) -> None:
    """Sync approved tracks into the configured Tidal review playlist."""
    cfg = load_config(config)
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
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = _investigation_rows(db, cfg, limit, details=True)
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
    summary = _pipeline(config).run(dry_run=dry_run)
    typer.echo(json.dumps(summary, indent=2))


@app.command("demo")
def demo(config: Path | None = None) -> None:
    """Seed a tiny local demo dataset and run dry curation."""
    summary = _pipeline(config).demo()
    typer.echo(json.dumps(summary, indent=2))


@app.command("status")
def status(config: Path | None = None) -> None:
    """Print current database counts without scanning, extracting, or curating anything."""
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    typer.echo(f"Database: {cfg.database.path}")
    typer.echo("Status only reports current state; it does not scan, extract or curate.")
    typer.echo(json.dumps(db.status(), indent=2))


@app.command("prune-unknowns")
def prune_unknowns(config: Path | None = None) -> None:
    """Remove candidate tracks whose title is still an unknown ID placeholder."""
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    count = db.prune_unknown_candidates()
    typer.echo(f"Pruned {count} unknown ID candidates")


@app.command("context-preview")
def context_preview(
    config: Path | None = None,
    output_format: str = ContextOutputFormat,
    save: bool = typer.Option(
        False,
        "--save",
        help="Save the generated context as a report snapshot for later inspection.",
    ),
) -> None:
    """Preview the stable curation context that can be sent before each candidate evaluation."""
    from crate_digger.curation.prompts import SYSTEM_PROMPT

    cfg = load_config(config)
    pipeline = _pipeline(config)
    context = pipeline.curation_context()
    if save:
        db = Database(cfg.database.path)
        db.init()
        report_id = db.save_report_snapshot(
            "context-preview",
            "Curation Context",
            output_format,
            {"window_days": cfg.curation.discovery_recent_days},
            {"context": context},
        )
        print_line(f"Saved report snapshot {report_id}")
    if output_format == "json":
        emit_json(context)
        return
    if output_format == "pretty":
        emit_pretty_json(context)
        return
    if output_format != "table":
        raise typer.BadParameter("context-preview supports table, pretty, or json")
    if output_format == "table":
        emit_section(1, "System Prompt & Core Rules")
        typer.echo(SYSTEM_PROMPT)

        emit_section(2, "Candidate Payload Structure")
        typer.echo("For every individual track in the batch, the agent receives:")
        typer.echo(" - candidate_id, artist, title")
        typer.echo(" - set_count")
        typer.echo(" - selectors (list of DJs who played it)")
        typer.echo(" - tracklist_titles (names of the sets)")
        typer.echo(" - matched_remixers (if any remixer exists in your library)")
        typer.echo(" - artist_priority_score (0-100)\n")

        db = Database(cfg.database.path)
        db.init()
        # Fetch a full batch to show what is actually sent to the agent
        candidate_rows = db.unevaluated_candidates(
            cfg.curation.batch_chunk_size, recent_days=cfg.curation.candidate_recent_days
        )
        if candidate_rows:
            from crate_digger.models import CandidatePayload

            payloads = []
            for row in candidate_rows:
                signal = db.candidate_signal(
                    row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
                )
                payload = CandidatePayload.from_db_row(
                    row,
                    signal,
                    db.get_artist_priority(row["artist"]),
                )
                payloads.append(payload.__dict__)

            typer.echo(f"Full Batch Candidate Payload (Size: {len(payloads)}):")
            emit_pretty_json(payloads)
            typer.echo("\n")

        emit_section(3, "Dynamic Library Context (Appended to prompt)")

    rows = [
        {"section": "source_summary", "items": len(context["source_summary"])},
        {"section": "top_selectors", "items": len(context["top_selectors"])},
        {"section": "top_trends", "items": len(context["top_trends"])},
        {
            "section": "top_artists",
            "items": len(context["collection_profile"]["top_artists"]),
        },
        {
            "section": "top_played_tracks",
            "items": len(context["collection_profile"]["top_played_tracks"]),
        },
        {
            "section": "recent_approved_examples",
            "items": len(context["recent_examples"]["approved"]),
        },
        {
            "section": "recent_rejected_examples",
            "items": len(context["recent_examples"]["rejected"]),
        },
    ]
    emit_rows(rows, output_format, title="Dynamic Context Data")


@app.command("reports")
def reports(config: Path | None = None, limit: int = 50, output_format: str = OutputFormat) -> None:
    """List saved report snapshots that can be reopened later with report-view."""
    cfg = load_config(config)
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
        for row in db.report_snapshot_rows(limit)
    ]
    emit_rows(rows, output_format, title="Saved Reports")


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
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    snapshot = db.report_snapshot(report_id)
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
        print_line(f"      extraction stopped: {payload.get('reason')}")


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
    db = Database(load_config(config).database.path)
    db.init()
    emit_rows(db.anchor_search_check_rows(source, limit), output_format, title="Anchor Checks")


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
    include_reported: bool = False,
) -> None:
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = _candidate_report_rows(db, cfg, status, limit, output_format, details, include_reported)
    if save:
        snapshot_rows = _candidate_report_rows(
            db, cfg, status, limit, "json", True, include_reported
        )
        report_id = db.save_report_snapshot(
            "candidates",
            status.title(),
            output_format,
            {
                "status": status,
                "limit": limit,
                "details": details,
                "window_days": cfg.curation.discovery_recent_days,
                "include_reported": include_reported,
            },
            {"rows": snapshot_rows},
        )
        print_line(f"Saved report snapshot {report_id}")
    if output_format == "table" and details:
        emit_cards(rows, label=status)
        return
    emit_rows(rows, output_format, title=status.title(), caption=_report_caption(cfg))


def _investigation_rows(
    db: Database, cfg: Any, limit: int, details: bool = False
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    approved_rows = db.candidate_report_rows(
        "approved",
        limit,
        recent_days=cfg.curation.discovery_recent_days,
        suppress_reported_days=cfg.reports.suppress_recently_reported_days,
    )
    for row in approved_rows:
        signal = db.candidate_signal(
            row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
        )
        rows.append(_investigation_row(row, signal, "approved", details))
    if len(rows) < limit:
        pending_rows = db.unevaluated_candidates(
            limit - len(rows),
            recent_days=cfg.curation.discovery_recent_days,
            suppress_reported_days=cfg.reports.suppress_recently_reported_days,
        )
        for row in pending_rows:
            signal = db.candidate_signal(
                row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
            )
            rows.append(_investigation_row(row, signal, "pending", details))
    for index, row in enumerate(rows[:limit], start=1):
        row["rank"] = index
    return rows[:limit]


def _investigation_row(
    row: Any, signal: dict[str, object], decision: str, details: bool
) -> dict[str, Any]:
    score = _row_value(row, "score")
    sets = int(signal["set_count"])
    selectors = signal["selectors"]
    reason = _row_value(row, "reason") or ""
    why = _investigation_why(
        score, sets, selectors, str(signal["matched_remixers_summary"]), reason
    )
    output = {
        "rank": 0,
        "candidate_id": row["id"],
        "score": score,
        "sets": sets,
        "artist": row["artist"],
        "title": row["title"],
        "why": why,
        "decision": decision,
        "selectors": selectors,
        "album_art_url": _row_value(row, "album_art_url"),
        "tidal_track_id": _row_value(row, "tidal_track_id"),
        "tracklists": signal["tracklists"],
    }
    tidal_url = _row_value(row, "tidal_url")
    tidal_artist = _row_value(row, "tidal_artist")
    tidal_title = _row_value(row, "tidal_title")
    tidal_match = " - ".join(str(part) for part in [tidal_artist, tidal_title] if part)
    tidal_match_score = _row_value(row, "tidal_match_score")
    if details:
        output.update(
            {
                "canonical_key": row["canonical_key"],
                "tidal_url": tidal_url,
                "tidal_match": tidal_match,
                "tidal_match_score": tidal_match_score,
                "selectors": selectors,
                "affinity": signal["matched_remixers_summary"],
                "genres": signal["genres_summary"],
                "reason": reason,
            }
        )
    return output


def _investigation_why(score: Any, sets: int, selectors: str, affinity: str, reason: str) -> str:
    parts: list[str] = []
    if score is not None:
        parts.append(f"Approved {score}")
    if sets:
        parts.append(f"{sets} sets")
    if affinity:
        parts.append(f"affinity: {affinity}")
    if selectors:
        parts.append(f"selectors: {selectors}")
    return "; ".join(parts)


def _candidate_report_rows(
    db: Database,
    cfg: Any,
    status: str,
    limit: int,
    output_format: str,
    details: bool,
    include_reported: bool = False,
) -> list[dict[str, Any]]:
    try:
        source_rows = (
            db.candidate_report_rows(status, limit, recent_days=cfg.curation.discovery_recent_days)
            if status != "pending"
            else db.unevaluated_candidates(
                limit,
                recent_days=cfg.curation.discovery_recent_days,
                suppress_reported_days=(
                    None if include_reported else cfg.reports.suppress_recently_reported_days
                ),
            )
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    rows = []
    for index, row in enumerate(source_rows, start=1):
        signal = db.candidate_signal(
            row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
        )
        decision = "pending"
        approved = _row_value(row, "approved")
        if approved is not None:
            decision = "approved" if approved else "rejected"
        tidal_url = _row_value(row, "tidal_url")
        tidal_artist = _row_value(row, "tidal_artist")
        tidal_title = _row_value(row, "tidal_title")
        tidal_match = " - ".join(str(p) for p in [tidal_artist, tidal_title] if p)
        tidal_match_score = _row_value(row, "tidal_match_score")
        detail_row = {
            "rank": index,
            "canonical_key": row["canonical_key"],
            "decision": decision,
            "score": _row_value(row, "score"),
            "sets": signal["set_count"],
            "discoveries": _row_value(row, "discoveries") or row["discovery_count"],
            "tidal_url": tidal_url,
            "tidal_match": tidal_match,
            "tidal_match_score": tidal_match_score,
            "selectors": signal["selectors_summary"],
            "affinity": signal["matched_remixers_summary"],
            "artist": row["artist"],
            "title": row["title"],
            "reason": _row_value(row, "reason"),
            "tracklists": signal["tracklists"],
            "genres": signal["genres_summary"],
            "album_art_url": _row_value(row, "album_art_url"),
        }
        if output_format == "table" and not details:
            detail_row = {
                "rank": detail_row["rank"],
                "score": detail_row["score"],
                "sets": detail_row["sets"],
                "artist": detail_row["artist"],
                "title": detail_row["title"],
                "tidal_url": detail_row["tidal_url"],
                "selectors": detail_row["selectors"],
                "affinity": detail_row["affinity"],
            }
        rows.append(detail_row)
    return rows


def _row_value(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (IndexError, KeyError):
        return None


def _trend_report(
    config: Path | None, limit: int, output_format: str, details: bool, save: bool
) -> None:
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = _trend_report_rows(db, cfg, limit, output_format, details)
    if save:
        snapshot_rows = _trend_report_rows(db, cfg, limit, "json", True)
        report_id = db.save_report_snapshot(
            "trends",
            "Trends",
            output_format,
            {"limit": limit, "details": details, "window_days": cfg.curation.discovery_recent_days},
            {"rows": snapshot_rows},
        )
        print_line(f"Saved report snapshot {report_id}")
    if output_format == "table" and details:
        emit_cards(rows, label="trend")
        return
    emit_rows(rows, output_format, title="Trends", caption=_report_caption(cfg))


def _trend_report_rows(
    db: Database, cfg: Any, limit: int, output_format: str, details: bool
) -> list[dict[str, Any]]:
    rows = []
    for index, row in enumerate(
        db.trend_rows(limit, recent_days=cfg.curation.discovery_recent_days), start=1
    ):
        signal = db.candidate_signal(
            row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
        )
        decision = "pending"
        if row["approved"] is not None:
            decision = "approved" if row["approved"] else "rejected"
        detail_row = {
            "rank": index,
            "canonical_key": row["canonical_key"],
            "sets": row["sets"],
            "discoveries": row["discoveries"],
            "decision": decision,
            "score": row["score"],
            "selectors": signal["selectors_summary"],
            "affinity": signal["matched_remixers_summary"],
            "artist": row["artist"],
            "title": row["title"],
            "reason": row["reason"],
            "tracklists": signal["tracklists"],
            "genres": signal["genres_summary"],
        }
        if output_format == "table" and not details:
            detail_row = {
                "rank": detail_row["rank"],
                "score": detail_row["score"],
                "sets": detail_row["sets"],
                "artist": detail_row["artist"],
                "title": detail_row["title"],
                "selectors": detail_row["selectors"],
                "affinity": detail_row["affinity"],
            }
        rows.append(detail_row)
    return rows


def _report_caption(cfg: Any) -> str:
    return f"Window: last {cfg.curation.discovery_recent_days} discovery days"


@app.command("source-summary")
def source_summary(
    config: Path | None = None,
    output_format: str = OutputFormat,
    save: bool = typer.Option(
        False,
        "--save",
        help="Save this summary as a report snapshot for later review.",
    ),
) -> None:
    """Summarise discovery volume, set coverage, and recent-window counts."""
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = [
        {"metric": key, "value": value}
        for key, value in db.source_summary(recent_days=cfg.curation.discovery_recent_days).items()
    ]
    rows.insert(0, {"metric": "window_days", "value": cfg.curation.discovery_recent_days})
    if save:
        report_id = db.save_report_snapshot(
            "source-summary",
            "Source Summary",
            output_format,
            {"window_days": cfg.curation.discovery_recent_days},
            {"rows": rows},
        )
        print_line(f"Saved report snapshot {report_id}")
    emit_rows(rows, output_format, title="Source Summary", caption=_report_caption(cfg))


@app.command("trends")
def trends(
    config: Path | None = None,
    limit: int = 50,
    output_format: str = OutputFormat,
    details: bool = typer.Option(
        False,
        "--details",
        help="Show each trend as an expanded card instead of a compact table row.",
    ),
    save: bool = typer.Option(
        False,
        "--save",
        help="Save this trend report as a snapshot for later review.",
    ),
) -> None:
    """Show the strongest recent discovery trends within the configured discovery window."""
    _trend_report(config, limit, output_format, details, save)


@app.command("candidates")
def candidates(
    config: Path | None = None,
    limit: int = 50,
    output_format: str = OutputFormat,
    details: bool = typer.Option(
        False,
        "--details",
        help="Show each pending candidate as an expanded card instead of a compact table row.",
    ),
    save: bool = typer.Option(
        False,
        "--save",
        help="Save this pending-candidate report as a snapshot for later review.",
    ),
    include_reported: bool = typer.Option(
        False,
        "--include-reported",
        help=(
            "Include pending tracks that were recently suppressed because they "
            "appeared in saved candidate reports."
        ),
    ),
) -> None:
    """List pending candidates that have not yet been curated."""
    _candidate_report("pending", config, limit, output_format, details, save, include_reported)


@app.command("evaluations")
def evaluations(
    config: Path | None = None,
    limit: int = 50,
    output_format: str = OutputFormat,
    details: bool = typer.Option(
        False,
        "--details",
        help="Show each evaluated candidate as an expanded card instead of a compact table row.",
    ),
    save: bool = typer.Option(
        False,
        "--save",
        help="Save this evaluated-candidate report as a snapshot for later review.",
    ),
) -> None:
    """List all candidates that already have an approval or rejection decision."""
    _candidate_report("evaluated", config, limit, output_format, details, save)


@app.command("approved")
def approved(
    config: Path | None = None,
    limit: int = 50,
    output_format: str = OutputFormat,
    details: bool = typer.Option(
        False,
        "--details",
        help="Show each approved candidate as an expanded card instead of a compact table row.",
    ),
    save: bool = typer.Option(
        False,
        "--save",
        help="Save this approved-candidate report as a snapshot for later review.",
    ),
    lookup_tidal_urls: bool = typer.Option(
        False,
        "--lookup-tidal",
        help="Refresh missing Tidal matches for the approved rows before rendering the report.",
    ),
) -> None:
    """List approved candidates, optionally refreshing missing Tidal matches first."""
    if lookup_tidal_urls:
        cfg = load_config(config)
        db = Database(cfg.database.path)
        db.init()
        approved_rows = db.candidate_report_rows(
            "approved", limit, recent_days=cfg.curation.discovery_recent_days
        )
        candidate_ids = [int(row["id"]) for row in approved_rows]
        try:
            matched = TidalLoader(cfg.tidal, db).lookup_candidates(
                candidate_ids, progress=_tidal_lookup_progress
            )
            typer.echo(f"Tidal lookup matched {matched} tracks")
        except Exception as error:
            typer.echo(f"Tidal lookup skipped: {error}")
    _candidate_report("approved", config, limit, output_format, details, save)


@app.command("rejected")
def rejected(
    config: Path | None = None,
    limit: int = 50,
    output_format: str = OutputFormat,
    details: bool = typer.Option(
        False,
        "--details",
        help="Show each rejected candidate as an expanded card instead of a compact table row.",
    ),
    save: bool = typer.Option(
        False,
        "--save",
        help="Save this rejected-candidate report as a snapshot for later review.",
    ),
) -> None:
    """List rejected candidates within the current discovery window."""
    _candidate_report("rejected", config, limit, output_format, details, save)


@app.command("rekordbox-summary")
def rekordbox_summary(config: Path | None = None, output_format: str = OutputFormat) -> None:
    """Summarise imported Rekordbox track counts, artist counts, plays, and ratings."""
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    summary = db.rekordbox_summary()
    rows = [{"metric": key, "value": value} for key, value in summary.items()]
    emit_rows(rows, output_format, title="rekordbox Summary")


@app.command("artist-priority")
def artist_priority(
    config: Path | None = None,
    limit: int = 50,
    output_format: str = OutputFormat,
) -> None:
    """Show the current ranked anchor artists derived from recent Rekordbox additions."""
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    rows = [
        {
            "rank": index,
            "artist": row["display_artist"],
            "score": row["priority_score"],
            "tracks": row["track_count"],
            "last_added": row["newest_added"],
            "plays": row["total_plays"],
            "rated": row["rated_tracks"],
        }
        for index, row in enumerate(db.artist_priority_rows(limit), start=1)
    ]
    emit_rows(rows, output_format, title="Artist Priority")


@app.command("tracks")
def tracks(
    config: Path | None = None,
    sort: str = typer.Option(
        "date-added",
        help="Sort imported Rekordbox tracks by date-added, year, plays, or artist.",
    ),
    limit: int = 100,
    output_format: str = OutputFormat,
) -> None:
    """List imported Rekordbox tracks from the local database."""
    cfg = load_config(config)
    db = Database(cfg.database.path)
    db.init()
    try:
        rows = [
            {
                "date_added": row["date_added"],
                "year": row["year"],
                "plays": row["play_count"],
                "rating": row["rating"],
                "artist": row["artist"],
                "title": row["title"],
                "genre": row["genre"],
                "key": row["key"],
            }
            for row in db.rekordbox_track_rows(sort, limit)
        ]
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    emit_rows(rows, output_format, title="rekordbox Tracks")


if __name__ == "__main__":
    app()
