import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from crate_digger.config import AppConfig
from crate_digger.curation.bifrost import curation_error_decision
from crate_digger.curation.prompts import SYSTEM_PROMPT
from crate_digger.db import Database
from crate_digger.loaders.tidal import TidalLoader
from crate_digger.models import CurationDecision, Discovery, RekordboxTrack
from crate_digger.pipeline import Pipeline
from crate_digger.reporting import investigation_rows
from crate_digger.track_utils import (
    AffinityArtist,
    extract_title_credits,
    is_unknown_track,
    match_title_credits,
    selector_from_tracklist_title,
)


def test_prompt_allows_recognisable_tracks_without_cheese() -> None:
    assert "final 0-100 score" in SYSTEM_PROMPT
    assert "distinct_sets" in SYSTEM_PROMPT
    assert "never trusted by implication" in SYSTEM_PROMPT
    assert "cheesy" not in SYSTEM_PROMPT.lower()


def test_scorecard_keeps_track_circulation_separate_from_selector_quality(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    for index, selector in enumerate(("Selector One", "Selector Two"), start=1):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Producer One",
                title="Circulating Track",
                source="1001tracklists",
                source_url=f"https://example.test/set-{index}",
                context={"tracklist_title": f"{selector} @ Club"},
            )
        )

    candidate = db.candidates.unevaluated_candidates(1)[0]
    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])
    scorecard = db.candidates.candidate_scorecard(
        candidate["id"], signal, artist_priority=42.0, feedback={"track": 0, "producer": 0, "selector": 0}
    )

    assert scorecard["track_circulation"] == {
        "distinct_sets": 2,
        "distinct_selectors": 2,
        "signal": "moderate",
    }
    assert all(selector["adopted_discoveries"] == 0 for selector in scorecard["selectors"])


def test_blocked_role_excludes_candidate_from_curation(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Blocked Producer",
            title="Blocked Track",
            source="1001tracklists",
            source_url="https://example.test/blocked",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    with db.connect() as conn:
        entity = conn.execute("SELECT id FROM entities WHERE canonical_name = 'blocked producer'").fetchone()
    assert entity
    db.entities.set_preference(entity["id"], "producer", "block")

    assert db.candidates.candidate_has_blocked_role(candidate["id"])


def test_disconnected_selector_is_not_an_exploration_anchor(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Unknown Producer",
            title="Unknown Track",
            source="1001tracklists",
            source_url="https://example.test/unknown",
            context={"tracklist_title": "Alphabetical Selector @ Club"},
        )
    )

    assert db.library.anchor_candidates() == []


def test_selector_who_only_played_collection_producer_is_not_an_anchor(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Collection Producer",
                title="Owned Track",
                canonical_artist="collection producer",
                canonical_title="owned track",
                canonical_key="collection producer:owned track",
            )
        ]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Collection Producer",
            title="Discovered Track",
            source="1001tracklists",
            source_url="https://example.test/selector-only",
            context={"tracklist_title": "Unknown Selector @ Club"},
        )
    )

    assert all(anchor.name != "Unknown Selector" for anchor in db.library.anchor_candidates())


def test_dual_role_entity_is_searched_once_as_collection_producer(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Dual Role",
                title="Owned Track",
                canonical_artist="dual role",
                canonical_title="owned track",
                canonical_key="dual role:owned track",
            )
        ]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Dual Role",
            title="New Track",
            source="1001tracklists",
            source_url="https://example.test/dual-role",
            context={"tracklist_title": "Dual Role @ Club"},
        )
    )
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Dual Role",
                title="Owned Track",
                canonical_artist="dual role",
                canonical_title="owned track",
                canonical_key="dual role:owned track",
            )
        ]
    )

    anchors = db.library.anchor_candidates()

    assert [anchor.canonical_name for anchor in anchors].count("dual role") == 1
    assert anchors[0].entity_type == "producer"


def test_run_curation_never_includes_historical_backlog(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Old Artist",
            title="Old Track",
            source="1001tracklists",
            source_url="https://example.test/old",
        )
    )
    run_id = db.candidates.start_dig_run()
    db.candidates.upsert_discovery(
        Discovery(
            artist="New Artist",
            title="New Track",
            source="1001tracklists",
            source_url="https://example.test/new",
        ),
        run_id=run_id,
    )

    rows = db.candidates.unevaluated_run_candidates(run_id)

    assert [(row["artist"], row["title"]) for row in rows] == [("New Artist", "New Track")]


