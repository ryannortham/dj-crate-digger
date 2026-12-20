"""Song-level assessment reuse and bounded, role-specific feedback without API spend."""

import json

import pytest
from conftest import FakeApi, add_set, judge, legacy_track, track_id

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.ranking.feedback import PRODUCER_LIMIT, SELECTOR_LIMIT


@pytest.fixture
def songs(tmp_path, monkeypatch):
    app = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))

    app.settings_set("judge_enabled", True)
    app.settings_set("freshness_weight", 0)
    add_set(app.db, "set-a", ["Selector"], ["Maker - Vote", "Maker - Sibling", "Other - Selected"])
    add_set(
        app.db,
        "set-b",
        ["Neutral"],
        ["Maker - Elsewhere", "Selector - Production", "New - Control"],
    )
    with app.db.connect() as conn:
        app.db.reviews.refresh_taste(conn)
        maker = app.db.people.find(conn, "Maker")["id"]
        selector = app.db.people.find(conn, "Selector")["id"]
    api = FakeApi()
    monkeypatch.setattr(app, "judge", lambda **kwargs: judge(app.db, api, **kwargs))
    app.queue_list()
    return app, api, maker, selector


def score(app, track):
    return app.tracks_show(track_id(app.db, track))


def test_artist_scoped_queue_reuses_song_assessments_after_local_feedback(songs):
    app, api, _, _ = songs
    app.tracks_review(track_id(app.db, "Maker - Vote"), "up")
    calls = len(api.requests)
    selected = {track_id(app.db, "Maker - Sibling"), track_id(app.db, "Maker - Elsewhere")}
    full = app.ranker(app.judge(offline=True)).queue()["items"]
    scoped = app.ranker(app.judge(offline=True)).queue(track_ids=selected)["items"]
    assert scoped
    assert [{k: v for k, v in item.items() if k != "rank"} for item in scoped] == [
        {k: v for k, v in item.items() if k != "rank"}
        for item in full
        if item["track_id"] in selected
    ]
    assert len(api.requests) == calls


def test_review_flip_and_undo_move_related_songs_immediately_without_assessing(songs):
    app, api, maker, selector = songs
    before = {
        t: score(app, t)
        for t in (
            "Maker - Sibling",
            "Maker - Elsewhere",
            "Other - Selected",
            "Selector - Production",
            "New - Control",
        )
    }
    tid = track_id(app.db, "Maker - Vote")
    with app.db.read() as conn:
        snapshot = app.db.settings.get(conn, "activity_taste_snapshot")
        model = app.db.settings.get(conn, "model")
        answers = [tuple(r) for r in conn.execute("SELECT * FROM judgements")]
    calls = len(api.requests)
    for verdict, sign in (("up", 1), ("down", -1), ("clear", 0)):
        app.tracks_review(tid, verdict)
        assert app.affinities_show(maker)["roles"]["producer"]["value"] == sign / 3
        assert app.affinities_show(selector)["roles"]["selector"]["value"] == sign / 3
        for track, original in before.items():
            detail = score(app, track)
            expected = sign * (
                PRODUCER_LIMIT / 3
                if track == "Maker - Elsewhere"
                else SELECTOR_LIMIT / 3
                if track == "Other - Selected"
                else (PRODUCER_LIMIT + SELECTOR_LIMIT) / 3
                if track == "Maker - Sibling"
                else 0
            )
            assert detail["score"] - original["score"] == pytest.approx(expected, abs=0.0001)
            assert detail["model_fit"] == original["model_fit"]
        assert app.queue_list(offline=True)["assessment"]["withheld"] == 0
        assert len(api.requests) == calls
        with app.db.read() as conn:
            assert app.db.settings.get(conn, "activity_taste_snapshot") == snapshot
            assert app.db.settings.get(conn, "model") == model
            assert [tuple(r) for r in conn.execute("SELECT * FROM judgements")] == answers


