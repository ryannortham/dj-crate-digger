from typing import Any, cast

from crate_digger.curation.errors import CurationProviderFailure
from crate_digger.events import WorkflowObserver
from crate_digger.html_reporter import generate_report
from crate_digger.observability import RecordingWorkflowObserver
from crate_digger.pipeline import Pipeline
from crate_digger.reporting import investigation_rows


class DigOptions:
    def __init__(self, **kwargs):
        self.dry_run = kwargs.get("dry_run", False)
        self.skip_extract = kwargs.get("skip_extract", False)
        self.skip_curate = kwargs.get("skip_curate", False)
        self.curate_limit = kwargs.get("curate_limit")
        self.report_limit = kwargs.get("report_limit")
        self.extract_anchors = kwargs.get("extract_anchors", 10)
        self.extract_backfill = kwargs.get("extract_backfill", 5)
        self.sets_per_anchor = kwargs.get("sets_per_anchor", 1)
        self.no_save_reports = kwargs.get("no_save_reports", False)
        self.skip_tidal_lookup = kwargs.get("skip_tidal_lookup", False)
        self.force_tidal = kwargs.get("force_tidal", False)
        self.no_html = kwargs.get("no_html", False)
        self.selectors = kwargs.get("selectors", [])
        self.plan_id = kwargs.get("plan_id")


