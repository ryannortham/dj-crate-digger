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

    def create_discovery_plan(
        self,
        extract_anchors: int | None = None,
        extract_backfill: int | None = None,
        sets_per_anchor: int | None = None,
        profile: dict[str, int] | None = None,
        selectors: list[str] | None = None,
    ) -> dict[str, object]:
        self.init_db()
        from crate_digger.taste import (
            DiscoveryPlanSource,
            apply_taste_profile,
            plan_discovery_sources,
        )

        profile = profile or self.config.taste_profile.model_dump()
        effects = apply_taste_profile(self.config)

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
        settings = {
            "tracklists_1001": self.config.tracklists_1001.model_dump(mode="json"),
            "playwright": self.config.playwright.model_dump(mode="json"),
        }
        settings["tracklists_1001"].update(
            {
                "max_anchor_artists": anchor_limit,
                "max_anchor_backfill_artists": backfill_limit,
                "max_tracklists_per_search": sets_limit,
            }
        )

        if selectors and len(selectors) > 0:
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
                    evidence={},
                    score=100.0,
                    reason="Explicitly requested",
                )
                for s in selectors
            ]
            cooled_down = 0
        else:
            cooldowns = {
                "productive": self.config.tracklists_1001.anchor_cooldown_productive_hours,
                "empty": self.config.tracklists_1001.anchor_cooldown_empty_hours,
                "error": self.config.tracklists_1001.anchor_cooldown_error_hours,
                "aborted": self.config.tracklists_1001.anchor_cooldown_error_hours,
            }
            candidates, cooled_down = self.db.library.available_anchor_candidates(
                "1001tracklists",
                cooldowns,
                self.config.tracklists_1001.respect_anchor_cooldown,
            )
            sources = plan_discovery_sources(
                candidates,
                familiarity=profile.get("familiarity", 50),
                selector_trust=profile.get("selector_trust", 50),
                primary_limit=anchor_limit,
                backfill_limit=backfill_limit,
                min_priority_score=self.config.tracklists_1001.min_anchor_priority,
            )

        return self.db.plans.create(profile, effects, settings, sources, cooled_down)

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
        if plan is not None:
            anchor_artists = [s["name"] for s in plan["sources"]]
            cooled_down = plan.get("cooled_down_sources", 0)
            settings = plan.get("settings", {}).get("tracklists_1001", {})
            if "max_anchor_artists" in settings:
                anchor_limit = settings["max_anchor_artists"]
            if "max_anchor_backfill_artists" in settings:
                backfill_limit = settings["max_anchor_backfill_artists"]
            if "max_tracklists_per_search" in settings:
                sets_limit = settings["max_tracklists_per_search"]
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
            return 0, ExtractionResult(discoveries=[], stats=stats)

        extractor_config = self.config.tracklists_1001.model_copy(
            update={
                "max_anchor_artists": anchor_limit,
                "max_anchor_backfill_artists": backfill_limit,
                "max_tracklists_per_search": sets_limit,
            }
        )
        playwright_config = self.config.playwright

        if plan is not None:
            settings = plan.get("settings", {})
            if "tracklists_1001" in settings:
                # Re-validate (not model_copy) so JSON-serialized string paths from the
                # persisted plan coerce back to Path; model_copy skips validation.
                extractor_config = self.config.tracklists_1001.__class__.model_validate(
                    {**self.config.tracklists_1001.model_dump(), **settings["tracklists_1001"]}
                )
            if "playwright" in settings:
                playwright_config = self.config.playwright.__class__.model_validate(
                    {**self.config.playwright.model_dump(), **settings["playwright"]}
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
        chunk_size = self.config.curation.max_candidates_per_run
        if run_id is not None:
            rows = self.db.candidates.unevaluated_run_candidates(run_id)
            if limit is not None:
                rows = rows[:limit]
        else:
            query_limit = limit if limit is not None else chunk_size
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
            payload = CandidatePayload.from_db_row(row, signal, artist_priority, feedback=feedback)
            payloads.append(
                payload.model_copy(
                    update={
                        "scorecard": self.db.candidates.candidate_scorecard(
                            row["id"], signal, artist_priority, feedback, taste_profile
                        )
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

        had_fallback = False
        decisions: dict[int, CurationDecision] = {}
        provider_errors: list[str] = []

        provider = self.config.curation.provider
        model_id = getattr(curator, "model_id", None)
        if cohort_id is not None:
            attempt_id = self.db.candidates.start_curation_attempt(cohort_id, provider, model_id)

        chunks = [
            payloads[index : index + chunk_size] for index in range(0, len(payloads), chunk_size)
        ]
        for chunk_index, chunk in enumerate(chunks, start=1):
            try:
                chunk_decisions = self._evaluate_chunk_with_validation_retry(
                    curator,
                    chunk,
                    chunk_index,
                    len(chunks),
                    progress,
                    total,
                    min((chunk_index - 1) * chunk_size, total),
                )
            except Exception as error:
                if not self.config.curation.continue_on_error:
                    if cohort_id is not None and attempt_id is not None:
                        self.db.candidates.finish_curation_attempt(
                            cohort_id,
                            attempt_id,
                            {},
                            status="provider_failed",
                            error=str(error),
                        )
                        self.db.candidates.fail_curation_cohort(cohort_id)
                    raise

                had_fallback = True
                fallback_summary = (f"batch {chunk_index}: {error.__class__.__name__}: {error}")[
                    :240
                ]
                provider_errors.append(fallback_summary)
                if progress:
                    progress(
                        min((chunk_index - 1) * chunk_size, total),
                        total,
                        "fallback",
                        "LLM batch validation failed; using deterministic fallback for "
                        f"this batch only. {fallback_summary}",
                    )
                from crate_digger.curation.bifrost import HeuristicCurator

                fallback_curator = HeuristicCurator({}, cause=fallback_summary)
                try:
                    chunk_decisions = fallback_curator.evaluate_batch(chunk)
                    self._validate_cohort_decisions(chunk, chunk_decisions)
                except Exception as fallback_error:
                    if cohort_id is not None and attempt_id is not None:
                        self.db.candidates.finish_curation_attempt(
                            cohort_id,
                            attempt_id,
                            {},
                            status="invalid",
                            error=str(fallback_error),
                        )
                        self.db.candidates.fail_curation_cohort(cohort_id)
                    raise RuntimeError(
                        f"Deterministic curation fallback failed for batch {chunk_index}"
                    ) from fallback_error
            decisions.update(chunk_decisions)

        if provider_errors and cohort_id is not None and attempt_id is not None:
            self.db.candidates.finish_curation_attempt(
                cohort_id,
                attempt_id,
                {},
                status="provider_failed",
                error=" | ".join(provider_errors),
            )
            attempt_id = self.db.candidates.start_curation_attempt(cohort_id, "fallback", None)

        rerank_repaired = False
        rerank_error: str | None = None
        global_rationales: dict[int, str] = {}
        if len(chunks) > 1 and hasattr(curator, "rerank_batch"):
            try:
                global_ranks, global_rationales, rerank_repaired = curator.rerank_batch(
                    payloads, decisions
                )
            except Exception as error:
                rerank_error = f"{error.__class__.__name__}: {error}"[:240]
                global_ranks = self._deterministic_global_ranks(decisions)
                if progress:
                    progress(
                        total,
                        total,
                        "fallback",
                        "Global LLM rerank failed; using deterministic cross-batch order. "
                        + rerank_error,
                    )
        elif len(chunks) > 1:
            global_ranks = self._deterministic_global_ranks(decisions)
        else:
            global_ranks = {
                candidate_id: decision.rank or 1 for candidate_id, decision in decisions.items()
            }

        final_decisions: dict[int, CurationDecision] = {}
        for candidate_id, decision in decisions.items():
            deviations = list(decision.material_deviations)
            risk_flags = list(decision.risk_flags)
            if rerank_repaired:
                deviations.append(
                    "Final cross-batch ranks were duplicate or non-contiguous and were normalized."
                )
            if rerank_error:
                deviations.append(
                    "Global LLM rerank failed; deterministic score order was used: " + rerank_error
                )
                if "global-rerank-fallback" not in risk_flags:
                    risk_flags.append("global-rerank-fallback")
            final_decisions[candidate_id] = decision.model_copy(
                update={
                    "rank": global_ranks[candidate_id],
                    "ordering_rationale": global_rationales.get(
                        candidate_id, decision.ordering_rationale
                    ),
                    "material_deviations": deviations,
                    "risk_flags": risk_flags,
                }
            )

        self._validate_cohort_decisions(payloads, final_decisions)

        if cohort_id is not None and attempt_id is not None:
            try:
                self.db.candidates.complete_curation_attempt(
                    cohort_id,
                    attempt_id,
                    final_decisions,
                    fallback=had_fallback,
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

        return results

    @staticmethod
    def _evaluate_chunk_with_validation_retry(
        curator: object,
        chunk: list[CandidatePayload],
        chunk_index: int,
        chunk_count: int,
        progress: Callable[[int, int, str, str], None] | None,
        total: int,
        processed_before: int,
    ) -> dict[int, CurationDecision]:
        try:
            decisions = curator.evaluate_batch(chunk)
            Pipeline._validate_cohort_decisions(chunk, decisions)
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
            decisions = curator.evaluate_batch(chunk)
            Pipeline._validate_cohort_decisions(chunk, decisions)
            return decisions

    @staticmethod
    def _deterministic_global_ranks(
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
        payloads: list[CandidatePayload], decisions: dict[int, CurationDecision]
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