def test_explicit_refresh_absorbs_feedback_once_and_invalidates_only_exact_answers(songs):
    app, api, maker, _ = songs
    tid = track_id(app.db, "Maker - Vote")
    app.tracks_review(tid, "up")
    assert score(app, "Maker - Sibling")["contributions"]["producer_feedback"] > 0
    calls = len(api.requests)
    app.model_train()
    assert len(api.requests) == calls  # Too few labels to assess training targets.
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == 1 / 3
    assert score(app, "Maker - Sibling")["contributions"]["producer_feedback"] > 0
    assert app.queue_list(offline=True)["assessment"]["retained"] == 5
    app.queue_list()
    assert len(api.requests) == calls + 1
    assert score(app, "Maker - Sibling")["contributions"]["producer_feedback"] == 0
    calls = len(api.requests)
    app.model_train()
    app.queue_list()
    assert len(api.requests) == calls  # Unchanged explicit refresh reuses all exact answers.
    app.tracks_review(tid, "down")
    assert score(app, "Maker - Sibling")["contributions"]["producer_feedback"] == pytest.approx(
        -1 / 3, abs=0.0001
    )
    assert len(api.requests) == calls


def test_manual_roles_are_local_bounded_and_do_not_duplicate_legacy_preferences(songs):
    app, api, maker, selector = songs
    app.prefs_set("Maker", "producer", "favourite")
    original = score(app, "Maker - Elsewhere")
    assert original["contributions"]["producer_preferences"] == 1
    baseline_input = app.ranker().taste(None)
    calls = len(api.requests)
    app.affinities_set(maker, "producer", -1)
    changed = score(app, "Maker - Elsewhere")
    assert changed["contributions"]["producer_feedback"] == -PRODUCER_LIMIT
    assert changed["contributions"]["producer_preferences"] == 0
    assert score(app, "Other - Selected")["contributions"]["producer_feedback"] == 0
    app.affinities_set(selector, "selector", 1)
    assert score(app, "Other - Selected")["contributions"]["selector_feedback"] == SELECTOR_LIMIT
    assert score(app, "Selector - Production")["contributions"]["selector_feedback"] == 0
    app.affinities_set(maker, "producer", 0)
    assert score(app, "Maker - Elsewhere")["contributions"]["producer_feedback"] == 0
    assert app.ranker().taste(None) == baseline_input
    assert app.queue_list(offline=True)["assessment"]["withheld"] == 0
    assert len(api.requests) == calls
    app.prefs_set("Maker", "producer", "block")
    assert score(app, "Maker - Elsewhere")["excluded"] == "producer blocked: Maker"


@pytest.mark.parametrize("role", ["producer", "selector"])
def test_manual_adjustment_keeps_learning_from_reviews_and_survives_refresh(songs, role):
    app, api, maker, selector = songs
    person = maker if role == "producer" else selector
    target = "Maker - Elsewhere" if role == "producer" else "Other - Selected"
    vote = track_id(app.db, "Maker - Vote")
    calls = len(api.requests)
    shared = app.ranker().taste(None)
    app.affinities_step(person, role, 1, "one-nudge")
    manual = app.affinities_show(person)["roles"][role]
    assert manual["value"] == manual["adjustment"] == 0.1
    base = score(app, target)["score"]
    for verdict, automatic in (("up", 1 / 3), ("down", -1 / 3), ("clear", 0)):
        app.tracks_review(vote, verdict)
        current = app.affinities_show(person)["roles"][role]
        assert current["automatic"] == automatic
        assert current["adjustment"] == 0.1
        assert current["value"] == pytest.approx(automatic + 0.1)
        difference = score(app, target)["score"] - base
        assert difference == pytest.approx(
            automatic * (PRODUCER_LIMIT if role == "producer" else SELECTOR_LIMIT), abs=0.0001
        )
        # Retrying the original nudge after new evidence cannot apply it again.
        assert app.affinities_step(person, role, 1, "one-nudge")["roles"][role] == current
        assert app.ranker().taste(None) == shared
        assert len(api.requests) == calls
    app.tracks_review(vote, "up")
    app.model_train()
    current = app.affinities_show(person)["roles"][role]
    assert current["adjustment"] == 0.1
    assert current["value"] == pytest.approx(1 / 3 + 0.1)
    app.tracks_review(vote, "down")
    assert app.affinities_show(person)["roles"][role]["value"] == pytest.approx(-1 / 3 + 0.1)
    app.affinities_set(person, role, 0)
    assert app.affinities_show(person)["roles"][role]["value"] == -1 / 3
    assert len(api.requests) == calls