class WorkflowRunner:
    def __init__(self, pipeline: Pipeline, observer: WorkflowObserver):
        self.config = pipeline.config
        self.pipeline = pipeline
        self.db = pipeline.db
        self.observer = RecordingWorkflowObserver(observer, self.db)

    def run_dig(self, options: DigOptions) -> dict[str, Any]:
        if options.dry_run:
            with self.db.ephemeral_copy() as dry_run_db:
                original_db = self.pipeline.db
                original_loader_db = self.pipeline.loader.db if self.pipeline.loader else None
                original_enricher_db = self.pipeline.enricher.db
                soundcloud = getattr(self.pipeline, "soundcloud", None)
                original_soundcloud_db = soundcloud.db if soundcloud else None
                self.pipeline.db = dry_run_db
                if self.pipeline.loader:
                    self.pipeline.loader.db = dry_run_db
                self.pipeline.enricher.db = dry_run_db
                if soundcloud:
                    soundcloud.db = dry_run_db
                self.db = dry_run_db
                original_observer_db = self.observer.db
                self.observer.db = dry_run_db
                try:
                    return self._run_dig_with_status(options)
                finally:
                    self.pipeline.db = original_db
                    if self.pipeline.loader and original_loader_db:
                        self.pipeline.loader.db = original_loader_db
                    self.pipeline.enricher.db = original_enricher_db
                    if soundcloud and original_soundcloud_db:
                        soundcloud.db = original_soundcloud_db
                    self.db = original_db
                    self.observer.db = original_observer_db
        return self._run_dig_with_status(options)

    def _run_dig_with_status(self, options: DigOptions) -> dict[str, Any]:
        plan = self.db.plans.get(options.plan_id) if options.plan_id is not None else None
        if options.plan_id is not None and plan is None:
            raise ValueError("Discovery plan not found")
        run_id = (
            self.db.plans.start_run(options.plan_id)
            if options.plan_id is not None
            else self.db.candidates.start_dig_run()
        )
        self.observer.bind_run(run_id, options.plan_id)
        try:
            summary = (
                self._run_dig(options, run_id, plan)
                if plan is not None
                else self._run_dig(options, run_id)
            )
        except KeyboardInterrupt:
            self._finish_run(options.plan_id, run_id, "aborted", "Interrupted by user")
            self.observer.finish_run(
                "aborted",
                {"run_id": run_id, "status": "aborted", "message": "Interrupted by user"},
            )
            raise
        except Exception as error:
            self._finish_run(options.plan_id, run_id, "failed", str(error))
            self.observer.finish_run(
                "failed",
                {"run_id": run_id, "status": "failed", "message": str(error)},
            )
            raise
        status = "completed_with_warnings" if summary.get("warnings") else "completed"
        summary["status"] = status
        message = "; ".join(
            str(warning.get("message", warning)) for warning in summary.get("warnings", [])
        )[:2000]
        self._finish_run(options.plan_id, run_id, status, message)
        self.observer.finish_run(status, summary)
        return summary

    def _finish_run(self, plan_id: int | None, run_id: int, status: str, message: str = "") -> None:
        if plan_id is not None:
            self.db.plans.finish_run(plan_id, run_id, status, message)
        else:
            self.db.candidates.finish_dig_run(run_id, status, message)

    def _run_dig(
        self,
        options: DigOptions,
        run_id: int,
        plan: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        summary: dict[str, Any] = {}
        pending_anchor_checks: list[dict[str, object]] = []
        cfg = self.config
        summary["run_id"] = run_id
        if options.plan_id is not None:
            summary["plan_id"] = options.plan_id

        # 1. Scanning library
        self.observer.on_section_start(1, "Scanning library")
        scanned = self.pipeline.scan_library()
        summary["scanned"] = scanned
        self.observer.on_success(f"Scanned {scanned} local tracks")

        # 2. Importing rekordbox
        self.observer.on_section_start(2, "Importing rekordbox")
        imported = self.pipeline.import_rekordbox()
        summary["rekordbox_imported"] = imported
        self.observer.on_success(f"Imported {imported} rekordbox tracks")

        # 3. Extracting 1001tracklists
        self.observer.on_section_start(3, "Extracting 1001tracklists")
        if options.skip_extract:
            summary["extracted"] = 0
            self.observer.on_success("Skipped extraction")
        else:
            self.observer.on_success("Browser: headed")
            self.observer.on_success(
                f"Productive anchors: {options.extract_anchors}; backfill: {options.extract_backfill}; "  # noqa: E501
                f"max searched artists: {options.extract_anchors + options.extract_backfill}; "
                f"up to {options.sets_per_anchor} new set per source"
            )
            if cfg.tracklists_1001.respect_anchor_cooldown:
                self.observer.on_success(
                    "Anchor cooldown: enabled "
                    f"(empty {cfg.tracklists_1001.anchor_cooldown_empty_hours}h, "
                    f"productive {cfg.tracklists_1001.anchor_cooldown_productive_hours}h)"
                )
            extracted, extract_stats = self.pipeline.extract_1001tracklists_with_stats(
                progress=self.observer.on_extract_progress,
                extract_anchors=options.extract_anchors,
                extract_backfill=options.extract_backfill,
                sets_per_anchor=options.sets_per_anchor,
                selectors=options.selectors,
                run_id=run_id,
                plan=plan,
                persist_anchor_checks=False,
            )
            summary["extracted"] = extracted
            pending_anchor_checks = list(extract_stats.artist_checks or [])
            self.observer.on_extract_summary(extracted, extract_stats)

        # 4. Pruning unknown IDs
        self.observer.on_section_start(4, "Pruning unknown IDs")
        self.db.init()
        pruned = 0 if options.dry_run else self.db.candidates.prune_unknown_candidates()
        summary["pruned_unknowns"] = pruned
        self.observer.on_success(f"Pruned {pruned} unknown candidates")

        pruned_stale = (
            0
            if options.dry_run
            else self.db.candidates.prune_stale_candidates(
                threshold_days=cfg.reports.queue_auto_dismiss_days,
            )
        )
        if pruned_stale > 0:
            summary["pruned_stale"] = pruned_stale
            self.observer.on_success(
                f"Auto-dismissed {pruned_stale} unreviewed candidates older than {cfg.reports.queue_auto_dismiss_days} days"
            )

        # 5. Run summary
        self.observer.on_section_start(5, "Source summary")
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(DISTINCT d.source_url) AS sets, COUNT(DISTINCT rc.candidate_id) AS candidates
                FROM run_candidates rc
                JOIN discoveries d ON d.candidate_id = rc.candidate_id
                WHERE rc.run_id = ?
                """,
                (run_id,),
            ).fetchone()
        source_rows = [
            {"metric": "new_sets", "value": row["sets"] if row else 0},
            {"metric": "new_candidates", "value": row["candidates"] if row else 0},
        ]
        self.observer.on_table_output(
            source_rows,
            "Source Summary",
            "This dig only",
        )

        # 6. Enriching Metadata
        self.observer.on_section_start(6, "Enriching Metadata")
        if not options.dry_run and cfg.discogs.enabled and cfg.discogs.user_token:
            enriched = self.pipeline.enrich_genres(progress=self.observer.on_enrich_progress)
            summary["enriched"] = enriched
            self.observer.on_success(f"Enriched genres for {enriched} tracks")
        else:
            self.observer.on_success(
                "Metadata enrichment unavailable; missing fields remain explicit"
            )

        # 7. Curating
        self.observer.on_section_start(7, "Curating")
        effective_report_limit = (
            options.report_limit
            if options.report_limit is not None
            else cfg.reports.investigation_limit
        )
        if options.skip_curate:
            summary["curated"] = 0
            summary["curation_status"] = "skipped"
            self.observer.on_success("Skipped curation")
        else:
            self.observer.on_success("Curating this dig's newly discovered candidates")
            try:
                results = self.pipeline.curate(
                    dry_run=options.dry_run,
                    limit=options.curate_limit,
                    run_id=run_id,
                    progress=self.observer.on_curation_progress,
                    taste_intent=(
                        cast(dict[str, Any], plan["taste_intent"])
                        if plan and plan.get("taste_intent")
                        else None
                    ),
                    taste_intent_hash=(
                        str(plan["taste_intent_hash"])
                        if plan and plan.get("taste_intent_hash")
                        else None
                    ),
                )
            except CurationProviderFailure as error:
                warning = {
                    "code": "live_curation_failed",
                    "policy_version": error.policy_version,
                    "cohort_id": error.cohort_id,
                    "message": str(error),
                }
                summary["curated"] = 0
                summary["curation_status"] = "failed"
                summary["warnings"] = [warning]
                summary["tidal_matched"] = 0
                summary["soundcloud_matched"] = 0
                summary["report_tracks"] = 0
                self.observer.on_curation_progress(
                    0,
                    0,
                    "failed",
                    str(error),
                )
                if summary.get("extracted", 0) and pending_anchor_checks:
                    self.db.library.save_anchor_search_checks(
                        "1001tracklists", pending_anchor_checks
                    )
                return summary
            summary["curated"] = len(results)
            summary["curation_status"] = "completed"
            curation_warnings = getattr(self.pipeline, "curation_warnings", [])
            if curation_warnings:
                summary["curation_status"] = "completed_with_warnings"
                summary["warnings"] = list(curation_warnings)
            self.observer.on_curation_summary(results)

        # 8. Looking up Tidal URLs
        self.observer.on_section_start(8, "Looking up Tidal URLs")
        inv_rows = investigation_rows(
            self.db, cfg, effective_report_limit, details=True, run_id=run_id
        )
        tidal_matches = 0
        if options.skip_tidal_lookup or not cfg.tidal.lookup_during_dig:
            self.observer.on_success("Skipped Tidal lookup")
        else:
            candidate_ids = [int(row["candidate_id"]) for row in inv_rows]
            try:
                if not self.pipeline.loader:
                    raise RuntimeError("Loader not injected")
                tidal_matches = self.pipeline.loader.lookup_candidates(
                    candidate_ids,
                    dry_run=options.dry_run,
                    progress=self.observer.on_tidal_lookup_progress,
                    force=options.force_tidal,
                )
                self.observer.on_success(f"Matched {tidal_matches} Tidal URLs")
                inv_rows = investigation_rows(
                    self.db, cfg, effective_report_limit, details=True, run_id=run_id
                )
            except Exception as error:
                if not cfg.tidal.continue_on_error:
                    raise
                self.observer.on_success(f"Skipped Tidal lookup: {error}")
        summary["tidal_matched"] = tidal_matches

        # 9. Resolving source-assisted SoundCloud fallbacks
        self.observer.on_section_start(9, "Looking up SoundCloud fallbacks")
        soundcloud_matches = 0
        if not options.dry_run and cfg.tracklists_1001.soundcloud_lookup_during_dig:
            candidate_ids = [
                int(row["candidate_id"]) for row in inv_rows if not row.get("tidal_track_id")
            ]
            if candidate_ids:
                result = self.pipeline.soundcloud.lookup_candidates(candidate_ids)
                soundcloud_matches = result.matched
                self.observer.on_success(
                    f"Matched {result.matched} SoundCloud tracks; "
                    f"missed {result.missed}; failed {result.failed}"
                )
                inv_rows = investigation_rows(
                    self.db, cfg, effective_report_limit, details=True, run_id=run_id
                )
            else:
                self.observer.on_success("No Tidal misses with SoundCloud references")
        else:
            self.observer.on_success("Skipped SoundCloud lookup")
        summary["soundcloud_matched"] = soundcloud_matches

        # 10. Saving reports
        self.observer.on_section_start(10, "Saving reports")
        summary["report_tracks"] = len(inv_rows)
        investigation_snapshot: dict[str, object] | None = None
        if options.no_save_reports or options.dry_run:
            self.observer.on_success("Skipped report snapshots")
            investigation_snapshot = {
                "id": None,
                "report_type": "investigation-list",
                "title": "Tracks To Investigate",
                "output_format": "table",
                "parameters": {
                    "limit": effective_report_limit,
                    "run_id": run_id,
                },
                "payload": {"rows": inv_rows},
                "generated_at": "not saved",
            }
        else:
            investigation_report_id = self.db.reports.save_report_snapshot(
                "investigation-list",
                "Tracks To Investigate",
                "table",
                {
                    "limit": effective_report_limit,
                    "run_id": run_id,
                },
                {"rows": inv_rows},
            )
            investigation_snapshot = self.db.reports.report_snapshot(investigation_report_id)
            self.observer.on_success(f"Saved investigation report {investigation_report_id}")
            self.observer.on_success(
                f"View later: crate-digger report-view {investigation_report_id} --details"
            )

        # 11. Tracks to investigate
        self.observer.on_section_start(11, "Tracks to investigate")
        if investigation_snapshot:
            if not options.dry_run:
                self.db.recommendations.mark_displayed(
                    [int(row["candidate_id"]) for row in inv_rows]
                )
            self.observer.on_report_snapshot(investigation_snapshot)
            if not options.no_html and not options.dry_run:
                report_path = generate_report(inv_rows, db=self.db)
                self.observer.on_success(f"Generated HTML report: {report_path}")
                summary["report_path"] = str(report_path)

        # Cooldowns become durable only after the complete workflow succeeds. Empty
        # extraction runs intentionally remain retryable.
        if summary.get("extracted", 0) and pending_anchor_checks:
            self.db.library.save_anchor_search_checks("1001tracklists", pending_anchor_checks)

        return summary
