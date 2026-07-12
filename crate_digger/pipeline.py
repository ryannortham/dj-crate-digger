from __future__ import annotations

import json
from collections.abc import Callable

from crate_digger.config import AppConfig
from crate_digger.db import Database
from crate_digger.enrichers.discogs import DiscogsEnricher
from crate_digger.extractors.tracklists_1001 import (
    ExtractionResult,
    ExtractionStats,
    OneThousandOneTracklistsExtractor,
)
from crate_digger.interfaces import Curator, Extractor, Loader
from crate_digger.library import scan_library
from crate_digger.models import (
    CandidatePayload,
    CurationDecision,
    CurationResult,
    Discovery,
    LibraryTrack,
)
from crate_digger.normalise import canonical_key, fuzzy_match
from crate_digger.rekordbox import (
    copy_rekordbox_master_db,
    filter_rekordbox_tracks,
    parse_rekordbox_master_db,
    parse_rekordbox_xml,
)


class Pipeline:
    def __init__(
        self,
        config: AppConfig,
        extractor: Extractor | None = None,
        loader: Loader | None = None,
        curator: Curator | None = None,
    ):
        self.config = config
        self.db = Database(config.database.path)
        self.extractor = extractor
        self.loader = loader
        self.curator = curator
        self.enricher = DiscogsEnricher(config.discogs, self.db)
        self.extractor = extractor
        self.loader = loader
        self.curator = curator

    def init_db(self) -> None:
        self.db.init()

    def scan_library(self) -> int:
        self.init_db()
        tracks = scan_library(self.config.library.music_path, self.config.library.extensions)
        self.db.library.upsert_library_tracks(tracks)
        return len(tracks)

    def import_rekordbox(self) -> int:
        self.init_db()
        if self.config.rekordbox.source == "master_db":
            master_db_path = self.config.rekordbox.master_db_path
            if self.config.rekordbox.copy_before_read:
                master_db_path = copy_rekordbox_master_db(
                    self.config.rekordbox.master_db_path,
                    self.config.rekordbox.local_copy_path,
                )
            tracks = parse_rekordbox_master_db(
                master_db_path,
                self.config.rekordbox.master_db_dir,
                self.config.library.music_path,
            )
        elif self.config.rekordbox.source == "xml":
            tracks = parse_rekordbox_xml(self.config.rekordbox.xml_path)
        else:
            raise ValueError(f"Unsupported rekordbox source: {self.config.rekordbox.source}")
        tracks = filter_rekordbox_tracks(
            tracks,
            self.config.library.rekordbox_ignored_artists,
            self.config.library.rekordbox_ignored_genres,
        )
        self.db.library.upsert_rekordbox_tracks(
            tracks,
            recent_track_window=self.config.priority.recent_track_window,
            weights=self.config.priority.weights.model_dump(),
            caps=self.config.priority.caps.model_dump(),
        )
        return len(tracks)

    def sync_stale_entities(self, limit: int = 20) -> int:
        stale = self.db.entities.stale_entities(limit=limit)
        if not stale:
            return 0

        from crate_digger.presentation import print_line

        if not self.loader:
            raise RuntimeError("Loader not injected")
        loader = self.loader
        synced = 0
        for index, entity in enumerate(stale, start=1):
            print_line(f"   [{index}/{len(stale)}] Syncing {entity['name']}...")
            try:
                url, img = loader.sync_entity_metadata(entity["name"])
                if url:
                    self.db.entities.update_entity_metadata(entity["id"], url, img)
                    synced += 1
                    print_line(f"      [green]Successfully synced {entity['name']}[/]")
                else:
                    print_line(f"      [yellow]No match found for {entity['name']}[/]")
            except Exception as e:
                print_line(f"      [yellow]Failed to sync {entity['name']}: {e}[/]")
        return synced

    def extract_1001tracklists_with_stats(
        self,
        progress: Callable[[str, dict[str, object]], None] | None = None,
        extract_anchors: int | None = None,
        extract_backfill: int | None = None,
        sets_per_anchor: int | None = None,
        selectors: list[str] | None = None,
        run_id: int | None = None,
    ) -> tuple[int, object]:
        self.init_db()
        # Use overrides if provided, otherwise fallback to config
        anchor_limit = (
            extract_anchors
            if extract_anchors is not None
            else self.config.tracklists_1001.max_anchor_artists
        )
        backfill_limit = (
            extract_backfill
            if extract_backfill is not None
            else self.config.tracklists_1001.max_anchor_backfill_artists
        )
        sets_limit = (
            sets_per_anchor
            if sets_per_anchor is not None
            else self.config.tracklists_1001.max_tracklists_per_search
        )

        cooled_down = 0
        if selectors and len(selectors) > 0:
            anchor_artists = selectors
            # When explicitly requested, bypass cooldowns and backfill logic
        else:
            anchor_artists, cooled_down = self.db.library.eligible_anchor_artists(
                "1001tracklists",
                {
                    "productive": self.config.tracklists_1001.anchor_cooldown_productive_hours,
                    "empty": self.config.tracklists_1001.anchor_cooldown_empty_hours,
                    "error": self.config.tracklists_1001.anchor_cooldown_error_hours,
                    "aborted": self.config.tracklists_1001.anchor_cooldown_error_hours,
                },
                limit=anchor_limit,
                backfill_cap=backfill_limit,
                respect_cooldown=self.config.tracklists_1001.respect_anchor_cooldown,
                min_priority_score=self.config.tracklists_1001.min_anchor_priority,
                familiarity=self.config.taste_profile.familiarity,
                selector_trust=self.config.taste_profile.selector_trust,
            )

        if progress:
            progress(
                "extraction_start",
                {
                    "total_eligible": len(anchor_artists),
                    "cooled_down_anchors": cooled_down,
                    "backfill_allowance": self.config.tracklists_1001.max_anchor_backfill_artists,
                },
            )

        if cooled_down >= self.config.tracklists_1001.max_cooled_down_anchors:
            if progress:
                progress(
                    "aborted",
                    {
                        "reason": (
                            f"Too many cooled-down anchors "
                            f"({cooled_down} >= "
                            f"{self.config.tracklists_1001.max_cooled_down_anchors})"
                        )
                    },
                )

            stats = ExtractionStats(
                aborted=True,
                abort_reason=(
                    f"Too many cooled-down anchors "
                    f"({cooled_down} >= {self.config.tracklists_1001.max_cooled_down_anchors})"
                ),
            )
            return 0, ExtractionResult(discoveries=[], stats=stats)

        extractor_config = self.config.tracklists_1001.model_copy(
            update={
                "max_anchor_artists": anchor_limit,
                "max_anchor_backfill_artists": backfill_limit,
                "max_tracklists_per_search": sets_limit,
            }
        )

        extractor = OneThousandOneTracklistsExtractor(
            extractor_config,
            anchor_artists,
            self.config.playwright,
            known_source_urls=self.db.discovery_source_urls("1001tracklists"),
        )
        result = extractor.extract_with_stats(progress=progress)
        result.stats.cooled_down_artists = cooled_down
        if result.stats.artist_checks:
            self.db.library.save_anchor_search_checks("1001tracklists", result.stats.artist_checks)
        inserted = 0
        owned = self.db.owned_keys()
        known_candidates = self.db.candidate_keys()
        for discovery in result.discoveries:
            _, _, key = canonical_key(discovery.artist, discovery.title)
            if key in owned or any(
                fuzzy_match(key, owned_key, self.config.curation.fuzzy_threshold)
                for owned_key in owned
            ):
                continue
            key_override = None
            if key not in known_candidates and any(
                fuzzy_match(key, candidate_key, self.config.curation.fuzzy_threshold)
                for candidate_key in known_candidates
            ):
                key_override = next(
                    candidate_key
                    for candidate_key in known_candidates
                    if fuzzy_match(key, candidate_key, self.config.curation.fuzzy_threshold)
                )
            if self.db.candidates.upsert_discovery(
                discovery, key_override=key_override, run_id=run_id
            ):
                inserted += 1
                known_candidates.add(key_override or key)
        return inserted, result.stats

    def extract_fixture(
        self, fixture_path: str, source_url: str = "fixture://1001tracklists"
    ) -> int:
        self.init_db()
        with open(fixture_path, encoding="utf-8") as handle:
            html = handle.read()
        discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(html, source_url)
        inserted = 0
        owned = self.db.owned_keys()
        for discovery in discoveries:
            _, _, key = canonical_key(discovery.artist, discovery.title)
            if key in owned or any(
                fuzzy_match(key, owned_key, self.config.curation.fuzzy_threshold)
                for owned_key in owned
            ):
                continue
            if self.db.candidates.upsert_discovery(discovery):
                inserted += 1
        return inserted

    def enrich_genres(self, progress: Callable[[int, int, str, str], None] | None = None) -> int:
        self.init_db()
        return self.enricher.enrich_batch(progress=progress)

    def curate(
        self,
        dry_run: bool = False,
        limit: int | None = None,
        run_id: int | None = None,
        recurate_rejected: bool = False,
        curator: object | None = None,
        progress: Callable[[int, int, str, str], None] | None = None,
    ) -> list[CurationResult]:
        self.init_db()
        curator = curator or self.curator
        if curator is None:
            raise RuntimeError("Curator not injected")
        if run_id is not None:
            rows = self.db.candidates.unevaluated_run_candidates(run_id)
        else:
            batch_limit = limit or self.config.curation.max_candidates_per_run
            rows = (
                self.db.candidates.rejected_candidates(batch_limit)
                if recurate_rejected
                else self.db.candidates.unevaluated_candidates(
                    batch_limit,
                    recent_days=self.config.curation.candidate_recent_days,
                )
            )
        results: list[CurationResult] = []
        total = len(rows)

        if total == 0:
            return results

        if progress:
            progress(0, total, "start", f"Evaluating batch of {total} candidates")

        payloads: list[CandidatePayload] = []
        row_map = {}
        for row in rows:
            row_map[row["id"]] = row
            if self.db.candidates.candidate_has_blocked_role(row["id"]):
                continue
            signal = self.db.candidates.candidate_signal(
                row["id"], row["title"], recent_days=self.config.curation.discovery_recent_days
            )

            # Fetch feedback
            cand_id = row["id"]
            track_fb = self.db.feedback.get_candidate_feedback(cand_id)

            # Producer net feedback
            # Aggregate across all entities linked as 'primary' or 'remixer'
            with self.db.connect() as conn:
                prod_row = conn.execute(
                    """
                    SELECT SUM(f.direction) as net 
                    FROM feedback_events f
                    JOIN candidate_artists ca ON f.candidate_id = ca.candidate_id
                    JOIN candidate_artists my_ca ON ca.entity_id = my_ca.entity_id
                    WHERE my_ca.candidate_id = ?
                    """,
                    (cand_id,),
                ).fetchone()

                prod_manual_row = conn.execute(
                    """
                    SELECT SUM(ms.curation_modifier) as net
                    FROM manual_scores ms
                    JOIN entities e ON e.canonical_name = ms.canonical_name
                    JOIN candidate_artists ca ON ca.entity_id = e.id
                    WHERE ca.candidate_id = ? AND ms.is_selector = 0
                    """,
                    (cand_id,),
                ).fetchone()

                producer_fb = (prod_row["net"] if prod_row and prod_row["net"] else 0) + (
                    prod_manual_row["net"] if prod_manual_row and prod_manual_row["net"] else 0
                )

                sel_row = conn.execute(
                    """
                    SELECT SUM(f.direction) as net 
                    FROM feedback_events f
                    JOIN discoveries d ON f.candidate_id = d.candidate_id
                    JOIN discovery_selectors ds ON d.id = ds.discovery_id
                    
                    JOIN discoveries my_d ON my_d.candidate_id = ?
                    JOIN discovery_selectors my_ds ON my_d.id = my_ds.discovery_id
                    WHERE ds.entity_id = my_ds.entity_id
                    """,
                    (cand_id,),
                ).fetchone()

                sel_manual_row = conn.execute(
                    """
                    SELECT SUM(ms.curation_modifier) as net
                    FROM manual_scores ms
                    JOIN entities e ON e.canonical_name = ms.canonical_name
                    JOIN discovery_selectors ds ON ds.entity_id = e.id
                    JOIN discoveries d ON d.id = ds.discovery_id
                    WHERE d.candidate_id = ? AND ms.is_selector = 1
                    """,
                    (cand_id,),
                ).fetchone()

                selector_fb = (sel_row["net"] if sel_row and sel_row["net"] else 0) + (
                    sel_manual_row["net"] if sel_manual_row and sel_manual_row["net"] else 0
                )

            artist_priority = self.db.library.get_artist_priority(row["artist"])
            feedback = {"track": track_fb, "producer": producer_fb, "selector": selector_fb}
            payload = CandidatePayload.from_db_row(row, signal, artist_priority, feedback=feedback)
            payloads.append(payload.model_copy(update={
                "scorecard": self.db.candidates.candidate_scorecard(
                    row["id"], signal, artist_priority, feedback
                )
            }))

        failed = False
        decisions: dict[int, CurationDecision] = {}
        chunk_size = self.config.curation.batch_chunk_size

        for i in range(0, len(payloads), chunk_size):
            chunk = payloads[i : i + chunk_size]
            try:
                chunk_decisions = curator.evaluate_batch(chunk)
                decisions.update(chunk_decisions)
            except Exception as error:
                if not self.config.curation.continue_on_error:
                    raise
                failed = True
                if self.config.curation.save_error_evaluations:
                    for payload in chunk:
                        from crate_digger.curation.bifrost import curation_error_decision

                        decisions[payload.candidate_id] = curation_error_decision(str(error))

        for index, payload in enumerate(payloads, start=1):
            row = row_map[payload.candidate_id]
            decision = decisions.get(payload.candidate_id)

            if not decision:
                # Should not happen, but fallback if agent missed one
                decision = CurationDecision(
                    approved=False,
                    score=0,
                    reason="Curation failed: agent missed this candidate in batch",
                    tags=["curation-error"],
                    risk_flags=["provider-error"],
                )
                failed = True

            if not dry_run and (not failed or self.config.curation.save_error_evaluations):
                self.db.candidates.save_evaluation(row["id"], decision)

            result = CurationResult(
                candidate_id=row["id"],
                artist=row["artist"],
                title=row["title"],
                discovery_count=row["discovery_count"],
                decision=decision,
            )
            results.append(result)
            if progress:
                outcome = "failed" if failed else "approved" if decision.approved else "rejected"
                progress(
                    index,
                    total,
                    outcome,
                    f"{row['artist']} - {row['title']}: score={decision.score} {decision.reason}",
                )

        return results

    def curation_context(self) -> dict[str, object]:
        self.init_db()
        return self.db.reports.curation_context(
            top_trends=self.config.curation.context_top_trends,
            top_selectors=self.config.curation.context_top_selectors,
            top_artists=self.config.curation.context_top_artists,
            top_played_tracks=self.config.curation.context_top_played_tracks,
            recent_examples=self.config.curation.context_recent_examples,
            discovery_recent_days=self.config.curation.discovery_recent_days,
            examples_recent_days=self.config.curation.examples_recent_days,
        )

    def curation_context_json(self) -> str:
        return json.dumps(self.curation_context(), sort_keys=True, separators=(",", ":"))

    def run(self, dry_run: bool = False) -> dict[str, int]:
        self.init_db()
        scanned = self.scan_library()
        rekordbox_imported = self.import_rekordbox()
        extracted = self.extract_1001tracklists() if self.config.tracklists_1001.enabled else 0
        curated = self.curate(dry_run=dry_run)
        return {
            "scanned": scanned,
            "rekordbox_imported": rekordbox_imported,
            "extracted": extracted,
            "curated": len(curated),
        }

    def demo(self) -> dict[str, int]:
        self.init_db()
        artist, title = "Owned Artist", "Owned Track (Original Mix)"
        canonical_artist, canonical_title, key = canonical_key(artist, title)
        self.db.library.upsert_library_tracks(
            [
                LibraryTrack(
                    artist=artist,
                    title=title,
                    canonical_artist=canonical_artist,
                    canonical_title=canonical_title,
                    canonical_key=key,
                    path="demo://owned-track.m4a",
                )
            ]
        )
        inserted = 0
        for cue in ("12:34", "38:10"):
            discovery = Discovery(
                artist="Underground Producer",
                title="Warehouse Tool (Basement Dub)",
                source="1001tracklists",
                source_url=f"demo://1001tracklists/{cue}",
                context={
                    "tracklist_title": "Demo DJ @ Test Warehouse",
                    "cue": cue,
                    "genres": ["Tech House", "House"],
                },
            )
            if self.db.candidates.upsert_discovery(discovery):
                inserted += 1
        curated = self.curate(dry_run=True)
        return {
            "library_tracks_seeded": 1,
            "discoveries_inserted": inserted,
            "curated": len(curated),
        }