@pytest.mark.parametrize(("sign", "outward", "inward"), [(1, "up", "down"), (-1, "down", "up")])
def test_trust_discards_excess_at_both_limits_and_reverses_immediately(
    songs, sign, outward, inward
):
    app, api, maker, selector = songs
    calls = len(api.requests)
    vote = track_id(app.db, "Maker - Vote")
    other = track_id(app.db, "Maker - Elsewhere")
    app.affinities_set(maker, "producer", sign)
    app.affinities_set(selector, "selector", sign)
    app.affinities_set(maker, "selector", 0.4)
    app.tracks_review(vote, outward)
    for person, role in ((maker, "producer"), (selector, "selector")):
        trust = app.affinities_show(person)["roles"][role]
        assert trust["value"] == sign
        assert trust["adjustment"] == pytest.approx(sign * 2 / 3)

    # A second outward vote affects only the maker. Flipping the first vote
    # then moves both sliders away from the limit.
    app.tracks_review(other, outward)
    assert app.affinities_show(maker)["roles"]["producer"]["adjustment"] == sign * 0.5
    app.tracks_review(vote, inward)
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == sign * 0.5
    assert app.affinities_show(selector)["roles"]["selector"]["value"] == pytest.approx(sign / 3)
    contributions = score(app, "Maker - Sibling")["contributions"]
    assert contributions["producer_feedback"] == pytest.approx(PRODUCER_LIMIT * sign * 0.5)
    assert contributions["selector_feedback"] == pytest.approx(
        SELECTOR_LIMIT * sign / 3, abs=0.0001
    )
    assert app.affinities_show(maker)["roles"]["selector"]["adjustment"] == 0.4
    assert len(api.requests) == calls


def test_clearing_a_vote_can_cross_the_limit_and_dismissing_the_other_moves_back(songs):
    app, _, maker, _ = songs
    up = track_id(app.db, "Maker - Vote")
    down = track_id(app.db, "Maker - Elsewhere")
    app.tracks_review(up, "up")
    app.tracks_review(down, "down")
    app.affinities_set(maker, "producer", 0.9)
    app.tracks_review(down, "clear")
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == 1
    app.tracks_review(up, "dismiss")
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == pytest.approx(2 / 3)


def test_existing_excess_is_discarded_before_an_opposing_vote_and_on_clear(songs):
    app, _, maker, _ = songs
    vote = track_id(app.db, "Maker - Vote")
    app.affinities_set(maker, "producer", 1)
    # Simulate an older database where a like took trust beyond the upper limit.
    with app.db.connect() as conn:
        app.db.reviews.set(conn, vote, "up")
    assert app.affinities_show(maker)["roles"]["producer"]["adjustment"] == 1
    app.tracks_review(track_id(app.db, "Maker - Elsewhere"), "down")
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == pytest.approx(2 / 3)
    app.tracks_review(vote, "clear")
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == pytest.approx(1 / 3)


def test_reviewed_target_and_equivalent_never_supply_their_own_feedback(songs):
    app, _, _, _ = songs
    tid = track_id(app.db, "Maker - Vote")
    app.tracks_review(tid, "up")
    detail = app.tracks_show(tid)
    assert detail["contributions"]["producer_feedback"] == 0
    assert detail["contributions"]["selector_feedback"] == 0
    app.tracks_review(tid, "dismiss")
    assert score(app, "Maker - Sibling")["contributions"]["producer_feedback"] == 0


