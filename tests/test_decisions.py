from __future__ import annotations

from conftest import FakeApi, add_set, enable, judge, own, review, track_id

from crate_digger.db import Database
from crate_digger.judging.questions import ACTIVITY_FIT, FIT, intent_question
from crate_digger.ranking.scorer import Ranker


def seed(db: Database) -> None:
    own(db, "Owned Artist - Owned Tune")
    add_set(
        db,
        "https://example.test/1",
        ["DJ One"],
        ["Owned Artist - Owned Tune", "New - Tune", "Liked - Tune"],
    )


def test_request_shape_and_score_normalisation(db: Database) -> None:
    api = FakeApi(fit=3.0)
    values, tokens = judge(db, api).backend.ask(
        "evidence", [intent_question("sunset set"), ACTIVITY_FIT]
    )

    request = api.requests[0]
    assert request["path"] == "/v1/decisions"
    assert api.headers[0]["authorization"] == "Bearer test-key"
    assert request["model"] == "gpt-6-luna" and request["input"] == "evidence"
    assert (
        request["questions"][0]["type"] == "score" and len(request["questions"][0]["levels"]) == 5
    )
    assert request["questions"][1] == {
        "type": "predicate",
        "name": "fit",
        "instructions": ACTIVITY_FIT.instructions,
    }
    assert values == {"intent": 0.75, "fit": 0.9} and tokens == 100


def test_refusals_and_errors_give_null_features(db: Database) -> None:
    refused = judge(db, FakeApi(refuse=True)).ask(None, "text", [FIT])
    failing_api = FakeApi(status=500)
    failing = judge(db, failing_api)
    errors = [failing.ask(None, "other text", [FIT]), failing.ask(None, "other text", [FIT])]

    assert refused == {"fit": None}
    assert errors == [{"fit": None}, {"fit": None}]
    assert len(failing_api.requests) == 2  # errors are not cached
    assert failing.spend()["errors"] == 2


def test_cached_empty_assessments_are_not_requested_again(db: Database) -> None:
    api = FakeApi()
    cached = judge(db, api)
    intent = intent_question("sunset set")
    with db.connect() as conn:
        for question, value in [(FIT, None), (intent, 0.5)]:
            db.judgements.put(
                conn,
                cached.input_hash(question, "evidence"),
                track_id=None,
                model=cached.backend.model,
                question=question.name,
                value=value,
            )
    offline = judge(db, api, offline=True)
    assert offline.ask(None, "evidence", [FIT, intent]) == {"fit": None, "intent": 0.5}
    assert api.requests == []
    assert cached.ask(None, "evidence", [FIT, intent]) == {"fit": None, "intent": 0.5}
    assert api.requests == []


def test_empty_answer_is_logged_and_cached_until_input_changes(db: Database) -> None:
    api = FakeApi(refuse=True)
    cached = judge(db, api)
    events = []
    cached.progress = lambda event, payload: events.append((event, payload))
    assert cached.ask(None, "evidence", [FIT]) == {"fit": None}
    assert events == [("assessment_unanswered", {"track_id": None, "question": "fit"})]
    assert cached.spend()["errors"] == 0
    api.refuse = False
    assert judge(db, api).ask(None, "evidence", [FIT]) == {"fit": None}
    assert len(api.requests) == 1
    assert cached.ask(None, "new evidence", [FIT]) == {"fit": 0.75}
    assert len(api.requests) == 2


def test_taste_card_leaves_out_the_judged_track(db: Database) -> None:
    seed(db)
    review(db, "Liked - Tune", "up")
    with db.connect() as conn:
        db.reviews.refresh_taste(conn)
    included = Ranker(db).taste(None)
    excluded = Ranker(db).taste(track_id(db, "Liked - Tune"))
    assert '"Liked"' in included and '"Liked"' not in excluded
    assert "Owned Artist" in excluded


def test_preferences_reach_the_score_only_as_adjustments(db: Database) -> None:
    seed(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "DJ One", "dj", "favourite")
        db.people.set_pref(conn, "New", "producer", "less")
    card = Ranker(db).taste(None)
    assert "favourite" not in card and "less" not in card


