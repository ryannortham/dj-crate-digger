from __future__ import annotations

import json
from collections.abc import Callable

from crate_digger.config import AppConfig
from crate_digger.curation.bifrost import (
    BifrostCurator,
    DryRunCurator,
    HeuristicCurator,
    curation_error_decision,
)
from crate_digger.db import Database
from crate_digger.extractors.tracklists_1001 import (
    ExtractionResult,
    ExtractionStats,
    OneThousandOneTracklistsExtractor,
)
from crate_digger.library import scan_library
from crate_digger.loaders.tidal import TidalLoader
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
    def __init__(self, config: AppConfig):
        self.config = config
        self.db = Database(config.database.path)

    def init_db(self) -> None:
        self.db.init()

    def scan_library(self) -> int:
        self.init_db()
        tracks = scan_library(self.config.library.music_path, self.config.library.extensions)
        self.db.upsert_library_tracks(tracks)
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
        self.db.upsert_rekordbox_tracks(
            tracks,
            recent_track_window=self.config.priority.recent_track_window,
            weights=self.config.priority.weights.model_dump(),
            caps=self.config.priority.caps.model_dump(),
        )
        return len(tracks)

    def sync_stale_entities(self, limit: int = 20) -> int:
        stale = self.db.stale_entities(limit=limit)
        if not stale:
            return 0
        
        from crate_digger.presentation import print_line
        
        loader = TidalLoader(self.config.tidal, self.db)
        synced = 0
        for index, entity in enumerate(stale, start=1):
            print_line(f"   [{index}/{len(stale)}] Syncing {entity['name']}...")
            try:
                url, img = loader.sync_entity_metadata(entity["name"])
                if url:
                    self.db.update_entity_metadata(entity["id"], url, img)
                    synced += 1
                    print_line(f"      [green]Successfully synced {entity['name']}[/]")
                else:
                    print_line(f"      [yellow]No match found for {entity['name']}[/]")
            except Exception as e:
                print_line(f"      [yellow]Failed to sync {entity['name']}: {e}[/]")
        return synced

    def extract_1001tracklists_with_stats(
        self, progress: Callable[[str, dict[str, object]], None] | None = None
    ) -> tuple[int, object]:
        self.init_db()
        # The limit is the hard ceiling for total artist scans
        anchor_limit = self.config.tracklists_1001.max_anchor_artists
        
        anchor_artists, cooled_down = self.db.eligible_anchor_artists(
            "1001tracklists",
            {
                "productive": self.config.tracklists_1001.anchor_cooldown_productive_hours,
                "empty": self.config.tracklists_1001.anchor_cooldown_empty_hours,
                "error": self.config.tracklists_1001.anchor_cooldown_error_hours,
                "aborted": self.config.tracklists_1001.anchor_cooldown_error_hours,
            },
            limit=anchor_limit,
            backfill_cap=self.config.tracklists_1001.max_anchor_backfill_artists,
            respect_cooldown=self.config.tracklists_1001.respect_anchor_cooldown,
            min_priority_score=self.config.tracklists_1001.min_anchor_priority,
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

        extractor = OneThousandOneTracklistsExtractor(
            self.config.tracklists_1001,
            anchor_artists,
            self.config.playwright,
            known_source_urls=self.db.discovery_source_urls("1001tracklists"),
        )
        result = extractor.extract_with_stats(progress=progress)
        result.stats.cooled_down_artists = cooled_down
        if result.stats.artist_checks:
            self.db.save_anchor_search_checks("1001tracklists", result.stats.artist_checks)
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
            if self.db.upsert_discovery(discovery, key_override=key_override):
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
            if self.db.upsert_discovery(discovery):
                inserted += 1
        return inserted

    def curate(
        self,
        dry_run: bool = False,
        limit: int | None = None,
        recurate_rejected: bool = False,
        include_reported: bool = False,
        curator: object | None = None,
        progress: Callable[[int, int, str, str], None] | None = None,
    ) -> list[CurationResult]:
        self.init_db()
        run_context_json = (
            self.curation_context_json() if self.config.curation.use_run_context else None
        )
        if curator is None:
            curator = (
                DryRunCurator()
                if dry_run
                else BifrostCurator(self.config.bifrost, run_context_json=run_context_json)
            )
        batch_limit = limit or self.config.curation.max_candidates_per_run
        rows = (
            self.db.rejected_candidates(batch_limit)
            if recurate_rejected
            else self.db.unevaluated_candidates(
                batch_limit,
                recent_days=self.config.curation.candidate_recent_days,
                suppress_reported_days=(
                    None
                    if include_reported
                    else self.config.reports.suppress_recently_reported_days
                ),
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
            signal = self.db.candidate_signal(
                row["id"], row["title"], recent_days=self.config.curation.discovery_recent_days
            )
            payloads.append(
                CandidatePayload(
                    candidate_id=row["id"],
                    artist=row["artist"],
                    title=row["title"],
                    canonical_key=row["canonical_key"],
                    discovery_count=row["discovery_count"],
                    recent_contexts=self.db.candidate_contexts(
                        row["id"], recent_days=self.config.curation.discovery_recent_days
                    ),
                    set_count=int(signal["set_count"]),
                    selectors=list(signal["selectors"]),
                    tracklist_titles=list(signal["tracklist_titles"]),
                    genres=list(signal["genres"]),
                    matched_remixers=list(signal["matched_remixers"]),
                    artist_priority_score=self.db.get_artist_priority(row["artist"]),
                )
            )

        failed = False
        decisions: dict[int, CurationDecision] = {}
        chunk_size = self.config.curation.batch_chunk_size
        
        for i in range(0, len(payloads), chunk_size):
            chunk = payloads[i:i + chunk_size]
            try:
                chunk_decisions = curator.evaluate_batch(chunk)
                decisions.update(chunk_decisions)
            except Exception as error:
                if not self.config.curation.continue_on_error:
                    raise
                failed = True
                if isinstance(curator, BifrostCurator):
                    fallback_curator = HeuristicCurator(
                        self.config.curation.fallback_weights.model_dump()
                    )
                    chunk_decisions = fallback_curator.evaluate_batch(chunk)
                    decisions.update(chunk_decisions)
                else:
                    for payload in chunk:
                        decisions[payload.candidate_id] = curation_error_decision(error)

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
                self.db.save_evaluation(row["id"], decision)
            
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
                    f"{row['artist']} - {row['title']}: score={decision.score} {decision.reason}"
                )
                
        return results

    def curation_context(self) -> dict[str, object]:
        self.init_db()
        return self.db.curation_context(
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
        self.db.upsert_library_tracks(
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
            if self.db.upsert_discovery(discovery):
                inserted += 1
        curated = self.curate(dry_run=True)
        return {
            "library_tracks_seeded": 1,
            "discoveries_inserted": inserted,
            "curated": len(curated),
        }