def test_recent_empty_anchor_check_is_cooled_down(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    now = datetime.now(UTC).isoformat()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO artist_scores (
                canonical_artist, display_artist, track_count, newest_added,
                newest_year, total_plays, rated_tracks, priority_score,
                in_recent_window, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("empty artist", "Empty Artist", 3, now, None, 0, 0, 10, 1, now),
        )
    db.library.save_anchor_search_checks(
        "1001tracklists",
        [{"artist": "Empty Artist", "outcome": "empty", "loaded": 0}],
    )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"empty": 72}, respect_cooldown=True
    )

    assert eligible == []
    assert cooled_down == 1


def test_cooldowned_top_sources_are_replaced_by_collection_backfill(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    now = datetime.now(UTC).isoformat()
    with db.connect() as conn:
        for index in range(1, 5):
            canonical = f"producer {index}"
            conn.execute(
                """
                INSERT INTO artist_scores (
                    canonical_artist, display_artist, track_count, newest_added, newest_year,
                    total_plays, rated_tracks, priority_score, in_recent_window, updated_at
                ) VALUES (?, ?, 1, ?, NULL, 0, 0, ?, 1, ?)
                """,
                (canonical, f"Producer {index}", now, 100 - index, now),
            )
        for index in (1, 2):
            conn.execute(
                """
                INSERT INTO anchor_search_checks (
                    source, canonical_artist, display_artist, checked_at, outcome
                ) VALUES ('1001tracklists', ?, ?, ?, 'productive')
                """,
                (f"producer {index}", f"Producer {index}", now),
            )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"productive": 12}, limit=2, backfill_cap=2
    )

    assert eligible == ["Producer 3", "Producer 4"]
    assert cooled_down == 2


def test_ignore_anchor_cooldown_returns_recently_checked_anchor(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    now = datetime.now(UTC).isoformat()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO artist_scores (
                canonical_artist, display_artist, track_count, newest_added,
                newest_year, total_plays, rated_tracks, priority_score,
                in_recent_window, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("empty artist", "Empty Artist", 3, now, None, 0, 0, 10, 1, now),
        )
    db.library.save_anchor_search_checks(
        "1001tracklists",
        [{"artist": "Empty Artist", "outcome": "empty", "loaded": 0}],
    )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"empty": 72}, respect_cooldown=False
    )

    assert eligible == ["Empty Artist"]
    assert cooled_down == 0


