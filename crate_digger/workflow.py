from crate_digger.config import AppConfig
from crate_digger.events import WorkflowObserver
from crate_digger.html_reporter import generate_report
from crate_digger.pipeline import Pipeline
from crate_digger.reporting import candidate_report_rows, investigation_rows


class DigOptions:
    def __init__(self, **kwargs):
        self.dry_run = kwargs.get("dry_run", False)
        self.skip_extract = kwargs.get("skip_extract", False)
        self.skip_curate = kwargs.get("skip_curate", False)
        self.curate_limit = kwargs.get("curate_limit")
        self.candidate_preview = kwargs.get("candidate_preview", 20)
        self.report_limit = kwargs.get("report_limit")
        self.extract_anchors = kwargs.get("extract_anchors", 10)
        self.extract_backfill = kwargs.get("extract_backfill", 5)
        self.sets_per_anchor = kwargs.get("sets_per_anchor", 1)
        self.include_reported = kwargs.get("include_reported", False)
        self.no_save_reports = kwargs.get("no_save_reports", False)
        self.skip_tidal_lookup = kwargs.get("skip_tidal_lookup", False)
        self.force_tidal = kwargs.get("force_tidal", False)
        self.no_html = kwargs.get("no_html", False)


class WorkflowRunner:
    def __init__(self, config: AppConfig, pipeline: Pipeline, observer: WorkflowObserver):
        self.config = config
        self.pipeline = pipeline
        self.db = pipeline.db
        self.observer = observer

    def run_dig(self, options: DigOptions) -> dict[str, int]:
        summary: dict[str, int] = {}
        cfg = self.config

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
                f"Productive anchors: {options.extract_anchors}; backfill: {options.extract_backfill}; "
                f"max searched artists: {options.extract_anchors + options.extract_backfill}; "
                f"sets per anchor: {options.sets_per_anchor}"
            )
            if cfg.tracklists_1001.respect_anchor_cooldown:
                self.observer.on_success(
                    "Anchor cooldown: enabled "
                    f"(empty {cfg.tracklists_1001.anchor_cooldown_empty_hours}h, "
                    f"productive {cfg.tracklists_1001.anchor_cooldown_productive_hours}h)"
                )
            if not self.pipeline.extractor:
                raise RuntimeError("Extractor not injected")
            extracted, extract_stats = self.pipeline.extract_1001tracklists_with_stats(
                progress=self.observer.on_extract_progress
            )
            summary["extracted"] = extracted
            self.observer.on_extract_summary(extracted, extract_stats)

        # 4. Pruning unknown IDs
        self.observer.on_section_start(4, "Pruning unknown IDs")
        self.db.init()
        pruned = self.db.candidates.prune_unknown_candidates()
        summary["pruned_unknowns"] = pruned
        self.observer.on_success(f"Pruned {pruned} unknown candidates")

        # 5. Source summary
        self.observer.on_section_start(5, "Source summary")
        source_rows = [
            {"metric": key, "value": value}
            for key, value in self.db.reports.source_summary(
                recent_days=cfg.curation.discovery_recent_days
            ).items()
        ]
        source_rows.insert(
            0, {"metric": "window_days", "value": cfg.curation.discovery_recent_days}
        )
        self.observer.on_table_output(
            source_rows,
            "Source Summary",
            f"Window: last {cfg.curation.discovery_recent_days} discovery days",
        )

        # 6. Candidate preview
        self.observer.on_section_start(6, "Candidate preview")
        candidate_rows = candidate_report_rows(
            self.db,
            cfg,
            "pending",
            options.candidate_preview,
            "table",
            False,
            options.include_reported,
        )
        self.observer.on_table_output(
            candidate_rows,
            "Pending",
            f"Window: last {cfg.curation.discovery_recent_days} discovery days",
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
            self.observer.on_success("Skipped curation")
        else:
            existing_investigation_rows = investigation_rows(self.db, cfg, effective_report_limit)
            approved_count = sum(
                1 for row in existing_investigation_rows if row.get("decision") == "approved"
            )

            if approved_count >= effective_report_limit:
                summary["curated"] = 0
                self.observer.on_success(
                    f"Already have {approved_count} approved tracks for report limit "
                    f"{effective_report_limit}; skipped curation"
                )
            else:
                actual_curate_limit = options.curate_limit or cfg.curation.max_candidates_per_run
                self.observer.on_success(
                    f"Existing approved tracks: {approved_count}; "
                    f"curating up to {actual_curate_limit} candidates"
                )
                results = self.pipeline.curate(
                    dry_run=options.dry_run,
                    limit=actual_curate_limit,
                    include_reported=options.include_reported,
                    progress=self.observer.on_curation_progress,
                )
                summary["curated"] = len(results)
                self.observer.on_curation_summary(results)

        # 8. Looking up Tidal URLs
        self.observer.on_section_start(8, "Looking up Tidal URLs")
        inv_rows = investigation_rows(self.db, cfg, effective_report_limit, details=True)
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
                    progress=self.observer.on_tidal_lookup_progress,
                    force=options.force_tidal,
                )
                self.observer.on_success(f"Matched {tidal_matches} Tidal URLs")
                inv_rows = investigation_rows(self.db, cfg, effective_report_limit, details=True)
            except Exception as error:
                if not cfg.tidal.continue_on_error:
                    raise
                self.observer.on_success(f"Skipped Tidal lookup: {error}")
        summary["tidal_matched"] = tidal_matches

        # 9. Saving reports
        self.observer.on_section_start(9, "Saving reports")
        summary["report_tracks"] = len(inv_rows)
        investigation_snapshot = None
        if options.no_save_reports:
            self.observer.on_success("Skipped report snapshots")
            investigation_snapshot = {
                "id": None,
                "report_type": "investigation-list",
                "title": "Tracks To Investigate",
                "output_format": "table",
                "parameters": {
                    "limit": effective_report_limit,
                    "window_days": cfg.curation.discovery_recent_days,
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
                    "window_days": cfg.curation.discovery_recent_days,
                },
                {"rows": inv_rows},
            )
            investigation_snapshot = self.db.reports.report_snapshot(investigation_report_id)
            self.observer.on_success(f"Saved investigation report {investigation_report_id}")
            self.observer.on_success(
                f"View later: crate-digger report-view {investigation_report_id} --details"
            )

        # 10. Tracks to investigate
        self.observer.on_section_start(10, "Tracks to investigate")
        if investigation_snapshot:
            self.observer.on_report_snapshot(investigation_snapshot)
            if not options.no_html:
                report_path = generate_report(inv_rows, db=self.db)
                self.observer.on_success(f"Generated HTML report: {report_path}")

        return summary
