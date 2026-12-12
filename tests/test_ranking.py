from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import date, timedelta

import pytest
from conftest import FakeApi, add_set, enable, judge, own, review, track_id, tracklist

from crate_digger.db import Database
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001
from crate_digger.ranking.cards import evidence_card
from crate_digger.ranking.corpus import tracklist_date
from crate_digger.ranking.evaluation import evaluate
from crate_digger.ranking.scorer import Model, Ranker, model_semantics

SIGNALS = Tracklists1001.signals
POPULARITY = "popularity_1001tracklists"


def plays(db: Database, conn, track: str, value: int) -> None:
    track_id = db.tracks.upsert(conn, *track.split(" - ", 1))
    db.signals.observe(conn, track_id, "1001tracklists", "plays", value)


def seed_people(db: Database) -> None:
    own(db, "Owned - Tune")
    add_set(
        db, "https://example.test/pat", ["Pat"], ["Pat - Banger", "Owned - Tune", "Other - Track"]
    )
    add_set(db, "https://example.test/sam", ["Sam"], ["Pat - Banger", "Third - Track"])


def queue_ids(db: Database, **kwargs) -> list[int]:
    kwargs.setdefault("judge", judge(db, FakeApi()))
    return [item["track_id"] for item in Ranker(db, **kwargs).queue()["items"]]