def test_song_evidence_and_fixed_policy_remain_in_the_real_request(songs):
    app, api, maker, _ = songs
    app.affinities_set(maker, "producer", 1)
    app.queue_list()
    body = api.requests[-1]
    content = body["input"][0]["content"]
    shared = content[0]["text"]
    from crate_digger.judging.questions import ASSESSMENT_POLICY

    assert ASSESSMENT_POLICY in shared
    assert '"assessment_policy"' in shared
    assert '"owner_notes"' not in shared
    assert '"music_preferences"' not in shared
    assert "artist_overrides" not in shared
    assert body["prompt_cache_options"] == {"mode": "explicit", "ttl": "30m"}
    evidence = content[1]["text"]
    assert "Maker - Sibling" in evidence
    assert "Owned tracks played in the same sets" in evidence
    assert "Set genres:" not in evidence
    assert "Maker - Sibling" not in json.dumps(body["questions"])
    assert all(q["type"] == "predicate" for q in body["questions"])


def test_many_selectors_cannot_overwhelm_song_fit(songs):
    app, api, _, _ = songs
    add_set(app.db, "many", [f"Selector {i}" for i in range(20)], ["New - Crowd"])
    with app.db.connect() as conn:
        people = [app.db.people.find(conn, f"Selector {i}")["id"] for i in range(20)]
    for pid in people:
        app.affinities_set(pid, "selector", 1)
    detail = score(app, "New - Crowd")
    assert detail["contributions"]["selector_feedback"] == SELECTOR_LIMIT
    assert detail["model_fit"] is None
    assert detail["recommended"] is None  # Feedback cannot substitute for an assessment.


def test_equivalent_reviews_vote_once_and_conflicts_remain_unknown(songs):
    app, _, maker, _ = songs
    tid = track_id(app.db, "Maker - Vote")
    with app.db.connect() as conn:
        alias = legacy_track(conn, "Maker", "Vote (Original Mix)")
        app.db.reviews.set(conn, tid, "up")
        app.db.reviews.set(conn, alias, "up")
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == 1 / 3
    assert app.tracks_show(alias)["contributions"]["producer_feedback"] == 0
    with app.db.connect() as conn:
        app.db.reviews.set(conn, alias, "down")
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == 0
    assert score(app, "Maker - Sibling")["contributions"]["producer_feedback"] == 0


def test_shared_cache_warms_before_other_batches_are_sent(songs, monkeypatch):
    from threading import Event

    app, _, _, _ = songs
    add_set(app.db, "many-batches", ["S"], [f"Unknown - Song {i}" for i in range(405)])
    from crate_digger.ranking import taste

    monkeypatch.setattr(taste, "ASSESSMENT_POLICY", "Updated policy for cold-prefix check")
    warmed = Event()
    original = FakeApi.__call__
    api = FakeApi()

    def respond(self, request):
        if not self.requests:
            response = original(self, request)
            # Simulate the first server-side prefix write finishing after request receipt.
            warmed.wait(0.05)
            warmed.set()
            return response
        assert warmed.is_set(), "Concurrent cold-prefix write before the first batch completed"
        return original(self, request)

    monkeypatch.setattr(FakeApi, "__call__", respond)
    app.ranker(judge(app.db, api)).judgements(app.ranker().corpus.candidates())
    assert len(api.requests) == 3
    assert sorted(len(r["questions"]) for r in api.requests) == [11, 200, 200]


def test_people_preloads_current_and_neutral_affinities_consistently(songs):
    app, api, maker, _ = songs
    app.tracks_review(track_id(app.db, "Maker - Vote"), "down")
    calls = len(api.requests)
    people = app.people_list(role="dj", limit=50)["items"]
    assert maker in {p["person_id"] for p in people}
    for person in people:
        assert person["affinities"] == app.affinities_show(person["person_id"], display=True)
    assert len(api.requests) == calls