def test_stale_anchor_check_is_eligible(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    now = datetime.now(UTC).isoformat()
    old = (datetime.now(UTC) - timedelta(hours=73)).isoformat()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO artist_scores (
                canonical_artist, display_artist, track_count, newest_added,
                newest_year, total_plays, rated_tracks, priority_score,
                in_recent_window, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("empty artist", "Empty Artist", 3, now, None, 0, 0, 10, 1, now),
        )
        conn.execute(
            """
            INSERT INTO anchor_search_checks (
                source, canonical_artist, display_artist, checked_at, outcome
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("1001tracklists", "empty artist", "Empty Artist", old, "empty"),
        )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"empty": 72}, respect_cooldown=True
    )

    assert eligible == ["Empty Artist"]
    assert cooled_down == 0


def test_unknown_id_tracks_are_detected() -> None:
    assert is_unknown_track("Sammy Virji", "ID")
    assert is_unknown_track("ID", "ID")
    assert not is_unknown_track("Artist", "ID Remix")
    assert not is_unknown_track("Artist", "Identity")


def test_selector_is_extracted_from_tracklist_titles() -> None:
    assert selector_from_tracklist_title("Sammy Virji @ circuitGROUNDS") == "Sammy Virji"
    assert selector_from_tracklist_title("John Summit - Experts Only Radio 056") == "John Summit"


def test_title_credit_matches_high_affinity_artist() -> None:
    matches = match_title_credits(
        "Back Seat (Chris Lorenzo Remix)",
        [
            AffinityArtist("Chris Lorenzo", "chris lorenzo", 27.25),
            AffinityArtist("Chris Lorenzo & Fly With Us", "chris lorenzo fly with us", 18.0),
        ],
    )

    assert extract_title_credits("Back Seat (Chris Lorenzo Remix)") == [("Chris Lorenzo", "remix")]
    assert [match.matched_artist for match in matches] == ["Chris Lorenzo"]
    assert matches[0].credit_type == "remix"


def test_title_credit_preserves_catz_n_dogz() -> None:
    matches = match_title_credits(
        "Classic Vocal (Catz 'n Dogz Remix)",
        [AffinityArtist("Catz 'n Dogz", "catz n dogz", 15.5)],
    )

    assert matches[0].matched_artist == "Catz 'n Dogz"


def test_save_evaluation_updates_existing_decision(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Recognisable Artist",
            title="Useful Club Mix",
            source="test",
            source_url="test://tracklist",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]

    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=False,
            score=30,
            reason="Old harsh decision.",
            tags=[],
            risk_flags=["too-known"],
        ),
    )
    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=True,
            score=70,
            reason="Recognisable but useful.",
            tags=["review"],
            risk_flags=[],
        ),
    )

    approved = db.candidates.candidate_report_rows("approved", 10)

    assert len(approved) == 1
    assert approved[0]["score"] == 70
    assert approved[0]["reason"] == "Recognisable but useful."


def test_same_candidate_in_same_set_is_not_counted_twice(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()

    assert db.candidates.upsert_discovery(
        Discovery(
            artist="Repeat Producer",
            title="Useful Track",
            source="1001tracklists",
            source_url="https://example.test/set-1",
            context={"cue": "01", "tracklist_title": "Selector @ Club"},
        )
    )
    assert not db.candidates.upsert_discovery(
        Discovery(
            artist="Repeat Producer",
            title="Useful Track",
            source="1001tracklists",
            source_url="https://example.test/set-1",
            context={"cue": "02", "tracklist_title": "Selector @ Club"},
        )
    )

    summary = db.reports.source_summary()

    assert summary["discoveries"] == 1
    assert summary["candidates"] == 1
    assert summary["sets"] == 1


def test_rejected_candidates_can_be_selected_for_recuration(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Popular Producer",
            title="Not Cheesy Remix",
            source="test",
            source_url="test://tracklist",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=False,
            score=42,
            reason="Rejected by old prompt.",
            tags=[],
            risk_flags=[],
        ),
    )

    rejected = db.candidates.rejected_candidates(10)

    assert len(rejected) == 1
    assert rejected[0]["artist"] == "Popular Producer"


def test_candidate_signal_counts_sets_and_matches_remixer(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Chris Lorenzo",
                title="Owned Tune",
                canonical_artist="chris lorenzo",
                canonical_title="owned tune",
                canonical_key="chris lorenzo:owned tune",
                date_added="2026-01-01",
            )
        ]
    )
    for source_url, tracklist_title in (
        ("https://example.test/set-a", "Sammy Virji @ circuitGROUNDS"),
        ("https://example.test/set-b", "John Summit - Experts Only Radio 056"),
    ):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Anna Lunoe",
                title="Back Seat (Chris Lorenzo Remix)",
                source="1001tracklists",
                source_url=source_url,
                context={"tracklist_title": tracklist_title, "genres": ["Tech House"]},
            )
        )
    candidate = db.candidates.unevaluated_candidates(1)[0]

    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])

    assert signal["set_count"] == 2
    assert set(signal["selectors"]) == {"Sammy Virji", "John Summit"}
    assert signal["genres"] == ["Tech House"]
    assert signal["matched_remixers_summary"] == "Chris Lorenzo remix"


def test_source_summary_and_trends_count_distinct_sets(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    for source_url, tracklist_title in (
        ("https://example.test/set-a", "Sammy Virji @ circuitGROUNDS"),
        ("https://example.test/set-b", "John Summit - Experts Only Radio 056"),
    ):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Trend Artist",
                title="Trend Track",
                source="1001tracklists",
                source_url=source_url,
                context={"tracklist_title": tracklist_title},
            )
        )

    summary = db.reports.source_summary()
    trends = db.candidates.trend_rows(10)

    assert summary["sets"] == 2
    assert summary["tracks_seen_in_2_plus_sets"] == 1
    assert trends[0]["sets"] == 2
    assert trends[0]["discoveries"] == 2


def test_recent_trends_ignore_stale_discoveries(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Entrenched Artist",
            title="Old Dominant Track",
            source="1001tracklists",
            source_url="https://example.test/old-a",
            context={"tracklist_title": "Old Selector @ Archive"},
            discovered_at=datetime.now(UTC) - timedelta(days=180),
        )
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Entrenched Artist",
            title="Old Dominant Track",
            source="1001tracklists",
            source_url="https://example.test/old-b",
            context={"tracklist_title": "Old Selector @ Archive"},
            discovered_at=datetime.now(UTC) - timedelta(days=180),
        )
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Fresh Artist",
            title="Fresh Track",
            source="1001tracklists",
            source_url="https://example.test/fresh",
            context={"tracklist_title": "Fresh Selector @ Club"},
        )
    )

    trends = db.candidates.trend_rows(10, recent_days=90)
    summary = db.reports.source_summary(recent_days=90)

    assert [row["title"] for row in trends] == ["Fresh Track"]
    assert summary["sets"] == 1
    assert summary["tracks_seen_in_2_plus_sets"] == 0


def test_feedback_suppresses_track_from_queue(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Report Artist",
            title="Report Track",
            source="1001tracklists",
            source_url="https://example.test/report",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]

    assert len(db.candidates.unevaluated_candidates(10)) == 1

    db.feedback.record_feedback(candidate["id"], 0)  # Dismiss

    assert len(db.candidates.unevaluated_candidates(10)) == 0


def test_report_snapshots_can_be_listed_and_loaded(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()

    report_id = db.reports.save_report_snapshot(
        "source-summary",
        "Source Summary",
        "table",
        {"window_days": 120},
        {"rows": [{"metric": "sets", "value": 2}]},
    )

    reports = db.reports.report_snapshot_rows(10)
    report = db.reports.report_snapshot(report_id)

    assert reports[0]["id"] == report_id
    assert report is not None
    assert report["payload"] == {"rows": [{"metric": "sets", "value": 2}]}


def test_content_filter_error_decision_is_rejected() -> None:
    class ContentFilterFinishReasonError(Exception):
        pass

    decision = curation_error_decision(
        ContentFilterFinishReasonError("request was rejected by the content filter")
    )

    assert not decision.approved
    assert decision.score == 0
    assert "content-filter" in decision.risk_flags


def test_curation_continues_after_provider_error(tmp_path: Path) -> None:
    class FailingOnceCurator:
        def __init__(self) -> None:
            self.calls = 0

        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporary provider issue")
            return {
                c.candidate_id: CurationDecision(
                    approved=True,
                    score=75,
                    reason="Recovered on next candidate.",
                    tags=[],
                    risk_flags=[],
                )
                for c in candidates
            }

    db_path = tmp_path / "crate_digger.db"
    cfg = AppConfig()
    cfg.database.path = db_path
    cfg.curation.use_run_context = False
    db = Database(db_path)
    db.init()
    for index in range(2):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Provider Artist {index}",
                title=f"Provider Track {index}",
                source="1001tracklists",
                source_url=f"https://example.test/provider-{index}",
            )
        )
    pipeline = Pipeline(cfg)
    curator = FailingOnceCurator()

    results = pipeline.curate(limit=2, curator=curator)  # type: ignore[arg-type]
    evaluated = db.candidates.candidate_report_rows("evaluated", 10)

    assert len(results) == 2

    assert results[0].decision.score == 0
    assert "provider-error" in results[0].decision.risk_flags

    assert results[1].decision.score == 0
    assert "provider-error" in results[1].decision.risk_flags
    assert len(evaluated) == 2


def test_curation_error_can_be_configured_to_raise(tmp_path: Path) -> None:
    class FailingCurator:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            raise RuntimeError("provider failed")

    db_path = tmp_path / "crate_digger.db"
    cfg = AppConfig()
    cfg.database.path = db_path
    cfg.curation.use_run_context = False
    cfg.curation.continue_on_error = False
    db = Database(db_path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Raise Artist",
            title="Raise Track",
            source="1001tracklists",
            source_url="https://example.test/raise",
        )
    )

    try:
        Pipeline(cfg).curate(limit=1, curator=FailingCurator())  # type: ignore[arg-type]
    except RuntimeError as error:
        assert "provider failed" in str(error)
    else:  # pragma: no cover - defensive assertion
        raise AssertionError("provider error did not raise")


def test_investigation_rows_prioritise_approved_then_pending(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Approved Artist",
            title="Approved Track",
            source="1001tracklists",
            source_url="https://example.test/approved",
            context={"tracklist_title": "Selector A @ Club"},
        )
    )
    approved = db.candidates.unevaluated_candidates(1)[0]
    db.candidates.save_evaluation(
        approved["id"],
        CurationDecision(
            approved=True,
            score=82,
            reason="Strong selector support.",
            tags=[],
            risk_flags=[],
        ),
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Pending Artist",
            title="Pending Track",
            source="1001tracklists",
            source_url="https://example.test/pending",
            context={"tracklist_title": "Selector B @ Club"},
        )
    )

    rows = investigation_rows(db, AppConfig(), limit=2)

    assert [row["decision"] for row in rows] == ["approved"]
    assert rows[0]["artist"] == "Approved Artist"
    assert "Approved 82" in rows[0]["why"]


def test_investigation_rows_include_tidal_url(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Tidal Artist",
            title="Tidal Track",
            source="1001tracklists",
            source_url="https://example.test/tidal",
            context={"tracklist_title": "Selector A @ Club"},
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=True,
            score=88,
            reason="Has a Tidal match.",
            tags=[],
            risk_flags=[],
        ),
    )
    db.tidal.save_tidal_match(
        candidate["id"],
        "12345",
        "Tidal Artist",
        "Tidal Track",
        "https://tidal.com/browse/track/12345",
        97,
    )

    rows = investigation_rows(db, AppConfig(), limit=1, details=True)

    assert rows[0]["tidal_url"] == "https://tidal.com/browse/track/12345"
    assert rows[0]["tidal_match"] == "Tidal Artist - Tidal Track"
    assert rows[0]["tidal_match_score"] == 97


def test_tidal_lookup_skips_existing_matches(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Matched Artist",
            title="Matched Track",
            source="1001tracklists",
            source_url="https://example.test/matched",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    db.tidal.save_tidal_match(
        candidate["id"],
        "12345",
        "Matched Artist",
        "Matched Track",
        "https://tidal.com/browse/track/12345",
        99,
    )

    assert db.tidal.tidal_lookup_rows([candidate["id"]]) == []


def test_tidal_lookup_reprocesses_wrong_version_match(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Daft Punk",
            title="One More Time (Sammy Virji Edit)",
            source="1001tracklists",
            source_url="https://example.test/version",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    db.tidal.save_tidal_match(
        candidate["id"],
        "12345",
        "Daft Punk",
        "One More Time (Radio Edit)",
        "https://tidal.com/browse/track/12345",
        100,
    )
    loader = TidalLoader(AppConfig().tidal, db)

    rows = loader._lookup_rows([candidate["id"]])

    assert len(rows) == 1
    assert db.candidates.candidate_rows_by_ids([candidate["id"]])[0]["tidal_track_id"] is None


def test_tidal_track_url_falls_back_to_browse_url() -> None:
    class Track:
        id = "67890"

    assert TidalLoader._track_url(Track()) == "https://tidal.com/browse/track/67890"


def test_tidal_version_credits_must_match() -> None:
    assert TidalLoader._version_credits_match(
        "One More Time (Sammy Virji Edit)", "One More Time (Sammy Virji Edit)"
    )
    assert not TidalLoader._version_credits_match(
        "One More Time (Sammy Virji Edit)", "One More Time (Radio Edit)"
    )
    assert TidalLoader._version_credits_match("Free Your Mind", "Free Your Mind")


def test_tidal_search_queries_strip_ampersand_joiner() -> None:
    queries = TidalLoader._search_queries("John Summit & LAVINIA", "SHADOWS")
    # Original query preserved, stripped variant present, primary-artist variant present
    assert "John Summit & LAVINIA SHADOWS" in queries
    assert "John Summit LAVINIA SHADOWS" in queries
    assert "John Summit SHADOWS" in queries
    # No duplicates
    assert len(queries) == len(set(queries))


def test_tidal_best_match_uses_all_artists(tmp_path: Path) -> None:
    """Multi-artist track where primary artist.name misses a featured artist."""

    class ArtistObj:
        def __init__(self, name: str) -> None:
            self.name = name

    class Track:
        id = 496627090
        name = "SHADOWS"
        artist = ArtistObj("John Summit")
        artists = [ArtistObj("John Summit"), ArtistObj("LAVINIA")]

    class Session:
        def search(self, query, models=None, limit=10):  # type: ignore[no-untyped-def]
            return {"tracks": [Track()]}

    cfg = AppConfig().tidal
    loader = TidalLoader(cfg, Database(tmp_path / "crate_digger.db"))
    result = loader._best_match(Session(), "John Summit & LAVINIA", "SHADOWS")

    assert result is not None
    _, score = result
    assert score == 100


def test_tidal_track_artist_names_falls_back_to_primary(tmp_path: Path) -> None:
    class ArtistObj:
        def __init__(self, name: str) -> None:
            self.name = name

    class Track:
        artist = ArtistObj("Solo Artist")

    assert TidalLoader._track_artist_names(Track()) == ["Solo Artist"]


def test_tidal_search_uses_track_model_class(tmp_path: Path) -> None:
    class Artist:
        name = "Search Artist"

    class Track:
        id = "123"
        artist = Artist()
        name = "Search Track"

    class Session:
        def __init__(self) -> None:
            self.models = None

        def search(self, query, models=None, limit=10):  # type: ignore[no-untyped-def]
            self.models = models
            return {"tracks": [Track()]}

    cfg = AppConfig().tidal
    loader = TidalLoader(cfg, Database(tmp_path / "crate_digger.db"))
    session = Session()

    result = loader._best_match(session, "Search Artist", "Search Track")

    assert result is not None
    assert session.models
    assert session.models[0].__name__ == "Track"


def test_tidal_loader_supports_current_session_file_methods(tmp_path: Path) -> None:
    class Session:
        def __init__(self) -> None:
            self.saved_path: Path | None = None

        def load_session_from_file(self, path: Path) -> bool:
            return path.name == "tidal.json"

        def save_session_to_file(self, path: Path) -> None:
            self.saved_path = path

    cfg = AppConfig().tidal
    cfg.session_path = tmp_path / "tidal.json"
    loader = TidalLoader(cfg, Database(tmp_path / "crate_digger.db"))
    session = Session()

    assert loader._load_session(session)
    loader._save_session(session)

    assert session.saved_path == cfg.session_path


def test_demand_driven_curation_can_skip_when_report_is_full(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Full Artist",
            title="Full Track",
            source="1001tracklists",
            source_url="https://example.test/full",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=True,
            score=90,
            reason="Already enough for report.",
            tags=[],
            risk_flags=[],
        ),
    )

    rows = investigation_rows(db, AppConfig(), limit=1)
    remaining_slots = max(0, 1 - len(rows))

    assert remaining_slots == 0


def test_curation_context_is_deterministic_and_capped(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Sammy Virji",
                title="Owned Track",
                canonical_artist="sammy virji",
                canonical_title="owned track",
                canonical_key="sammy virji:owned track",
                date_added="2026-01-01",
                play_count=4,
            )
        ]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Trend Artist",
            title="Trend Track",
            source="1001tracklists",
            source_url="https://example.test/set-a",
            context={"tracklist_title": "Sammy Virji @ circuitGROUNDS"},
        )
    )

    first = db.reports.curation_context(
        top_trends=1,
        top_selectors=1,
        top_artists=1,
        top_played_tracks=1,
        recent_examples=1,
    )
    second = db.reports.curation_context(
        top_trends=1,
        top_selectors=1,
        top_artists=1,
        top_played_tracks=1,
        recent_examples=1,
    )

    first_json = json.dumps(first, sort_keys=True, separators=(",", ":"))
    second_json = json.dumps(second, sort_keys=True, separators=(",", ":"))

    assert first_json == second_json
    assert len(first["top_trends"]) == 1
    assert len(first["top_selectors"]) == 1
    assert len(first["collection_profile"]["top_artists"]) == 1
    assert len(first["collection_profile"]["top_played_tracks"]) == 1
