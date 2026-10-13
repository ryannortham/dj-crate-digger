from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any, cast

from crate_digger.config import AppConfig
from crate_digger.curation.errors import CurationProviderFailure
from crate_digger.curation.evidence import (
    EVIDENCE_SCHEMA_VERSION,
    SCORER_POLICY_VERSION,
    SCORER_PROMPT_VERSION,
    build_candidate_evidence_packet,
    build_scorer_request,
    canonical_hash,
)
from crate_digger.curation.policy import (
    legacy_recommendation_evidence,
    packet_recommendation_evidence,
    recommendation_constraints,
    validate_selector_only_concentration,
)
from crate_digger.curation.prompts import EVIDENCE_GROUNDED_SCORER_PROMPT
from crate_digger.db import Database
from crate_digger.enrichers.discogs import DiscogsEnricher
from crate_digger.extractors.tracklists_1001 import (
    ExtractionStats,
    OneThousandOneTracklistsExtractor,
)
from crate_digger.interfaces import Curator, Extractor, Loader
from crate_digger.library import scan_library
from crate_digger.loaders.soundcloud import SoundCloudResolver
from crate_digger.models import (
    CandidateAlignmentScorecardV2,
    CandidatePayload,
    CurationDecision,
    CurationResult,
    Discovery,
    LibraryTrack,
    LLMModifierOutput,
)
from crate_digger.normalise import canonical_key, fuzzy_match
from crate_digger.recommendation import (
    ScoredCandidate,
    allocate_lane_counts,
    assign_lanes,
    canonical_work_key,
    derive_exploration_seed,
    effective_lane_shares,
    rerank_queue,
    score_candidate,
)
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
        self.last_alignment_request_artifact: dict[str, Any] | None = None
        self.curation_warnings: list[dict[str, Any]] = []
        self.enricher = DiscogsEnricher(config.discogs, self.db)
        self.soundcloud = SoundCloudResolver(config.tracklists_1001, self.db, config.playwright)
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

    def create_discovery_plan(
        self,
        extract_anchors: int | None = None,
        extract_backfill: int | None = None,
        sets_per_anchor: int | None = None,
        profile: dict[str, int] | None = None,
        selectors: list[str] | None = None,
    ) -> dict[str, object]:
        return self._build_discovery_plan(
            extract_anchors,
            extract_backfill,
            sets_per_anchor,
            profile,
            selectors,
            persist=True,
        )

    def preview_discovery_plan(
        self,
        extract_anchors: int | None = None,
        extract_backfill: int | None = None,
        sets_per_anchor: int | None = None,
        profile: dict[str, int] | None = None,
        selectors: list[str] | None = None,
    ) -> dict[str, object]:
        """Build the exact next-plan payload without writing operational history."""
        return self._build_discovery_plan(
            extract_anchors,
            extract_backfill,
            sets_per_anchor,
            profile,
            selectors,
            persist=False,
        )

    def _build_discovery_plan(
        self,
        extract_anchors: int | None,
        extract_backfill: int | None,
        sets_per_anchor: int | None,
        profile: dict[str, int] | None,
        selectors: list[str] | None,
        *,
        persist: bool,
    ) -> dict[str, object]:
        self.init_db()
        from crate_digger.taste import (
            DiscoveryPlanSource,
            build_taste_intent,
            plan_discovery_sources,
            profile_effects,
            source_allocation_counts,
        )

        profile = profile or self.config.taste_profile.model_dump()
        taste_intent = build_taste_intent(
            profile,
            policy_version=self.config.curation.policy,
        )
        profile = {
            "familiarity": taste_intent.familiarity,
            "selector_trust": taste_intent.selector_trust,
            "exposure": int(taste_intent.exposure_preference["value"]),
            "freshness": int(taste_intent.freshness["value"]),
        }
        effects = profile_effects(profile)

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
        tracklists_settings = self.config.tracklists_1001.model_copy(
            update={"max_tracklist_age_days": int(taste_intent.freshness["max_tracklist_age_days"])}
        )
        settings = {
            "tracklists_1001": tracklists_settings.model_dump(mode="json"),
            "playwright": self.config.playwright.model_dump(mode="json"),
        }
        settings["tracklists_1001"].update(
            {
                "max_anchor_artists": anchor_limit,
                "max_anchor_backfill_artists": backfill_limit,
                "max_tracklists_per_search": sets_limit,
            }
        )

        diagnostics: dict[str, object] = {
            "cooldowns": [],
            "rotation_exclusions": [],
            "overrides": [],
            "shortages": [],
            "backfills": [],
        }
        if selectors:
            blocked = self.db.entities.blocked_names("selector")
            for sel in selectors:
                from crate_digger.normalise import canonical_key

                if canonical_key(sel, "")[0] in blocked:
                    raise ValueError(f"Blocked selector cannot be explicitly requested: {sel}")

            sources = [
                DiscoveryPlanSource(
                    name=s,
                    canonical_name=canonical_key(s, "")[0],
                    role="selector",
                    kind="primary",
                    evidence_kind="explicit",
                    evidence_state="explicit",
                    evidence={"cooldown_override": True, "rotation_override": True},
                    score=100.0,
                    reason="Explicitly requested",
                )
                for s in selectors
            ]
            cooled_down = 0
            diagnostics["overrides"] = [
                {
                    "source": source.canonical_name,
                    "role": source.role,
                    "reason": "explicit_request",
                }
                for source in sources
            ]
        else:
            cooldowns = {
                "productive": self.config.tracklists_1001.anchor_cooldown_productive_hours,
                "empty": self.config.tracklists_1001.anchor_cooldown_empty_hours,
                "error": self.config.tracklists_1001.anchor_cooldown_error_hours,
                "aborted": self.config.tracklists_1001.anchor_cooldown_error_hours,
            }
            all_candidates = self.db.library.anchor_candidates()
            candidates, cooled_down = self.db.library.available_anchor_candidates(
                "1001tracklists",
                cooldowns,
                self.config.tracklists_1001.respect_anchor_cooldown,
            )
            available_keys = {
                (candidate.canonical_name, candidate.entity_type) for candidate in candidates
            }
            diagnostics["cooldowns"] = [
                {
                    "source": candidate.canonical_name,
                    "role": candidate.entity_type,
                    "reason": "active_anchor_cooldown",
                }
                for candidate in all_candidates
                if (candidate.canonical_name, candidate.entity_type) not in available_keys
            ]
            appearances = self.db.plans.completed_source_appearances(
                window=self.config.tracklists_1001.completed_plan_rotation_window
            )
            rotation_eligible = []
            rotation_exclusions = []
            for candidate in candidates:
                count = appearances.get((candidate.canonical_name, candidate.entity_type), 0)
                cap = (
                    self.config.tracklists_1001.favorite_max_source_appearances_in_window
                    if candidate.preference == "favorite"
                    else self.config.tracklists_1001.max_source_appearances_in_window
                )
                rotated = replace(
                    candidate,
                    recent_appearances=count,
                    rotation_cap=cap,
                )
                if count >= cap:
                    rotation_exclusions.append(
                        {
                            "source": candidate.canonical_name,
                            "role": candidate.entity_type,
                            "appearances": count,
                            "cap": cap,
                        }
                    )
                else:
                    rotation_eligible.append(rotated)
            diagnostics["rotation_exclusions"] = rotation_exclusions
            sources = plan_discovery_sources(
                rotation_eligible,
                familiarity=profile.get("familiarity", 50),
                selector_trust=profile.get("selector_trust", 50),
                primary_limit=anchor_limit,
                backfill_limit=backfill_limit,
                min_priority_score=self.config.tracklists_1001.min_anchor_priority,
            )
            primary_targets = source_allocation_counts(
                anchor_limit,
                int(profile.get("familiarity", 50)),
                int(profile.get("selector_trust", 50)),
            )
            backfill_targets = source_allocation_counts(
                backfill_limit,
                int(profile.get("familiarity", 50)),
                int(profile.get("selector_trust", 50)),
            )
            allocation_targets = {
                name: primary_targets[name] + backfill_targets[name] for name in primary_targets
            }
            actual_allocations = {
                "unfamiliar_producer": sum(
                    source.role == "producer" and source.evidence_kind == "exploration"
                    for source in sources
                ),
                "exploratory_selector": sum(
                    source.role == "selector" and source.evidence_kind == "exploration"
                    for source in sources
                ),
                "core": sum(source.evidence_kind == "proven" for source in sources),
            }
            requested = anchor_limit + backfill_limit
            shortages = [
                {
                    "allocation": name,
                    "requested": target,
                    "planned": actual_allocations[name],
                    "reason": "eligible_allocation_pool_exhausted",
                }
                for name, target in allocation_targets.items()
                if actual_allocations[name] < target
            ]
            if len(sources) < requested:
                shortages.append(
                    {
                        "requested": requested,
                        "planned": len(sources),
                        "reason": "eligible_source_pool_exhausted",
                    }
                )
            diagnostics["shortages"] = shortages
            diagnostics["backfills"] = [
                {
                    "source": source.canonical_name,
                    "role": source.role,
                    "reason": "outside_recent_collection_window",
                }
                for source in sources
                if source.kind == "backfill"
            ]

        if persist:
            return self.db.plans.create(
                profile,
                effects,
                cast(dict[str, object], settings),
                sources,
                cooled_down,
                taste_intent,
                diagnostics,
            )
        return self.db.plans.preview(
            profile,
            effects,
            cast(dict[str, object], settings),
            sources,
            cooled_down,
            taste_intent,
            diagnostics,
        )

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
        plan: dict[str, object] | None = None,
        persist_anchor_checks: bool = True,
    ) -> tuple[int, ExtractionStats]:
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
        if plan is not None:
            sources = cast(list[dict[str, object]], plan["sources"])
            anchor_artists = [str(source["name"]) for source in sources]
            cooled_down = int(str(plan.get("cooled_down_sources", 0) or 0))
            plan_settings = cast(dict[str, object], plan.get("settings", {}))
            settings = cast(dict[str, object], plan_settings.get("tracklists_1001", {}))
            if "max_anchor_artists" in settings:
                anchor_limit = int(str(settings["max_anchor_artists"]))
            if "max_anchor_backfill_artists" in settings:
                backfill_limit = int(str(settings["max_anchor_backfill_artists"]))
            if "max_tracklists_per_search" in settings:
                sets_limit = int(str(settings["max_tracklists_per_search"]))
        elif selectors and len(selectors) > 0:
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
            return 0, stats

        extractor_config = self.config.tracklists_1001.model_copy(
            update={
                "max_anchor_artists": anchor_limit,
                "max_anchor_backfill_artists": backfill_limit,
                "max_tracklists_per_search": sets_limit,
            }
        )
        playwright_config = self.config.playwright

        if plan is not None:
            settings = cast(dict[str, object], plan.get("settings", {}))
            if "tracklists_1001" in settings:
                # Re-validate (not model_copy) so JSON-serialized string paths from the
                # persisted plan coerce back to Path; model_copy skips validation.
                extractor_config = self.config.tracklists_1001.__class__.model_validate(
                    {
                        **self.config.tracklists_1001.model_dump(),
                        **cast(dict[str, object], settings["tracklists_1001"]),
                    }
                )
            if "playwright" in settings:
                playwright_config = self.config.playwright.__class__.model_validate(
                    {
                        **self.config.playwright.model_dump(),
                        **cast(dict[str, object], settings["playwright"]),
                    }
                )

        extractor = OneThousandOneTracklistsExtractor(
            extractor_config,
            anchor_artists,
            playwright_config,
            known_source_urls=self.db.discovery_source_urls("1001tracklists"),
        )
        result = extractor.extract_with_stats(progress=progress)
        result.stats.cooled_down_artists = cooled_down
        if persist_anchor_checks and result.stats.artist_checks:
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

    def evidence_request_preview(
        self,
        *,
        run_id: int | None = None,
        cohort_id: int | None = None,
    ) -> dict[str, Any]:
        """Build the exact initial scorer request without provider access or persistence."""
        self.init_db()
        if cohort_id is not None:
            artifact = self.db.recommendations.cohort_request_artifact(cohort_id)
            if artifact is None:
                raise ValueError("Cohort has no persisted request artifact")
            return artifact
        chunk_size = self.config.curation.effective_provider_batch_size
        rows = (
            self.db.candidates.unevaluated_run_candidates(run_id)
            if run_id is not None
            else self.db.candidates.unevaluated_candidates(
                chunk_size,
                recent_days=self.config.curation.candidate_recent_days,
            )
        )
        from crate_digger.taste import build_taste_intent

        intent = build_taste_intent(
            self.config.taste_profile.model_dump(),
            policy_version=SCORER_POLICY_VERSION,
        )
        model_id = (
            self.config.google_ai.model
            if self.config.curation.provider == "google_ai"
            else self.config.bifrost.model
        )
        constraints = recommendation_constraints(
            recommendation_score_cutoff=(self.config.curation.recommendation_score_cutoff),
            max_per_source_set=(self.config.curation.selector_recommendations.max_per_source_set),
            max_per_selector=(self.config.curation.selector_recommendations.max_per_selector),
        )
        packets = []
        for row_value in rows[:chunk_size]:
            row = dict(row_value)
            candidate_id = int(row["id"])
            if self.db.candidates.candidate_has_blocked_role(candidate_id):
                continue
            signal = self.db.candidates.candidate_signal(
                candidate_id,
                str(row["title"]),
                recent_days=self.config.curation.discovery_recent_days,
            )
            feedback = {
                "track": self.db.feedback.get_candidate_feedback(candidate_id),
                "producer": self.db.feedback.get_candidate_producer_feedback(candidate_id),
                "selector": self.db.feedback.get_candidate_selector_feedback(candidate_id),
            }
            role_evidence = self.db.candidates.candidate_scorecard(
                candidate_id,
                signal,
                self.db.library.get_artist_priority(str(row["artist"])),
                feedback,
                self.config.taste_profile.model_dump(),
            )
            packets.append(
                {
                    **build_candidate_evidence_packet(
                        row=row,
                        signal=signal,
                        role_evidence=role_evidence,
                        taste_intent=intent.model_dump(mode="json"),
                        taste_intent_hash=intent.canonical_hash,
                        prior_display_count=(
                            self.db.recommendations.recent_display_count(candidate_id)
                        ),
                        model_id=model_id,
                    ),
                    "recommendation_constraints": constraints,
                }
            )
        return build_scorer_request(packets, EVIDENCE_GROUNDED_SCORER_PROMPT)

    def curate(
        self,
        dry_run: bool = False,
        limit: int | None = None,
        run_id: int | None = None,
        recurate_rejected: bool = False,
        curator: object | None = None,
        progress: Callable[[int, int, str, str], None] | None = None,
        taste_intent: dict[str, Any] | None = None,
        taste_intent_hash: str | None = None,
    ) -> list[CurationResult]:
        self.init_db()
        self.curation_warnings = []
        curator = curator or self.curator
        if self.config.curation.policy == SCORER_POLICY_VERSION:
            return self._curate_evidence_grounded(
                dry_run=dry_run,
                limit=limit,
                run_id=run_id,
                recurate_rejected=recurate_rejected,
                curator=curator,
                progress=progress,
                shadow=False,
                taste_intent=taste_intent,
                taste_intent_hash=taste_intent_hash,
            )
        if curator is None:
            raise RuntimeError("Curator not injected")
        chunk_size = self.config.curation.effective_provider_batch_size
        if run_id is not None:
            rows = self.db.candidates.unevaluated_run_candidates(run_id)
            capacity = min(
                limit or self.config.curation.queue_capacity,
                self.config.curation.queue_capacity,
            )
            rows = rows[:capacity]
        else:
            query_limit = min(
                limit or self.config.curation.queue_capacity,
                self.config.curation.queue_capacity,
            )
            rows = (
                self.db.candidates.rejected_candidates(query_limit)
                if recurate_rejected
                else self.db.candidates.unevaluated_candidates(
                    query_limit,
                    recent_days=self.config.curation.candidate_recent_days,
                )
            )
        results: list[CurationResult] = []
        total = len(rows)

        if total == 0:
            return results

        if progress:
            batch_count = (total + chunk_size - 1) // chunk_size
            progress(
                0,
                total,
                "start",
                f"Evaluating {total} candidates in {batch_count} batch(es) of up to {chunk_size}",
            )

        payloads: list[CandidatePayload] = []
        row_map = {}
        taste_profile = self.config.taste_profile.model_dump()
        constraints = recommendation_constraints(
            recommendation_score_cutoff=(self.config.curation.recommendation_score_cutoff),
            max_per_source_set=(self.config.curation.selector_recommendations.max_per_source_set),
            max_per_selector=(self.config.curation.selector_recommendations.max_per_selector),
        )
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

            producer_fb = self.db.feedback.get_candidate_producer_feedback(cand_id)
            selector_fb = self.db.feedback.get_candidate_selector_feedback(cand_id)

            artist_priority = self.db.library.get_artist_priority(row["artist"])
            feedback = {"track": track_fb, "producer": producer_fb, "selector": selector_fb}
            payload = CandidatePayload.from_db_row(
                dict(row), signal, artist_priority, feedback=feedback
            )
            payloads.append(
                payload.model_copy(
                    update={
                        "scorecard": {
                            **self.db.candidates.candidate_scorecard(
                                row["id"],
                                signal,
                                artist_priority,
                                feedback,
                                taste_profile,
                            ),
                            "recommendation_constraints": constraints,
                        }
                    }
                )
            )

        # Do not create an empty/dangling cohort. A dig that discovers no new eligible
        # candidates (or whose candidates are all blocked) must not advance cohort state or
        # leave a "completed" cohort with zero evaluations that would hide the existing queue.
        if not payloads:
            if progress:
                progress(total, total, "empty", "No eligible candidates to curate in this cohort")
            return results

        if self.config.curation.use_run_context and hasattr(curator, "run_context_json"):
            curator.run_context_json = self.curation_context_json()

        cohort_id = None
        attempt_id = None
        if not dry_run:
            cohort_id = self.db.candidates.create_curation_cohort(run_id, payloads, len(payloads))

        decisions: dict[int, CurationDecision] = {}

        provider = self.config.curation.provider
        model_id = getattr(curator, "model_id", None)
        if cohort_id is not None:
            attempt_id = self.db.candidates.start_curation_attempt(cohort_id, provider, model_id)

        chunks = [
            payloads[index : index + chunk_size] for index in range(0, len(payloads), chunk_size)
        ]
        try:
            for chunk_index, chunk in enumerate(chunks, start=1):
                chunk_decisions = self._evaluate_chunk_with_validation_retry(
                    curator,
                    chunk,
                    chunk_index,
                    len(chunks),
                    progress,
                    total,
                    min((chunk_index - 1) * chunk_size, total),
                    recommendation_score_cutoff=(self.config.curation.recommendation_score_cutoff),
                    max_per_source_set=(
                        self.config.curation.selector_recommendations.max_per_source_set
                    ),
                    max_per_selector=(
                        self.config.curation.selector_recommendations.max_per_selector
                    ),
                )
                decisions.update(chunk_decisions)

            rerank_repaired = False
            global_rationales: dict[int, str] = {}
            if len(chunks) > 1 and hasattr(curator, "rerank_batch"):
                global_ranks, global_rationales, rerank_repaired = curator.rerank_batch(
                    payloads, decisions
                )
            elif len(chunks) > 1:
                global_ranks = self._rank_existing_llm_scores(decisions)
            else:
                global_ranks = {
                    candidate_id: decision.rank or 1 for candidate_id, decision in decisions.items()
                }

            final_decisions: dict[int, CurationDecision] = {}
            for candidate_id, decision in decisions.items():
                deviations = list(decision.material_deviations)
                if rerank_repaired:
                    deviations.append(
                        "Final cross-batch ranks were duplicate or non-contiguous "
                        "and were normalized."
                    )
                final_decisions[candidate_id] = decision.model_copy(
                    update={
                        "rank": global_ranks[candidate_id],
                        "ordering_rationale": global_rationales.get(
                            candidate_id, decision.ordering_rationale
                        ),
                        "material_deviations": deviations,
                    }
                )

            self._validate_cohort_decisions(
                payloads,
                final_decisions,
                max_per_source_set=(
                    self.config.curation.selector_recommendations.max_per_source_set
                ),
                max_per_selector=(self.config.curation.selector_recommendations.max_per_selector),
            )
        except Exception as error:
            error_summary = f"{error.__class__.__name__}: {error}"[:2000]
            if cohort_id is not None and attempt_id is not None:
                self.db.candidates.finish_curation_attempt(
                    cohort_id,
                    attempt_id,
                    {},
                    status="provider_failed",
                    error=error_summary,
                )
                self.db.candidates.fail_curation_cohort(cohort_id)
            raise CurationProviderFailure(
                "LLM curation failed; no scores were published and the existing "
                f"queue was preserved. {error_summary}",
                policy_version="cohort_ranker_v1",
                cohort_id=cohort_id,
            ) from error

        if cohort_id is not None and attempt_id is not None:
            try:
                self.db.recommendations.persist_legacy_exposures(
                    cohort_id,
                    payloads,
                    final_decisions,
                )
                self.db.candidates.complete_curation_attempt(
                    cohort_id,
                    attempt_id,
                    final_decisions,
                    fallback=False,
                )
            except Exception:
                self.db.candidates.finish_curation_attempt(
                    cohort_id,
                    attempt_id,
                    {},
                    status="invalid",
                    error="Failed to persist the complete cohort atomically",
                )
                self.db.candidates.fail_curation_cohort(cohort_id)
                raise

        for index, payload in enumerate(payloads, start=1):
            row = row_map[payload.candidate_id]
            decision = final_decisions[payload.candidate_id]

            result = CurationResult(
                candidate_id=row["id"],
                artist=row["artist"],
                title=row["title"],
                discovery_count=row["discovery_count"],
                decision=decision,
            )
            results.append(result)
            if progress:
                outcome = (
                    "fallback"
                    if decision.fallback
                    else "approved"
                    if decision.approved
                    else "rejected"
                )
                progress(
                    index,
                    total,
                    outcome,
                    f"{row['artist']} - {row['title']}: score={decision.score} {decision.reason}",
                )

        # Protect the live recommendation path from shadow quota use. The target
        # policy evaluates the exact captured cohort only after live scores have
        # been validated and persisted.
        if self.config.curation.shadow_policy == SCORER_POLICY_VERSION and not dry_run:
            try:
                self._curate_evidence_grounded(
                    dry_run=False,
                    limit=limit,
                    run_id=run_id,
                    recurate_rejected=recurate_rejected,
                    curator=curator,
                    progress=None,
                    shadow=True,
                    taste_intent=taste_intent,
                    taste_intent_hash=taste_intent_hash,
                    candidate_rows=rows,
                )
            except Exception as error:
                warning = {
                    "code": "shadow_curation_failed",
                    "policy_version": SCORER_POLICY_VERSION,
                    "message": str(error),
                }
                self.curation_warnings.append(warning)
                if progress:
                    progress(
                        total,
                        total,
                        "shadow-failed",
                        "Evidence-grounded shadow cohort failed without affecting "
                        f"live curation: {error}",
                    )

        return results

    def _curate_evidence_grounded(
        self,
        *,
        dry_run: bool,
        limit: int | None,
        run_id: int | None,
        recurate_rejected: bool,
        curator: object | None,
        progress: Callable[[int, int, str, str], None] | None,
        shadow: bool,
        taste_intent: dict[str, Any] | None,
        taste_intent_hash: str | None,
        candidate_rows: list[Any] | None = None,
    ) -> list[CurationResult]:
        """Run Gemini-owned scoring without publishing fallback scores."""
        if dry_run:
            raise ValueError("Evidence-grounded scoring does not publish dry-run heuristics")
        chunk_size = self.config.curation.effective_provider_batch_size
        if candidate_rows is not None:
            capacity = min(
                limit or self.config.curation.queue_capacity,
                self.config.curation.queue_capacity,
            )
            rows = candidate_rows[:capacity]
        elif run_id is not None:
            rows = self.db.candidates.unevaluated_run_candidates(run_id)
            capacity = min(
                limit or self.config.curation.queue_capacity,
                self.config.curation.queue_capacity,
            )
            rows = rows[:capacity]
        else:
            query_limit = min(
                limit or self.config.curation.queue_capacity,
                self.config.curation.queue_capacity,
            )
            rows = (
                self.db.candidates.rejected_candidates(query_limit)
                if recurate_rejected
                else self.db.candidates.unevaluated_candidates(
                    query_limit,
                    recent_days=self.config.curation.candidate_recent_days,
                )
            )
        rows = [
            row for row in rows if not self.db.candidates.candidate_has_blocked_role(int(row["id"]))
        ]
        if not rows:
            return []

        from crate_digger.curation.bifrost import EvidenceScoreOutput
        from crate_digger.taste import build_taste_intent

        if taste_intent is None:
            intent = build_taste_intent(
                self.config.taste_profile.model_dump(),
                policy_version=SCORER_POLICY_VERSION,
            )
            taste_intent = intent.model_dump(mode="json")
            taste_intent_hash = intent.canonical_hash
        elif taste_intent_hash is None:
            taste_intent_hash = canonical_hash(taste_intent)

        model_id = str(getattr(curator, "model_id", "unavailable"))
        constraints = recommendation_constraints(
            recommendation_score_cutoff=(self.config.curation.recommendation_score_cutoff),
            max_per_source_set=(self.config.curation.selector_recommendations.max_per_source_set),
            max_per_selector=(self.config.curation.selector_recommendations.max_per_selector),
        )
        packets: list[dict[str, Any]] = []
        row_map: dict[int, dict[str, Any]] = {}
        for row_value in rows:
            row = dict(row_value)
            candidate_id = int(row["id"])
            row_map[candidate_id] = row
            signal = self.db.candidates.candidate_signal(
                candidate_id,
                str(row["title"]),
                recent_days=self.config.curation.discovery_recent_days,
            )
            feedback = {
                "track": self.db.feedback.get_candidate_feedback(candidate_id),
                "producer": self.db.feedback.get_candidate_producer_feedback(candidate_id),
                "selector": self.db.feedback.get_candidate_selector_feedback(candidate_id),
            }
            role_evidence = self.db.candidates.candidate_scorecard(
                candidate_id,
                signal,
                self.db.library.get_artist_priority(str(row["artist"])),
                feedback,
                {
                    "familiarity": int(taste_intent["familiarity"]),
                    "selector_trust": int(taste_intent["selector_trust"]),
                    "exposure": int(taste_intent["exposure_preference"]["value"]),
                    "freshness": int(taste_intent["freshness"]["value"]),
                },
            )
            packets.append(
                {
                    **build_candidate_evidence_packet(
                        row=row,
                        signal=signal,
                        role_evidence=role_evidence,
                        taste_intent=taste_intent,
                        taste_intent_hash=taste_intent_hash,
                        prior_display_count=(
                            self.db.recommendations.recent_display_count(candidate_id)
                        ),
                        model_id=model_id,
                    ),
                    "recommendation_constraints": constraints,
                }
            )

        policy_hash = canonical_hash(
            {
                "policy": SCORER_POLICY_VERSION,
                "cutoff": self.config.curation.recommendation_score_cutoff,
            }
        )
        schema_hash = canonical_hash({"schema_version": EVIDENCE_SCHEMA_VERSION})
        prompt_hash = canonical_hash(EVIDENCE_GROUNDED_SCORER_PROMPT)
        cohort_id = self.db.recommendations.create_evidence_cohort(
            run_id=run_id,
            packets=packets,
            policy_hash=policy_hash,
            schema_hash=schema_hash,
            prompt_hash=prompt_hash,
            taste_intent_hash=taste_intent_hash,
            queue_capacity=self.config.curation.queue_capacity,
            recommendation_score_cutoff=(self.config.curation.recommendation_score_cutoff),
            shadow=shadow,
        )
        attempt_id = self.db.candidates.start_curation_attempt(
            cohort_id,
            self.config.curation.provider,
            model_id,
        )
        request_start = len(getattr(curator, "last_scorer_requests", []))
        response_start = len(getattr(curator, "last_scorer_responses", []))
        repair_start = len(getattr(curator, "last_scorer_repairs", []))
        chunks = [
            packets[index : index + chunk_size] for index in range(0, len(packets), chunk_size)
        ]
        initial_requests = [
            build_scorer_request(chunk, EVIDENCE_GROUNDED_SCORER_PROMPT) for chunk in chunks
        ]
        request_artifact: dict[str, Any] = {
            "contract_version": "evidence-grounded-request-bundle-v1",
            "requests": initial_requests,
            "evidence_hash": canonical_hash(packets),
        }
        request_artifact["request_hash"] = canonical_hash(request_artifact)
        self.db.recommendations.save_attempt_request(
            attempt_id,
            request_artifact,
            prompt_hash=prompt_hash,
            context_hash=taste_intent_hash,
            schema_hash=schema_hash,
            policy_hash=policy_hash,
        )
        try:
            if curator is None or not hasattr(curator, "evaluate_scores"):
                raise RuntimeError("Evidence-grounded scorer provider is not available")
            scores: dict[int, EvidenceScoreOutput] = {}
            for chunk in chunks:
                raw_scores = curator.evaluate_scores(chunk)
                scores.update(
                    {
                        int(candidate_id): (
                            value
                            if isinstance(value, EvidenceScoreOutput)
                            else EvidenceScoreOutput.model_validate(value)
                        )
                        for candidate_id, value in raw_scores.items()
                    }
                )
            if set(scores) != {int(packet["candidate_id"]) for packet in packets}:
                raise ValueError("Provider did not score the complete evidence cohort")
            if len(chunks) > 1:
                if not hasattr(curator, "calibrate_scores"):
                    raise RuntimeError(
                        "Multi-batch evidence scoring requires a final Gemini calibration pass"
                    )
                raw_calibrated = curator.calibrate_scores(packets, scores)
                scores = {
                    int(candidate_id): (
                        value
                        if isinstance(value, EvidenceScoreOutput)
                        else EvidenceScoreOutput.model_validate(value)
                    )
                    for candidate_id, value in raw_calibrated.items()
                }
                if set(scores) != {int(packet["candidate_id"]) for packet in packets}:
                    raise ValueError("Calibration did not return the complete cohort")

            validate_selector_only_concentration(
                (packet_recommendation_evidence(packet) for packet in packets),
                {
                    candidate_id
                    for candidate_id, item in scores.items()
                    if item.score >= self.config.curation.recommendation_score_cutoff
                },
                max_per_source_set=(
                    self.config.curation.selector_recommendations.max_per_source_set
                ),
                max_per_selector=(self.config.curation.selector_recommendations.max_per_selector),
            )
            ordered = sorted(scores.values(), key=lambda item: (-item.score, item.candidate_id))
            repairs = list(getattr(curator, "last_scorer_repairs", []))[repair_start:]
            decisions = {
                item.candidate_id: CurationDecision(
                    approved=(item.score >= self.config.curation.recommendation_score_cutoff),
                    score=item.score,
                    reason=item.reason,
                    musical_judgment=item.musical_judgment,
                    evidence_ids=item.evidence_ids,
                    tags=item.tags,
                    risk_flags=item.risk_flags,
                    scorecard={
                        **next(
                            packet
                            for packet in packets
                            if int(packet["candidate_id"]) == item.candidate_id
                        ),
                        "recommendation": {
                            "policy_version": SCORER_POLICY_VERSION,
                            "score": item.score,
                            "recommendation_score_cutoff": (
                                self.config.curation.recommendation_score_cutoff
                            ),
                            "approved": (
                                item.score >= self.config.curation.recommendation_score_cutoff
                            ),
                            "rank": rank,
                            "evidence_ids": item.evidence_ids,
                            "reason": item.reason,
                            "musical_judgment": item.musical_judgment,
                        },
                    },
                    prompt_version=SCORER_PROMPT_VERSION,
                    model_id=model_id,
                    rank=rank,
                    ordering_rationale=(
                        "Derived from Gemini score descending, then candidate ID ascending."
                    ),
                    material_deviations=(
                        ["Provider response required one validation repair."]
                        if any(repairs)
                        else []
                    ),
                    fallback=False,
                )
                for rank, item in enumerate(ordered, start=1)
            }
            live_requests = list(getattr(curator, "last_scorer_requests", []))[request_start:]
            if live_requests:
                request_artifact = {
                    **request_artifact,
                    "requests": live_requests,
                }
                request_artifact["request_hash"] = canonical_hash(request_artifact)
                self.db.recommendations.save_attempt_request(
                    attempt_id,
                    request_artifact,
                    prompt_hash=prompt_hash,
                    context_hash=taste_intent_hash,
                    schema_hash=schema_hash,
                    policy_hash=policy_hash,
                )
            response_artifact = {
                "contract_version": "evidence-grounded-response-bundle-v1",
                "responses": list(getattr(curator, "last_scorer_responses", []))[response_start:]
                or [{"results": [item.model_dump(mode="json") for item in ordered]}],
                "repairs": repairs,
            }
            self.db.recommendations.complete_evidence_cohort(
                cohort_id=cohort_id,
                attempt_id=attempt_id,
                packets=packets,
                decisions=decisions,
                response_artifact=response_artifact,
                shadow=shadow,
            )
        except Exception as error:
            live_requests = list(getattr(curator, "last_scorer_requests", []))[request_start:]
            if live_requests:
                request_artifact["requests"] = live_requests
                request_artifact["request_hash"] = canonical_hash(request_artifact)
                self.db.recommendations.save_attempt_request(
                    attempt_id,
                    request_artifact,
                    prompt_hash=prompt_hash,
                    context_hash=taste_intent_hash,
                    schema_hash=schema_hash,
                    policy_hash=policy_hash,
                )
            self.db.recommendations.fail_evidence_cohort(
                cohort_id=cohort_id,
                attempt_id=attempt_id,
                error=f"{error.__class__.__name__}: {error}"[:2000],
                response_artifact={
                    "responses": list(getattr(curator, "last_scorer_responses", []))[
                        response_start:
                    ]
                },
            )
            raise CurationProviderFailure(
                "LLM curation failed; no scores were published and the existing "
                f"queue was preserved. {error.__class__.__name__}: {error}",
                policy_version=SCORER_POLICY_VERSION,
                cohort_id=cohort_id,
            ) from error

        results = [
            CurationResult(
                candidate_id=candidate_id,
                artist=str(row_map[candidate_id]["artist"]),
                title=str(row_map[candidate_id]["title"]),
                discovery_count=int(row_map[candidate_id]["discovery_count"]),
                decision=decision,
            )
            for candidate_id, decision in sorted(
                decisions.items(), key=lambda item: item[1].rank or 0
            )
        ]
        if progress:
            for index, result in enumerate(results, start=1):
                progress(
                    index,
                    len(results),
                    "shadow"
                    if shadow
                    else ("approved" if result.decision.approved else "rejected"),
                    f"{result.artist} - {result.title}: score={result.decision.score}",
                )
        return results

    def _curate_alignment(
        self,
        *,
        dry_run: bool,
        limit: int | None,
        run_id: int | None,
        recurate_rejected: bool,
        curator: object | None,
        progress: Callable[[int, int, str, str], None] | None,
        shadow: bool,
    ) -> list[CurationResult]:
        """Orchestrate alignment v2 while keeping scoring and allocation pure."""
        capacity = min(
            limit or self.config.curation.queue_capacity, self.config.curation.queue_capacity
        )
        if run_id is not None:
            rows = self.db.candidates.unevaluated_run_candidates(run_id)
        else:
            consideration_limit = max(capacity * 10, 500)
            rows = (
                self.db.candidates.rejected_candidates(consideration_limit)
                if recurate_rejected
                else self.db.candidates.unevaluated_candidates(
                    consideration_limit,
                    recent_days=self.config.curation.candidate_recent_days,
                )
            )
        if not rows:
            return []

        collection_profile = self.db.recommendations.latest_collection_profile()
        taste_profile = self.config.taste_profile.model_dump()
        scored: list[ScoredCandidate] = []
        row_map: dict[int, Any] = {}
        for row in rows:
            candidate_id = int(row["id"])
            if self.db.candidates.candidate_has_blocked_role(candidate_id):
                continue
            signal = cast(
                dict[str, Any],
                self.db.candidates.candidate_signal(
                    candidate_id,
                    row["title"],
                    recent_days=self.config.curation.discovery_recent_days,
                ),
            )
            feedback = {
                "track": self.db.feedback.get_candidate_feedback(candidate_id),
                "producer": self.db.feedback.get_candidate_producer_feedback(candidate_id),
                "selector": self.db.feedback.get_candidate_selector_feedback(candidate_id),
            }
            feedback_evidence = self.db.feedback.candidate_feedback_evidence(candidate_id)
            artist_priority = self.db.library.get_artist_priority(row["artist"])
            legacy_scorecard = cast(
                dict[str, Any],
                self.db.candidates.candidate_scorecard(
                    candidate_id,
                    signal,
                    artist_priority,
                    feedback,
                    taste_profile,
                ),
            )
            snapshot = {
                **legacy_scorecard,
                "candidate_id": candidate_id,
                "genres": signal["genres"] or ([row["genre"]] if row["genre"] else []),
                "bpm": row["bpm"],
                "key": row["key"],
                "has_feedback": bool(feedback_evidence),
                "feedback_evidence": feedback_evidence,
                "recent_display_count": self.db.recommendations.recent_display_count(candidate_id),
            }
            alignment_scorecard = score_candidate(
                snapshot,
                collection_profile,
                self.config.curation.alignment,
            )
            producers = tuple(
                str(item.get("entity_id") or item.get("name"))
                for item in legacy_scorecard.get("producers", [])
                if "artist" in item.get("candidate_credit_roles", [])
            )
            selectors = tuple(
                str(item.get("entity_id") or item.get("name"))
                for item in legacy_scorecard.get("selectors", [])
            )
            source_sets = tuple(
                str(item.get("id") or item.get("source_set_id") or item.get("raw_url"))
                for item in legacy_scorecard.get("provenance", {}).get("source_sets", [])
            )
            scored.append(
                ScoredCandidate(
                    candidate_id=candidate_id,
                    artist=str(row["artist"]),
                    title=str(row["title"]),
                    scorecard=alignment_scorecard,
                    primary_producers=producers,
                    selectors=selectors,
                    source_sets=source_sets,
                    canonical_work_key=canonical_work_key(row["artist"], row["title"]),
                )
            )
            row_map[candidate_id] = row

        if not scored:
            return []
        capacity = min(capacity, len(scored))
        base_shares = cast(
            dict[Any, float],
            self.config.curation.alignment.lanes.model_dump(),
        )
        shares = effective_lane_shares(
            base_shares,
            familiarity=taste_profile["familiarity"],
            selector_trust=taste_profile["selector_trust"],
            minimum_exploration_share=(self.config.curation.alignment.minimum_exploration_share),
        )
        lane_counts = allocate_lane_counts(capacity, shares)
        seed = derive_exploration_seed("alignment-baseline-v1", run_id, scored)
        allocation = assign_lanes(scored, lane_counts, seed)

        run_context = self.curation_context() if self.config.curation.use_run_context else None
        request_candidates = [
            {
                "candidate_id": item.candidate.candidate_id,
                "artist": item.candidate.artist,
                "title": item.candidate.title,
                "lane": item.lane,
                "baseline_score": item.candidate.scorecard.exploitation_score,
                "scorecard": item.candidate.scorecard.model_dump(mode="json"),
            }
            for item in allocation.selected
        ]
        from crate_digger.curation.bifrost import build_modifier_request
        from crate_digger.curation.prompts import ALIGNMENT_MODIFIER_PROMPT

        batch_size = self.config.curation.effective_provider_batch_size
        request_batches = [
            build_modifier_request(
                request_candidates[index : index + batch_size],
                run_context,
            )
            for index in range(0, len(request_candidates), batch_size)
        ]
        request_artifact = {
            "contract_version": "alignment-modifier-v1",
            "policy_version": "alignment_v2",
            "batches": request_batches,
        }
        request_artifact["request_hash"] = hashlib.sha256(
            json.dumps(
                request_artifact,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        self.last_alignment_request_artifact = request_artifact
        policy_json = json.dumps(
            self.config.curation.alignment.model_dump(),
            sort_keys=True,
            separators=(",", ":"),
        )
        policy_hash = hashlib.sha256(policy_json.encode("utf-8")).hexdigest()
        schema_json = json.dumps(
            CandidateAlignmentScorecardV2.model_json_schema(),
            sort_keys=True,
            separators=(",", ":"),
        )
        schema_hash = hashlib.sha256(schema_json.encode("utf-8")).hexdigest()
        prompt_hash = hashlib.sha256(ALIGNMENT_MODIFIER_PROMPT.encode("utf-8")).hexdigest()
        context_hash = (
            hashlib.sha256(
                json.dumps(run_context, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            if run_context
            else None
        )

        cohort_id: int | None = None
        attempt_id: int | None = None
        if not dry_run:
            cohort_id = self.db.recommendations.create_alignment_cohort(
                run_id=run_id,
                max_size=len(allocation.selected),
                policy_hash=policy_hash,
                scorecard_schema_hash=schema_hash,
                prompt_hash=prompt_hash,
                context_hash=context_hash,
                allocation_seed=seed,
                queue_capacity=capacity,
                shadow=shadow,
            )
            attempt_id = self.db.candidates.start_curation_attempt(
                cohort_id,
                self.config.curation.provider if curator else "deterministic",
                getattr(curator, "model_id", None),
            )
            self.db.recommendations.save_attempt_request(
                attempt_id,
                request_artifact,
                prompt_hash=prompt_hash,
                context_hash=context_hash,
                schema_hash=schema_hash,
                policy_hash=policy_hash,
            )

        modifiers: dict[int, LLMModifierOutput] = {}
        response_batches: list[dict[str, Any]] = []
        provider_error: Exception | None = None
        if curator is not None and hasattr(curator, "evaluate_modifiers"):
            for index in range(0, len(request_candidates), batch_size):
                batch = request_candidates[index : index + batch_size]
                try:
                    modifiers.update(curator.evaluate_modifiers(batch, run_context))
                    response_batches.append(
                        {
                            **cast(
                                dict[str, Any],
                                getattr(curator, "last_modifier_response", None) or {"results": []},
                            ),
                            "repaired": bool(getattr(curator, "last_modifier_repaired", False)),
                        }
                    )
                except Exception as error:
                    provider_error = error
                    response_batches.append(
                        {
                            "results": [],
                            "error": f"{error.__class__.__name__}: {error}"[:1000],
                        }
                    )
                    break
        elif not dry_run:
            provider_error = RuntimeError(
                "The configured curation provider does not support alignment modifiers"
            )

        if provider_error is not None:
            error_summary = (f"{provider_error.__class__.__name__}: {provider_error}")[:2000]
            if cohort_id is not None and attempt_id is not None:
                self.db.recommendations.save_attempt_response(
                    attempt_id,
                    {
                        "contract_version": "alignment-modifier-v1",
                        "batches": response_batches,
                        "error": error_summary,
                    },
                )
                self.db.candidates.finish_curation_attempt(
                    cohort_id,
                    attempt_id,
                    {},
                    status="provider_failed",
                    error=error_summary,
                )
                self.db.candidates.fail_curation_cohort(cohort_id)
            raise CurationProviderFailure(
                "LLM curation failed; no scores were published and the existing "
                f"queue was preserved. {error_summary}",
                policy_version="alignment_v2",
                cohort_id=cohort_id,
            ) from provider_error

        for item in allocation.selected:
            modifiers.setdefault(
                item.candidate.candidate_id,
                LLMModifierOutput(
                    candidate_id=item.candidate.candidate_id,
                    modifier=0,
                    reason=(
                        "Dry-run request preview; no provider adjustment."
                        if curator is None
                        else "No provider adjustment."
                    ),
                    risk_flags=[],
                ),
            )

        queue = rerank_queue(
            allocation.selected,
            modifiers,
            self.config.curation.alignment,
        )
        converted: dict[int, CurationDecision] = {}
        for decision in queue.decisions:
            candidate = next(item for item in scored if item.candidate_id == decision.candidate_id)
            scorecard = candidate.scorecard.model_dump(mode="json")
            scorecard["recommendation"] = decision.model_dump(mode="json")
            converted[decision.candidate_id] = CurationDecision(
                approved=True,
                score=int(round(decision.final_score)),
                reason=" ".join(
                    value
                    for value in (
                        decision.deterministic_explanation,
                        decision.llm_explanation,
                    )
                    if value
                ),
                tags=decision.tags,
                risk_flags=decision.risk_flags,
                scorecard=scorecard,
                prompt_version="2026-07-alignment-modifier-v1",
                model_id=getattr(curator, "model_id", "deterministic-alignment-v2"),
                rank=decision.final_rank,
                ordering_rationale=decision.deterministic_explanation,
                material_deviations=(decision.diversity_adjustments + decision.relaxations),
                fallback=False,
            )

        if cohort_id is not None and attempt_id is not None:
            try:
                self.db.recommendations.persist_alignment_snapshots(
                    cohort_id,
                    scored,
                    allocation.selected,
                    queue.decisions,
                )
                if shadow:
                    self.db.candidates.finish_curation_attempt(
                        cohort_id,
                        attempt_id,
                        converted,
                        status="completed",
                    )
                else:
                    self.db.candidates.complete_curation_attempt(
                        cohort_id,
                        attempt_id,
                        converted,
                        fallback=False,
                    )
                self.db.recommendations.save_attempt_response(
                    attempt_id,
                    {
                        "contract_version": "alignment-modifier-v1",
                        "batches": response_batches,
                        "fallback": False,
                    },
                )
            except Exception:
                self.db.candidates.fail_curation_cohort(cohort_id)
                raise

        results = [
            CurationResult(
                candidate_id=decision.candidate_id,
                artist=str(row_map[decision.candidate_id]["artist"]),
                title=str(row_map[decision.candidate_id]["title"]),
                discovery_count=int(row_map[decision.candidate_id]["discovery_count"]),
                decision=converted[decision.candidate_id],
            )
            for decision in queue.decisions
        ]
        if progress and not shadow:
            for index, result in enumerate(results, start=1):
                recommendation = result.decision.scorecard.get("recommendation", {})
                modifier = int(recommendation.get("modifier", 0))
                progress(
                    index,
                    len(results),
                    "fallback" if result.decision.fallback else "selected",
                    (
                        f"{result.artist} - {result.title}: "
                        f"lane={str(recommendation.get('lane', 'unavailable')).replace('_', ' ')} "
                        f"baseline={float(recommendation.get('baseline_score', 0)):.1f} "
                        f"modifier={modifier:+d} "
                        f"final={float(recommendation.get('final_score', 0)):.1f} "
                        f"confidence={float(recommendation.get('confidence', 0)):.0f}%"
                    ),
                )
        return results

    def alignment_request_preview(
        self,
        limit: int | None = None,
        *,
        run_id: int | None = None,
        cohort_id: int | None = None,
    ) -> dict[str, Any]:
        """Build the exact alignment request without provider access or persistence."""
        self.init_db()
        if cohort_id is not None:
            artifact = self.db.recommendations.cohort_request_artifact(cohort_id)
            if artifact is None:
                raise ValueError(f"Cohort {cohort_id} has no request artifact")
            return artifact
        self._curate_alignment(
            dry_run=True,
            limit=limit,
            run_id=run_id,
            recurate_rejected=False,
            curator=None,
            progress=None,
            shadow=False,
        )
        return self.last_alignment_request_artifact or {
            "contract_version": "alignment-modifier-v1",
            "policy_version": "alignment_v2",
            "batches": [],
        }

    @staticmethod
    def _evaluate_chunk_with_validation_retry(
        curator: object,
        chunk: list[CandidatePayload],
        chunk_index: int,
        chunk_count: int,
        progress: Callable[[int, int, str, str], None] | None,
        total: int,
        processed_before: int,
        *,
        recommendation_score_cutoff: int,
        max_per_source_set: int,
        max_per_selector: int,
    ) -> dict[int, CurationDecision]:
        try:
            decisions = cast(Curator, curator).evaluate_batch(chunk)
            decisions = Pipeline._derive_live_approvals(decisions, recommendation_score_cutoff)
            Pipeline._validate_cohort_decisions(
                chunk,
                decisions,
                max_per_source_set=max_per_source_set,
                max_per_selector=max_per_selector,
            )
            return decisions
        except ValueError as error:
            if progress:
                progress(
                    processed_before,
                    total,
                    "retry",
                    f"LLM batch {chunk_index}/{chunk_count} returned invalid structured output; "
                    f"retrying once. {str(error)[:200]}",
                )
            repair_batch = getattr(curator, "repair_batch", None)
            decisions = (
                repair_batch(chunk, error)
                if callable(repair_batch)
                else cast(Curator, curator).evaluate_batch(chunk)
            )
            decisions = Pipeline._derive_live_approvals(decisions, recommendation_score_cutoff)
            Pipeline._validate_cohort_decisions(
                chunk,
                decisions,
                max_per_source_set=max_per_source_set,
                max_per_selector=max_per_selector,
            )
            return decisions

    @staticmethod
    def _derive_live_approvals(
        decisions: dict[int, CurationDecision],
        recommendation_score_cutoff: int,
    ) -> dict[int, CurationDecision]:
        return {
            candidate_id: decision.model_copy(
                update={
                    "approved": decision.score >= recommendation_score_cutoff,
                    "fallback": False,
                }
            )
            for candidate_id, decision in decisions.items()
        }

    @staticmethod
    def _rank_existing_llm_scores(
        decisions: dict[int, CurationDecision],
    ) -> dict[int, int]:
        ordered_ids = sorted(
            decisions,
            key=lambda candidate_id: (
                not decisions[candidate_id].approved,
                -decisions[candidate_id].score,
                candidate_id,
            ),
        )
        return {candidate_id: rank for rank, candidate_id in enumerate(ordered_ids, start=1)}

    @staticmethod
    def _validate_cohort_decisions(
        payloads: list[CandidatePayload],
        decisions: dict[int, CurationDecision],
        *,
        max_per_source_set: int,
        max_per_selector: int,
    ) -> None:
        expected_ids = {payload.candidate_id for payload in payloads}
        received_ids = set(decisions)
        if received_ids != expected_ids:
            raise ValueError(
                "Invalid closed-cohort decisions: "
                f"expected IDs {sorted(expected_ids)}, received {sorted(received_ids)}"
            )
        ranks = sorted(
            decision.rank for decision in decisions.values() if decision.rank is not None
        )
        expected_ranks = list(range(1, len(payloads) + 1))
        if len(ranks) != len(payloads) or ranks != expected_ranks:
            raise ValueError(
                f"Closed-cohort ranks must be unique and contiguous 1..{len(payloads)}: {ranks}"
            )
        validate_selector_only_concentration(
            (legacy_recommendation_evidence(payload) for payload in payloads),
            {candidate_id for candidate_id, decision in decisions.items() if decision.approved},
            max_per_source_set=max_per_source_set,
            max_per_selector=max_per_selector,
        )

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
        extracted = (
            self.extract_1001tracklists_with_stats()[0]
            if self.config.tracklists_1001.enabled
            else 0
        )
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