def test_producer_block_excludes_even_with_high_fit(db: Database) -> None:
    seed_people(db)
    enable(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Pat", "producer", "block")

    result = Ranker(db, judge(db, FakeApi(fit=4.0))).queue()

    ids = [item["track_id"] for item in result["items"]]
    assert track_id(db, "Pat - Banger") not in ids
    assert result["excluded"] == 1
    assert Ranker(db).breakdown(track_id(db, "Pat - Banger"))["excluded"] == "producer blocked: Pat"


def test_scoped_queue_matches_cached_global_scores_without_scoring_unrelated_tracks(
    db, monkeypatch
):
    seed_people(db)
    enable(db)
    full = Ranker(db, judge(db, FakeApi(fit=4.0))).queue()["items"]
    selected = {track_id(db, "Pat - Banger"), track_id(db, "Third - Track")}
    ranker = Ranker(db, judge(db, FakeApi(), offline=True))
    scored = []
    original = ranker.score

    def score(tid, *args, **kwargs):
        scored.append(tid)
        return original(tid, *args, **kwargs)

    monkeypatch.setattr(ranker, "score", score)
    result = ranker.queue(track_ids=selected)["items"]
    expected = [item for item in full if item["track_id"] in selected]
    assert result
    assert [{k: v for k, v in item.items() if k != "rank"} for item in result] == [
        {k: v for k, v in item.items() if k != "rank"} for item in expected
    ]
    assert set(scored) == selected
    scored.clear()
    assert ranker.queue(track_ids=set())["items"] == []
    assert scored == []


def test_dj_block_leaves_their_productions_eligible(db: Database) -> None:
    seed_people(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Pat", "dj", "block")

    ranker = Ranker(db)

    assert track_id(db, "Pat - Banger") in queue_ids(db)
    # Pat's own set no longer counts as evidence; Sam's still does.
    assert ranker.corpus.features(track_id(db, "Pat - Banger"))["djs"] == pytest.approx(
        0.6931, abs=1e-3
    )
    # Tracks found only through Pat's sets have no evidence left.
    assert track_id(db, "Other - Track") not in queue_ids(db)


def test_favourite_dj_adjustment_is_independent_of_popularity_preference(db: Database) -> None:
    seed_people(db)
    with db.connect() as conn:
        plays(db, conn, "Third - Track", 1)
        db.people.set_pref(conn, "Sam", "dj", "favourite")
        db.settings.set_taste(conn, "popularity_preference", -0.5)
        db.settings.put(
            conn,
            "model",
            Model(
                semantics=model_semantics(db.settings.taste(conn)),
                weights={POPULARITY: 10},
                scales={POPULARITY: math.log(2)},
                version=1,
            ).as_dict(),
        )

    ranker = Ranker(db, signals=SIGNALS)
    banger = ranker.breakdown(track_id(db, "Pat - Banger"))
    third = ranker.breakdown(track_id(db, "Third - Track"))

    assert third["contributions"]["popularity_preference"] == round(-0.5 * math.log(2), 4)
    assert POPULARITY not in third["contributions"]
    assert third["contributions"]["dj_preferences"] == 0.25
    assert banger["contributions"]["dj_preferences"] == 0.25


def test_current_ranking_is_complete_and_pages_are_stable_prefixes(db: Database) -> None:
    for index in range(40):
        add_set(db, f"https://example.test/{index}", ["DJ"], [f"Artist {index} - Track"])
    Ranker(db, judge(db, FakeApi())).queue()
    with db.connect() as conn:
        before = list(conn.iterdump())
    ranker = Ranker(db, judge(db, FakeApi(), offline=True))
    full = ranker.queue()
    first = ranker.queue(13)
    second = ranker.queue(13, offset=13)
    tail = ranker.queue(13, offset=26)
    last = ranker.queue(13, offset=39)
    assert full["total"] == len(full["items"]) == 40
    assert first["items"] + second["items"] + tail["items"] + last["items"] == full["items"]
    assert [i["rank"] for i in full["items"]] == list(range(1, 41))
    assert not any(i["exploration"] for i in full["items"])
    assert full["exploration"] == 0
    assert ranker.queue(10)["items"] == full["items"][:10]
    assert ranker.queue(10, offset=40)["items"] == []
    with db.connect() as conn:
        assert list(conn.iterdump()) == before


@pytest.mark.parametrize("liked_popular", [False, True])
@pytest.mark.parametrize("preference", [-0.75, 0.75])
def test_review_learning_cannot_reverse_popularity_preference(
    db: Database, liked_popular: bool, preference: float
) -> None:
    with db.connect() as conn:
        db.settings.set_taste(conn, "popularity_preference", preference)
    for index in range(40):
        add_set(db, f"https://example.test/{index}", ["DJ"], [f"Artist {index} - Track"])
        with db.connect() as conn:
            plays(db, conn, f"Artist {index} - Track", 5 if index < 20 else 500)
    for index in range(40):
        popular = index >= 20
        review(db, f"Artist {index} - Track", "up" if popular == liked_popular else "down")

    model = Ranker(db, signals=SIGNALS).train()

    assert model["weights"][POPULARITY] == 0
    # Evaluation tests the exact production policy, not a separate unconstrained model.
    assert evaluate(Ranker(db, signals=SIGNALS))["validation"] == model["validation"]
    assert model["validation"]["candidate_auc"] >= model["validation"]["baseline_auc"]

    ranker = Ranker(db, signals=SIGNALS)
    scored = ranker.breakdown(track_id(db, "Artist 39 - Track"))
    assert scored["contributions"]["popularity_preference"] == preference
    assert POPULARITY not in scored["contributions"]
    tid = track_id(db, "Artist 39 - Track")
    _, offsets = ranker.learning_rows([(tid, 1, 1)], {tid: {"fit": 0.8}}, ranker.learning_scales())
    assert offsets == [
        pytest.approx(
            preference
            + scored["contributions"]["producer_feedback"]
            + scored["contributions"]["selector_feedback"]
        )
    ]


def test_skips_do_not_supply_missing_dislikes_and_clearing_labels_resets_weights(db):
    for i in range(12):
        name = f"Artist {i} - Track"
        add_set(db, f"https://example.test/labels/{i}", ["DJ"], [name])
        review(db, name, "up" if i < 6 else "dismiss")
    ranker = Ranker(db)
    ranker.model.weights["collection_artist"] = 8  # A previous trained state must not survive.
    result = ranker.train()
    assert result["status"] == "neutral"
    assert result["weights"] == ranker.priors
    assert result["labels"] == {"up": 6, "down": 0, "dismiss": 6}
    assert result["validation"]["reason"] == "insufficient_explicit_reviews"
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 12


def test_old_unconstrained_model_is_not_reinterpreted_as_bounded_weights(db):
    with db.connect() as conn:
        old = {"semantics": "legacy", "weights": {POPULARITY: 100}, "version": 42}
        db.settings.put(conn, "model", old)
    ranker = Ranker(db, signals=SIGNALS)
    assert ranker.model.weights[POPULARITY] == 0
    assert ranker.model.version == 42
    with db.read() as conn:
        assert db.settings.get(conn, "model") == old
    assert ranker.train()["version"] == 43


@pytest.mark.parametrize("weight", [-0.5, 0.5])
def test_popularity_preference_preserves_fit_gap_and_raw_evidence(db: Database, weight: float):
    add_set(db, "https://example.test/popularity", ["DJ"], ["Low - Track", "High - Track"])
    with db.connect() as conn:
        plays(db, conn, "Low - Track", 0)
        plays(db, conn, "High - Track", 1000000)
        db.settings.set_taste(conn, "popularity_preference", weight)
        db.settings.put(
            conn,
            "model",
            Model(
                semantics=model_semantics(db.settings.taste(conn)),
                weights={POPULARITY: weight},
                scales={POPULARITY: math.log1p(500)},
                version=1,
            ).as_dict(),
        )
    low, high = track_id(db, "Low - Track"), track_id(db, "High - Track")
    ranker = Ranker(db, signals=SIGNALS)
    # Neither rewarding nor penalising a million plays can outweigh this taste-fit gap.
    better = ranker.score(low if weight > 0 else high, {"fit": 0.8})
    worse = ranker.score(high if weight > 0 else low, {"fit": 0.6})
    assert better.score > worse.score
    scored = ranker.score(high, {"fit": 0.8})
    assert scored.contributions["popularity_preference"] == weight
    assert sum(scored.contributions.values()) == pytest.approx(scored.score)
    assert ranker.corpus.features(high)[POPULARITY] == pytest.approx(math.log1p(1000000))
    assert "Plays across all 1001tracklists sets: 1000000" in evidence_card(ranker.corpus, high)

    with db.connect() as conn:
        db.settings.set_taste(conn, "popularity_preference", 0)
    assert Ranker(db, signals=SIGNALS).score(high).contributions["popularity_preference"] == 0


def test_popularity_dial_reorders_cached_recommendations_without_reviews_or_api(db):
    tracks = ["Low - Track", "High - Track", "Medium - Track", "Unknown - Track"]
    add_set(db, "https://test/popularity-dial", ["DJ"], tracks)
    with db.connect() as conn:
        for track, count in zip(tracks[:3], [0, 1000, 10], strict=True):
            plays(db, conn, track, count)
    ids = [track_id(db, track) for track in tracks]
    api = FakeApi()
    initial = Ranker(db, judge(db, api), signals=SIGNALS)
    original = initial.queue()
    calls = len(api.requests)
    semantics = initial.model.semantics
    cards = {t: initial.taste(t) for t in ids}
    with db.read() as conn:
        cached = [tuple(r) for r in conn.execute("SELECT * FROM judgements ORDER BY input_hash")]
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0
    for preference, order in [(1, [1, 2, 0, 3]), (-1, [0, 3, 2, 1]), (0, [0, 1, 2, 3])]:
        with db.connect() as conn:
            db.settings.set_taste(conn, "popularity_preference", preference)
        ranker = Ranker(db, judge(db, api, offline=True), signals=SIGNALS)
        result = ranker.queue()
        assert [item["track_id"] for item in result["items"]] == [ids[i] for i in order]
        assert result["assessment"]["ready"] == 4 and result["assessment"]["withheld"] == 0
        assert result["spend"]["requests"] == 0 and len(api.requests) == calls
        assert ranker.model.semantics == semantics
        assert {t: ranker.taste(t) for t in ids} == cards
        scores = {item["track_id"]: item for item in result["items"]}
        assert scores[ids[1]]["contributions"]["popularity_preference"] == preference
        for tid in (ids[0], ids[3]):
            assert scores[tid]["contributions"]["popularity_preference"] == 0
        assert ranker.breakdown(ids[3])["values"]["popularity"] is None
        assert ranker.breakdown(ids[0])["values"]["popularity"] == 0
        if preference == 0:
            assert result["items"] == original["items"]
    with db.read() as conn:
        assert cached == [
            tuple(r) for r in conn.execute("SELECT * FROM judgements ORDER BY input_hash")
        ]


def test_multiple_popularity_sources_apply_the_preference_once(db):
    add_set(db, "https://test/multiple-signals", ["DJ"], ["Maker - Track"])
    tid = track_id(db, "Maker - Track")
    other = replace(SIGNALS[0], source="other", feature="popularity_other", prior=5)
    with db.connect() as conn:
        plays(db, conn, "Maker - Track", 1000)
        db.signals.observe(conn, tid, other.source, other.name, 500)
        db.settings.set_taste(conn, "popularity_preference", -1)
    ranker = Ranker(db, signals=[*SIGNALS, other])
    assert ranker.priors[other.feature] == 0
    scored = ranker.score(tid, {"fit": 0.8})
    assert scored.values["popularity"] == 1
    assert scored.contributions["popularity_preference"] == -1
    assert sum(scored.contributions.values()) == pytest.approx(scored.score)


def test_breakdown_contributions_sum_to_the_score(db: Database) -> None:
    seed_people(db)
    enable(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Other", "producer", "favourite")
    review(db, "Third - Track", "up")
    review(db, "Pat - Banger", "down")
    ranker = Ranker(db, judge(db, FakeApi(fit=3.0)))

    for track in ranker.corpus.tracks:
        breakdown = ranker.breakdown(track)
        assert sum(breakdown["contributions"].values()) == pytest.approx(
            breakdown["score"], abs=1e-9
        )
    other = ranker.breakdown(track_id(db, "Other - Track"))
    assert other["contributions"]["producer_preferences"] == 1.0
    assert "Owned - Tune" in other["facts"]["co_played_owned"]
    assert other["related_tracks"] == [
        {
            "track_id": track_id(db, "Owned - Tune"),
            "artist": "Owned",
            "title": "Tune",
            "owned": True,
            "links": [],
        }
    ]


def test_intent_rescoring_saves_nothing(db: Database) -> None:
    seed_people(db)
    enable(db)
    ranker = Ranker(db, judge(db, FakeApi(fit=4.0), persist=False))

    result = ranker.queue(intent="sunset set, deeper")

    assert any("no crate saved" in note for note in result["notes"])
    assert all(item["contributions"].get("intent") == 2.0 for item in result["items"])
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0


def test_a_multi_dj_set_counts_as_one_line_up(db: Database) -> None:
    add_set(db, "https://example.test/radio", ["A", "B", "C", "D"], ["Radio - Track"])
    add_set(db, "https://example.test/a", ["A"], ["Solo - Track"])
    add_set(db, "https://example.test/e", ["E"], ["Solo - Track"])

    corpus = Ranker(db).corpus

    assert corpus.features(track_id(db, "Radio - Track"))["djs"] == pytest.approx(math.log(2))
    assert corpus.features(track_id(db, "Solo - Track"))["djs"] == pytest.approx(math.log(3))


def test_every_candidate_is_judged_and_fit_counts_as_log_odds(db: Database) -> None:
    for index in range(200):
        add_set(db, f"https://example.test/{index}", [f"DJ {index}"], [f"Artist {index} - Track"])
    enable(db)
    api = FakeApi(fit=3.0)

    result = Ranker(db, judge(db, api)).queue()

    assert len(api.requests) == 1
    assert result["items"][0]["contributions"]["fit"] == pytest.approx(math.log(9), abs=1e-4)


def test_popularity_comes_from_global_plays_not_fetched_sets(db: Database) -> None:
    seed_people(db)
    with db.connect() as conn:
        plays(db, conn, "Other - Track", 999)
    ranker = Ranker(db, signals=SIGNALS)

    # Pat - Banger is in two fetched sets but no set page reported its plays.
    assert ranker.corpus.features(track_id(db, "Pat - Banger"))[POPULARITY] is None
    assert ranker.corpus.features(track_id(db, "Other - Track"))[POPULARITY] == pytest.approx(
        math.log(1000)
    )
    other = track_id(db, "Other - Track")
    assert "\nPlays across all 1001tracklists sets: 999\n" in evidence_card(ranker.corpus, other)
    assert "\nPlays across all 1001tracklists sets: unknown\n" in evidence_card(
        ranker.corpus, track_id(db, "Pat - Banger")
    )
    assert ranker.breakdown(other)["facts"]["signals"] == [
        {"source": "1001tracklists", "name": "plays", "label": "1001tracklists plays", "value": 999}
    ]


def test_global_plays_cannot_change_fit_or_intent_inputs(db):
    seed_people(db)
    enable(db)
    with db.connect() as conn:
        plays(db, conn, "Other - Track", 1)
        db.reviews.refresh_taste(conn)
    api = FakeApi()
    first = Ranker(db, judge(db, api), signals=SIGNALS).queue(intent="sunset set")
    requests = len(api.requests)
    assert requests > 0
    for request in api.requests:
        assert "Plays across all 1001tracklists sets" not in json.dumps(request)
    with db.connect() as conn:
        plays(db, conn, "Other - Track", 1000000)
    ranker = Ranker(db, judge(db, api), signals=SIGNALS)
    second = ranker.queue(intent="sunset set")
    assert len(api.requests) == requests  # Every exact input still hits its original cache.
    assert first["items"][0]["score"] == second["items"][0]["score"]
    assert "1000000" in evidence_card(ranker.corpus, track_id(db, "Other - Track"))


def test_co_occurrence_counts_owned_tracks_in_the_same_sets(db: Database) -> None:
    seed_people(db)
    ranker = Ranker(db)
    banger = track_id(db, "Pat - Banger")

    assert ranker.corpus.features(banger)["cooccurrence"] == pytest.approx(math.log(2))
    assert "same sets: Owned - Tune" in evidence_card(ranker.corpus, banger)
    assert ranker.corpus.features(track_id(db, "Third - Track"))["cooccurrence"] == 0


@pytest.mark.parametrize("weight", [0.0, 0.5])
def test_collection_support_can_help_but_never_penalise(db: Database, weight: float):
    own(db, "Supported - Owned")
    add_set(
        db,
        "https://example.test/supported",
        ["DJ"],
        ["Supported - Owned", "Supported - New"],
    )
    add_set(db, "https://example.test/unrelated", ["DJ"], ["Unrelated - New"])
    with db.connect() as conn:
        db.settings.put(
            conn,
            "model",
            Model(
                semantics=model_semantics(db.settings.taste(conn)),
                weights={"collection_artist": weight, "cooccurrence": weight},
                version=1,
            ).as_dict(),
        )
    ranker = Ranker(db)
    supported = ranker.score(track_id(db, "Supported - New"), {"fit": 0.7})
    unrelated = ranker.score(track_id(db, "Unrelated - New"), {"fit": 0.7})
    assert supported.score >= unrelated.score
    for feature in ("collection_artist", "cooccurrence"):
        assert supported.contributions[feature] == pytest.approx(
            round(max(0, weight) * math.log(2), 4)
        )
    assert sum(supported.contributions.values()) == pytest.approx(supported.score)


def test_retraining_cannot_turn_collection_support_into_a_penalty(db: Database):
    own(db, "Supported - Owned")
    for index in range(6):
        artist = "Supported" if index < 3 else f"Unrelated {index}"
        track = f"{artist} - New {index}"
        add_set(
            db,
            f"https://example.test/support/{index}",
            ["DJ"],
            [track, "Supported - Owned"] if index < 3 else [track],
        )
        review(db, track, "down" if index < 3 else "up")
    ranker = Ranker(db)
    model = ranker.train()
    assert model["status"] == "neutral"
    assert model["validation"]["reason"] == "no_reliable_improvement"
    assert (
        model["validation"]["candidate"]["weights"][ranker.learned.index("collection_artist")] == 0
    )
    assert model["validation"]["candidate"]["weights"][ranker.learned.index("cooccurrence")] == 0
    reloaded = Ranker(db)
    for item in reloaded.corpus.tracks:
        scored = reloaded.score(item)
        assert scored.contributions["collection_artist"] >= 0
        assert scored.contributions["cooccurrence"] >= 0


def test_failed_fit_preserves_the_saved_model(db: Database, monkeypatch):
    for index in range(6):
        track = f"Artist {index} - Track"
        add_set(db, f"https://example.test/training/{index}", ["DJ"], [track])
        review(db, track, "up" if index < 3 else "down")
    ranker = Ranker(db)
    ranker.train()
    with db.read() as conn:
        previous = db.settings.get(conn, "model")

    def fail(*args, **kwargs):
        raise ValueError("Model training did not converge")

    monkeypatch.setattr("crate_digger.ranking.policy.fit_bounded", fail)
    with pytest.raises(ValueError, match="did not converge"):
        Ranker(db).train()
    with db.read() as conn:
        assert db.settings.get(conn, "model") == previous


def test_freshness_halves_every_half_life_and_follows_the_latest_set(db: Database) -> None:
    with db.connect() as conn:
        db.settings.set_taste(conn, "freshness_half_life_days", 90)
    add_set(db, "https://example.test/new", ["DJ"], ["Fresh - Track"], "DJ @ Club 2026-10-03")
    add_set(db, "https://example.test/old", ["DJ"], ["Old - Track"], "DJ @ Club 2026-07-05")
    add_set(db, "https://example.test/undated", ["DJ"], ["Undated - Track"], "Radio Show")
    today = date(2026, 10, 3)

    ranker = Ranker(db, today=today)
    fresh = ranker.breakdown(track_id(db, "Fresh - Track"))["contributions"]
    old = ranker.breakdown(track_id(db, "Old - Track"))["contributions"]
    undated = ranker.breakdown(track_id(db, "Undated - Track"))["contributions"]

    assert fresh["freshness"] == 1.0
    assert old["freshness"] == pytest.approx(0.5)
    assert "freshness" not in undated

    add_set(db, "https://example.test/replay", ["DJ"], ["Old - Track"], "DJ @ Club 2026-10-03")
    assert (
        Ranker(db, today=today).breakdown(track_id(db, "Old - Track"))["contributions"]["freshness"]
        == 1.0
    )
    assert tracklist_date("2026-09-01") == date(2026, 9, 1) and tracklist_date(None) is None


@pytest.mark.parametrize("days", [180, 90, 30, 14])
def test_track_age_presets_change_decay_without_changing_strength_or_assessments(db, days):
    today = date(2026, 10, 21)
    then = today - timedelta(days=days)
    add_set(db, "https://test/fresh", ["DJ"], ["Fresh - Song"], f"DJ @ Club {today}")
    add_set(db, "https://test/older", ["DJ"], ["Older - Song"], f"DJ @ Club {then}")
    api = FakeApi()
    initial = Ranker(db, judge(db, api), today=today).queue()
    calls = len(api.requests)
    with db.connect() as conn:
        db.settings.set_taste(conn, "freshness_half_life_days", days)
    ranker = Ranker(db, judge(db, api, offline=True), today=today)
    changed = ranker.queue()
    rows = {r["artist"]: r for r in changed["items"]}
    assert rows["Fresh"]["contributions"]["freshness"] == 1
    assert rows["Older"]["contributions"]["freshness"] == 0.5
    assert changed["total"] == initial["total"] == 2
    assert changed["assessment"] == initial["assessment"]
    assert len(api.requests) == calls
    with db.connect() as conn:
        db.settings.set_taste(conn, "freshness_half_life_days", 0)
    off = Ranker(db, judge(db, api, offline=True), today=today).queue()
    assert off["total"] == 2
    assert all(row["contributions"]["freshness"] == 0 for row in off["items"])
    assert len(api.requests) == calls


def test_charts_make_candidates_and_count_apart_from_dj_sets(db: Database) -> None:
    add_set(db, "https://example.test/set", ["DJ"], ["Set - Tune", "Both - Tune"])
    chart = tracklist(
        "https://charts.test/1",
        [],
        ["Chart - Tune", "Both - Tune"],
        title="Tech House Top 100 2026-10-14",
        source="charts",
    )
    chart.kind = "chart"
    with db.connect() as conn:
        db.tracklists.save(conn, chart)
    ranker = Ranker(db, today=date(2026, 10, 14))
    chart_only, both = track_id(db, "Chart - Tune"), track_id(db, "Both - Tune")

    assert chart_only in ranker.corpus.candidates()
    assert ranker.corpus.features(chart_only)["charts"] == pytest.approx(math.log(2))
    assert ranker.corpus.features(chart_only)["djs"] == 0
    facts = ranker.breakdown(chart_only)["facts"]
    assert (facts["sets"], facts["djs"], facts["last_seen"]) == (0, [], "2026-10-14")
    assert facts["charts"] == ["Tech House Top 100 2026-10-14"]
    assert ranker.breakdown(chart_only)["contributions"]["freshness"] == 1.0
    card = evidence_card(ranker.corpus, chart_only)
    assert "\nListed in 1 charts and playlists: Tech House Top 100 2026-10-14\n" in card
    assert "Played in 0 fetched sets by 0 DJs" in card
    assert ranker.breakdown(both)["facts"]["sets"] == 1
    assert "Listed in" not in evidence_card(ranker.corpus, track_id(db, "Set - Tune"))


@pytest.mark.parametrize("failure", ["unavailable", "error", "refusal"])
def test_intent_failures_are_reported_without_claiming_success(db: Database, monkeypatch, failure):
    from crate_digger.judging.backend import JudgeError, JudgeUnavailable

    add_set(db, "https://example.test/intent", ["Selector"], ["Artist - Track"])
    enable(db)
    base = judge(db, FakeApi(), persist=False)
    original = base.backend.ask

    def ask(text, questions):
        if questions[0].name == "intent":
            if failure == "unavailable":
                raise JudgeUnavailable("Intent key rejected")
            if failure == "error":
                raise JudgeError("Intent request failed")
            return {"intent": None}, 20
        return original(text, questions)

    monkeypatch.setattr(base.backend, "ask", ask)
    result = Ranker(db, base).queue(intent="sunset")

    assert result["notes"] == [
        "intent scored 0 of 1 tracks; 1 received no intent answer; no crate saved",
        "1 tracks withheld: no usable assessment is available.",
    ]
    assert result["items"] == []
    assert result["assessment"]["withheld"] == 1
    assert result["spend"]["errors"] == (0 if failure == "refusal" else 1)
    if failure == "unavailable":
        assert result["spend"]["unavailable"] == "Intent key rejected"
        assert result["spend"]["first_error"] == "Intent key rejected"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0


def test_intent_spend_includes_both_base_and_intent_requests(db: Database) -> None:
    add_set(db, "https://example.test/intent", ["Selector"], ["Artist - Track"])
    enable(db)
    api = FakeApi()
    result = Ranker(db, judge(db, api, persist=False)).queue(intent="sunset")
    assert len(api.requests) == result["spend"]["requests"] == 2
    assert result["spend"]["input_tokens"] == 200
    assert result["notes"] == ["intent scored 1 tracks; no crate saved"]


def test_latest_set_is_chronological_not_most_frequent_event(db: Database) -> None:
    for index in range(4):
        add_set(
            db,
            f"https://example.test/old-{index}",
            ["DJ"],
            ["Artist - Track"],
            "DJ @ Frequent Venue 2026-09-01",
        )
    add_set(
        db, "https://example.test/new", ["DJ"], ["Artist - Track"], "DJ @ Recent Venue 2026-10-15"
    )
    item = Ranker(db, judge(db, FakeApi())).queue()["items"][0]
    assert item["facts"]["events"][0] == "Frequent Venue"
    assert item["facts"]["latest_set"] == "Recent Venue"
    assert item["facts"]["latest_sets"] == [
        "Recent Venue",
        "Frequent Venue",
        "Frequent Venue",
    ]
    assert item["facts"]["sets"] == 5


def test_current_order_combines_relevance_and_dated_freshness(db, monkeypatch):
    with db.connect() as conn:
        db.settings.set_taste(conn, "freshness_half_life_days", 90)
    add_set(db, "https://test/old", ["Selector"], ["Favourite - Old"], "Selector @ Club 2026-07-05")
    add_set(
        db,
        "https://test/new",
        ["Selector"],
        ["Relevant - New", "Weak - New"],
        "Selector @ Club 2026-10-03",
    )
    enable(db)
    ranker = Ranker(db, judge(db, FakeApi()), today=date(2026, 10, 3))
    fits = {
        track_id(db, "Favourite - Old"): {"fit": 0.8},
        track_id(db, "Relevant - New"): {"fit": 0.8},
        track_id(db, "Weak - New"): {"fit": 0.2},
    }
    monkeypatch.setattr(ranker, "judgements", lambda ids: {t: fits[t] for t in ids})
    items = ranker.queue()["items"]
    assert [i["artist"] for i in items] == ["Relevant", "Favourite"]
    assert items[0]["score"] - items[1]["score"] == pytest.approx(0.5)
    assert all(i["score"] == pytest.approx(sum(i["contributions"].values())) for i in items)
    assert ranker.queue(1)["items"] == items[:1]


def test_queue_accepts_only_positive_taste_predictions_after_assessing_every_track(db, monkeypatch):
    add_set(db, "https://test/gate", ["DJ"], [f"Artist - {i}" for i in range(5)])
    enable(db)
    with db.connect() as conn:
        db.settings.set_taste(conn, "freshness_weight", 10)
    ranker = Ranker(db, judge(db, FakeApi()))
    ids = list(ranker.corpus.candidates())
    answers = dict(zip(ids, [0.2, 0.5, 0.6, 0.8, None], strict=True))
    seen = []

    def assess(targets):
        seen.extend(targets)
        return {t: {"fit": answers[t]} for t in targets}

    monkeypatch.setattr(ranker, "judgements", assess)
    result = ranker.queue(1)
    assert seen == ids
    assert result["total"] == 2
    assert result["items"][0]["track_id"] == ids[3]
    assert ranker.queue(1, offset=1)["items"][0]["track_id"] == ids[2]
    assert result["assessment"] == {
        "status": "partial",
        "eligible": 5,
        "ready": 4,
        "current": 4,
        "retained": 0,
        "recommended": 2,
        "not_recommended": 2,
        "withheld": 1,
        "judge_enabled": True,
    }
    assert result["excluded"] == 0
    assert ranker.breakdown(ids[0])["score"] > 0  # Freshness cannot rescue a poor match.
    assert ranker.breakdown(ids[0])["recommended"] is False
    assert ranker.breakdown(ids[0])["model_fit"] == 0.2
    assert "probability" not in result["items"][0]
    assert "probability" not in ranker.breakdown(ids[0])
    assert ranker.breakdown(ids[1])["recommendation_score"] == 0
    assert ranker.breakdown(ids[4])["recommended"] is None
    assert ranker.breakdown(ids[4])["model_fit"] is None


@pytest.mark.parametrize("fit, expected", [(1.0, 0), (2.0, 0), (3.0, 1)])
def test_cache_only_queue_reuses_assessments_and_intent_cannot_rescue_rejected_tracks(
    db, fit, expected
):
    add_set(db, "https://test/cache-gate", ["DJ"], ["Artist - Tune"])
    enable(db)
    api = FakeApi(fit=fit, probability=fit / 4)
    Ranker(db, judge(db, api)).queue()
    api.fit = 4.0  # A perfect intent match must not override the cached taste decision.
    Ranker(db, judge(db, api)).queue(intent="sunset")
    calls = len(api.requests)
    with db.read() as conn:
        before = list(conn.iterdump())
    offline = Ranker(db, judge(db, api, offline=True))
    assert offline.queue(intent="sunset")["total"] == expected
    assert offline.queue()["total"] == expected
    assert len(api.requests) == calls
    with db.read() as conn:
        assert list(conn.iterdump()) == before


@pytest.mark.parametrize("liked_frequent", [False, True])
def test_review_learning_changes_acceptance_using_cached_fit_without_freshness(db, liked_frequent):
    names = [f"Artist {i} - Track" for i in range(14)]
    add_set(db, "https://test/learn-gate", ["DJ"], names)
    for i, name in enumerate(names):
        if i % 2:
            for extra in range(8):
                add_set(db, f"https://test/learn/{i}/{extra}", [f"DJ {extra}"], [name])
        if i < 12:
            review(db, name, "up" if bool(i % 2) == liked_frequent else "down")
    enable(db)
    with db.connect() as conn:
        db.reviews.refresh_taste(conn)
    api = FakeApi(fit=2.0, probability=0.5)
    ranker = Ranker(db, judge(db, api), signals=SIGNALS)
    ranker.judgements(list(ranker.corpus.tracks))
    calls = len(api.requests)
    offline = Ranker(db, judge(db, api, offline=True), signals=SIGNALS)
    assert offline.queue()["total"] == 0  # Neutral fit alone is not a recommendation.
    trained = offline.train()
    assert trained["status"] == "trained"
    result = offline.queue()
    expected = track_id(db, names[13 if liked_frequent else 12])
    assert [i["track_id"] for i in result["items"]] == [expected]
    assert result["assessment"]["not_recommended"] == 1
    with db.connect() as conn:
        db.settings.set_taste(conn, "freshness_weight", 10)
    changed = Ranker(db, judge(db, api, offline=True), signals=SIGNALS)
    retrained = changed.train()
    assert retrained["bias"] == trained["bias"]
    assert retrained["weights"] == trained["weights"]
    assert [i["track_id"] for i in changed.queue()["items"]] == [expected]
    assert len(api.requests) == calls


@pytest.mark.parametrize("fit_weight", [-0.8, 0.0, 1.2])
def test_recommendation_shortcut_agrees_with_full_contributions(db, fit_weight):
    seed_people(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Pat", "producer", "favourite")
        db.people.set_pref(conn, "Sam", "dj", "more")
    ranker = Ranker(db)
    ranker.model.weights.update(fit=fit_weight, djs=0.32, charts=-0.4)
    ids = ranker.corpus.candidates()
    for fit in (0.02, 0.2, 0.49999, 0.5, 0.50001, 0.8, 0.98):
        judged = {tid: {"fit": fit, "intent": 1.0} for tid in ids}
        exhaustive = [ranker.score(tid, judged[tid]) for tid in ids]
        assert ranker._recommendations(ids, judged) == [
            row for row in exhaustive if row.recommended
        ]