def test_cache_hits_for_identical_input_and_misses_when_the_card_changes(
    db: Database, monkeypatch
) -> None:
    seed(db)
    enable(db)
    api = FakeApi()
    new = track_id(db, "New - Tune")

    first = Ranker(db, judge(db, api)).judgements([new])
    Ranker(db, judge(db, api)).judgements([new])
    assert len(api.requests) == 1 and first[new]["fit"] == 0.9

    from crate_digger.ranking import taste

    monkeypatch.setattr(taste, "ASSESSMENT_POLICY", "Updated internal assessment policy")
    Ranker(db, judge(db, api)).judgements([new])
    assert len(api.requests) == 2

    offline = judge(db, FakeApi(), offline=True)
    monkeypatch.setattr(taste, "ASSESSMENT_POLICY", "Another internal policy update")
    assert Ranker(db, offline).judgements([new])[new] == {"fit": 0.9}


def test_rate_limits_are_retried(db: Database) -> None:
    api = FakeApi(fit=4.0, fail_first=2)

    values = judge(db, api, retries=3).ask(None, "text", [FIT])

    assert values == {"fit": 1.0}
    assert len(api.requests) == 3


def test_decisions_switch_on_when_a_key_is_configured(db: Database, monkeypatch) -> None:
    assert Ranker(db, judge(db, FakeApi())).judge is not None
    with db.connect() as conn:
        db.settings.set_taste(conn, "judge_enabled", False)
    assert Ranker(db, judge(db, FakeApi())).judge is None

    with db.connect() as conn:
        db.settings.set_taste(conn, "judge_enabled", None)
    monkeypatch.delenv("CRATE_DIGGER_TEST_KEY")
    assert Ranker(db, judge(db, FakeApi())).judge is None


def test_judgements_cached_before_the_backend_split_stay_valid(db: Database) -> None:
    text = "Owner notes: none\n\nTrack: Odd Mob - Left To Right (Club Mix)"
    # Hashes computed at a403bdc, before the OpenAI client moved behind JudgeBackend.
    before = {
        "abe83fc997784aa29d25cbbc6cb8ff59658a8c5d6d5af4f5d646e1f9272192e9": ("fit", 0.75),
    }
    with db.connect() as conn:
        for input_hash, (question, value) in before.items():
            db.judgements.put(
                conn, input_hash, track_id=None, model="gpt-6-luna", question=question, value=value
            )
    api = FakeApi()
    offline = judge(db, api, offline=True)

    values = offline.ask(None, text, [FIT])

    assert values == {"fit": 0.75}
    assert api.requests == []
    assert offline.input_hash(intent_question("sunset set"), text) == (
        "6db7ba1ec5e221c52f18ebe6d3388b149ad9ac681fe9bc2007ed1fd5a82c43d8"
    )


def test_a_rejected_key_stops_further_requests(db: Database) -> None:
    api = FakeApi(status=401)
    rejected = judge(db, api, workers=1)

    answers = rejected.ask_many([(None, f"evidence {i}", [FIT]) for i in range(40)])

    assert len(api.requests) == 1 and answers == [{"fit": None}] * 40
    spend = rejected.spend()
    assert spend["errors"] == 1 and "rejected the Decisions API key (401)" in spend["unavailable"]
    assert "CRATE_DIGGER_TEST_KEY" in spend["unavailable"]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0


def test_recommendation_probability_parsing_rejects_invalid_answers():
    from crate_digger.integrations.openai_decisions.plugin import value
    from crate_digger.judging.questions import ACTIVITY_FIT

    for probability in (0, 0.73, 1):
        assert value(ACTIVITY_FIT, {"type": "predicate", "probability": probability}) == probability
    for probability in (-0.1, 1.1, float("nan"), float("inf"), None, True, "invalid"):
        assert value(ACTIVITY_FIT, {"type": "predicate", "probability": probability}) is None
    assert value(ACTIVITY_FIT, {"type": "score", "score": 3}) is None
    assert value(ACTIVITY_FIT, {"type": "refusal"}) is None


def test_score_parsing_rejects_invalid_or_out_of_rubric_answers():
    from crate_digger.integrations.openai_decisions.plugin import value

    assert value(FIT, {"type": "score", "score": 2.5}) == 0.625
    for score in (-1, 5, float("nan"), float("inf"), None, True, "invalid"):
        assert value(FIT, {"type": "score", "score": score}) is None


def test_batched_cache_keys_match_individual_questions(db):
    cached = judge(db, FakeApi(), offline=True)
    questions = [ACTIVITY_FIT, intent_question('Sélection "A"')]
    for material in ("", 'Évidence\n"song"\\track', "Repeated evidence " * 250_000):
        assert cached.backend.input_hashes(questions, material) == [
            cached.input_hash(question, material) for question in questions
        ]
