"""Personal taxonomy, verified routing, isolated caches and bounded lifecycle acceptance."""

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, cache_assessments, judge, legacy_track, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db.identity import TrackIdentity
from crate_digger.genres.catalogue import detail
from crate_digger.genres.engine import GenreModel
from crate_digger.genres.enrichment import categorise, collect
from crate_digger.genres.models import GenreTerm
from crate_digger.genres.resolver import resolve
from crate_digger.judging.backend import JudgeUnavailable
from crate_digger.judging.questions import ChoiceAnswer
from crate_digger.providers.provider import GenreProvider, LookupBudget, Provider, ProviderConfig


class Store(Provider, GenreProvider):
    name = "store"
    label = "Store"
    config_model = ProviderConfig
    genre_priority = 100

    def __init__(self):
        super().__init__(ProviderConfig())
        self.calls = []
        self.result = [GenreTerm("Dance", "1")]

    def search(self, track):
        raise AssertionError("A saved match must not be searched again")

    def track_genres(self, external_id, budget):
        budget.take()
        self.calls.append(external_id)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def setup(tmp_path, monkeypatch):
    services = Services(
        AppConfig.model_validate({"database": {"path": str(tmp_path / "genres.db")}})
    )
    add_set(services.db, "genre-set", ["DJ"], ["Maker - Tune", "Other - Another"])
    store = Store()
    monkeypatch.setattr(services, "providers", lambda *args: [store])

    def eligible(svc, ids=None):
        if ids is not None:
            return list(dict.fromkeys(ids))
        with svc.db.read() as conn:
            return list(TrackIdentity.load(conn).groups)

    monkeypatch.setattr("crate_digger.genres.selection.recommended_ids", eligible)
    return services, store, track_id(services.db, "Maker - Tune")


def bucket(services, name):
    services.genres_set("bucket", {"name": name})
    return next(b["id"] for b in services.genres_list()["buckets"] if b["name"] == name)


def test_compact_catalogue_preserves_recording_counts_without_ranking_or_evidence(
    setup, monkeypatch
):
    services, _, tid = setup
    bid = bucket(services, "Dance")
    other = track_id(services.db, "Other - Another")
    with services.db.connect() as conn:
        duplicate = legacy_track(conn, "Maker", "Tune (Original Mix)")
        services.db.genres.assign(conn, [tid, duplicate], bid, "exact_provider_bucket", {})
        conn.execute(
            "INSERT INTO genre_assignments VALUES (?,?,?,?,0,'2026-10-29')",
            (other, bid, "contextual_inference", json.dumps({"confidence": 0.09})),
        )
        cid = services.db.genres.concept(conn, "Deep Dance")
        services.db.genres.group(conn, cid, bid)
        services.db.genres.alias(conn, "Dance music", cid, "store")
    full = services.genres_list()

    def unexpected(*args, **kwargs):
        pytest.fail("Compact catalogue reads must not rank, analyse evidence or write")

    monkeypatch.setattr("crate_digger.genres.selection.recommended_ids", unexpected)
    monkeypatch.setattr("crate_digger.genres.learning.support", unexpected)
    monkeypatch.setattr(services, "providers", unexpected)
    monkeypatch.setattr(services.db, "connect", unexpected)
    compact = services.genres_list(details=False)
    assert compact.keys() == {"buckets", "concepts", "aliases", "parents", "revision"}
    assert compact["buckets"] == full["buckets"]
    assert compact["buckets"][0]["tracks"] == 1
    assert compact["aliases"] == full["aliases"]
    assert compact["parents"] == full["parents"]
    statistics = {"recordings", "artists", "taxonomy_supported", "ready"}
    assert compact["concepts"] == [
        {k: v for k, v in concept.items() if k not in statistics} for concept in full["concepts"]
    ]


def test_compact_mutation_responses_skip_unused_statistics_and_keep_local_recomputation(
    setup, monkeypatch
):
    services, store, tid = setup

    def unexpected(*args, **kwargs):
        pytest.fail("Compact responses must not rank or analyse vocabulary evidence")

    monkeypatch.setattr("crate_digger.genres.selection.recommended_ids", unexpected)
    monkeypatch.setattr("crate_digger.genres.learning.support", unexpected)
    with TestClient(create_app(services, token="secret")) as client:
        headers = {"Authorization": "Bearer secret"}
        assert client.get("/api/genres?details=false").status_code == 401
        listing = client.get("/api/genres?details=false", headers=headers)
        assert listing.status_code == 200
        assert listing.json().keys() == {"buckets", "concepts", "aliases", "parents", "revision"}
        result = client.patch(
            "/api/genres?details=false",
            headers=headers,
            json={"resource": "bucket", "values": {"name": "Dance"}},
        )
        assert result.status_code == 200
        bid = result.json()["buckets"][0]["id"]
        assert "coverage" not in result.json()
        observe(services, tid, names=("Dance",))
        renamed = client.patch(
            "/api/genres?details=false",
            headers=headers,
            json={"resource": "bucket", "values": {"id": bid, "name": "Dancefloor"}},
        )
        assert renamed.status_code == 200
        assert detail(services, tid)["label"] == "Dancefloor"
        removed = client.request(
            "DELETE",
            "/api/genres?details=false",
            headers=headers,
            json={"resource": "bucket", "values": {"id": bid}},
        )
        assert removed.status_code == 200
        assert removed.json()["buckets"][0]["state"] == "retired"
        assert "coverage" not in removed.json()
        assert detail(services, tid) is None
    assert store.calls == []


def observe(services, tid, provider="store", names=("Dance",), priority=100, verified=True):
    db = services.db
    with db.connect() as conn:
        track = db.tracks.get(conn, tid)
        evidence = (
            {
                "method": "reference",
                "target": {"artist": track["artist"], "title": track["title"]},
                "candidate": {"external_id": str(tid)},
            }
            if verified
            else None
        )
        db.links.set(conn, tid, provider, str(tid), f"https://test.example/{tid}", None, evidence)
        db.genres.observe(
            conn,
            tid,
            provider,
            str(tid),
            [asdict(GenreTerm(n, str(i))) for i, n in enumerate(names)],
            priority,
        )


class Model:
    model = "test-model"

    def __init__(self):
        self.calls = []
        self.failure = False
        self.confidence = 0.95

    def available(self):
        return True

    def cache_material(self, question, text):
        return json.dumps([self.model, asdict(question), text], sort_keys=True)

    def choose_many(self, text, questions):
        self.calls.append((text, questions))
        if self.failure:
            raise JudgeUnavailable("Unavailable")
        answers = {}
        for question in questions:
            choice = next((v for v, _ in question.choices if v == "style"), question.choices[0][0])
            answers[question.name] = ChoiceAnswer(
                choice, {v: float(v == choice) for v, _ in question.choices}, self.confidence
            )
        return answers, 100


@pytest.mark.parametrize("failure", [False, True])
def test_genre_model_usage_separates_tracks_and_vocabulary(setup, monkeypatch, failure):
    from crate_digger.judging.questions import ChoiceQuestion

    services, _, tid = setup
    backend = Model()
    backend.failure = failure
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    model = GenreModel(services, 10)
    questions = [
        ChoiceQuestion(str(tid), "Track", (("1", "Dance"), ("2", "House"))),
        ChoiceQuestion("concept-1", "Genre", (("style", "Style"), ("broad", "Broad"))),
    ]
    model.answers("Context", questions)
    if not failure:
        model.answers("Context", questions)
    report = model.report()
    for kind in ("tracks", "vocabulary"):
        assert report[kind] == dict(questions=1, cached=int(not failure), failed=int(failure))
    assert report["questions"] == 2
    assert report["cached"] == 2 * int(not failure)
    assert report["failed"] == model.failed == 2 * int(failure)


@pytest.mark.parametrize("operation", ["classify", "recompute"])
def test_genre_routing_lookups_are_loaded_once_per_pass(setup, monkeypatch, operation):
    from unittest.mock import Mock

    from crate_digger.genres import engine

    services, _, tid = setup
    bucket(services, "Dance")
    bucket(services, "House")
    second = track_id(services.db, "Other - Another")
    observe(services, tid)
    observe(services, second)
    repo = services.db.genres
    lookup = Mock(wraps=repo.lookup)
    memberships = Mock(wraps=repo.memberships)
    monkeypatch.setattr(repo, "lookup", lookup)
    monkeypatch.setattr(repo, "memberships", memberships)
    getattr(engine, operation)(services, [tid, second])
    assert lookup.call_count == memberships.call_count == 1
    assert detail(services, tid)["label"] == detail(services, second)["label"] == "Dance"


def observation(provider, names, priority=0, verified=True):
    return dict(
        provider=provider, terms=[dict(name=n) for n in names], priority=priority, verified=verified
    )


@pytest.mark.parametrize(
    "rows,expected",
    [
        ([observation("a", ["Dance"]), observation("b", ["Dance"])], "1"),
        ([observation("a", ["Dance"]), observation("a", ["Dance"])], None),
        ([observation("a", ["Dance"]), observation("b", ["Dance"], verified=False)], None),
        (
            [observation("a", ["Dance"]), observation("b", ["House"]), observation("c", ["Dance"])],
            None,
        ),
        ([observation("a", ["Dance / Pop"]), observation("b", ["Dance"])], None),
        ([observation("a", ["Mainstage"], 100), observation("b", ["House"])], "3"),
        ([observation("a", ["Mainstage"], 100, False)], None),
    ],
)
def test_verified_agreement_and_exact_provider_priority(rows, expected):
    names = {("dance", ""): 1, ("house", ""): 2, ("mainstage", ""): 3}
    answer = resolve(rows, names, {1: "1", 2: "2", 3: "3"}, set())
    assert (answer.bucket_id if answer else None) == expected


def test_specific_provider_child_beats_parent_only_with_explicit_metadata():
    row = observation("trusted", ["House", "Tech House"], 100)
    aliases = {("house", ""): 1, ("tech house", ""): 2}
    assert resolve([row], aliases, {1: "1", 2: "2"}, set()) is None
    row["terms"][1]["specific"] = True
    assert resolve([row], aliases, {1: "1", 2: "2"}, set()).bucket_id == "2"


@pytest.mark.parametrize(
    "label,expected",
    [
        ("UK Garage / Bassline", "UK Garage"),
        ("Techno (Peak Time / Driving)", "Techno"),
        ("Hard Dance / Hardcore / Neo Rave", "Hard Dance"),
        ("Drum & Bass", "Drum & Bass"),
        ("Melodic House & Techno", None),
        ("Dance / Pop", None),
    ],
)
def test_trusted_categories_resolve_one_allowed_genre_without_inference(label, expected):
    names = [
        "UK Garage",
        "Techno",
        "Hard Dance",
        "Drum & Bass",
        "Melodic House",
        "Melodic Techno",
        "Dance",
        "House",
        "Pop",
    ]
    aliases = {(name.casefold(), ""): i for i, name in enumerate(names)}
    memberships = {i: name for i, name in enumerate(names) if name != "Pop"}
    answer = resolve(
        [observation("catalogue", [label], 100), observation("other", ["House"])],
        aliases,
        memberships,
        set(),
        exclusions={names.index("Pop")},
    )
    assert (answer.bucket_id if answer else None) == expected


def test_parsed_provider_category_assigns_and_clears_retry_without_model_calls(setup, monkeypatch):
    services, _, tid = setup
    bucket(services, "UK Garage")
    bucket(services, "House")
    observe(services, tid, names=("UK Garage / Bassline",))
    backend = Model()
    backend.failure = True
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    from crate_digger.genres.retries import save

    with services.db.connect() as conn:
        save(conn, tid, "previous-low-confidence-input", 1)
    result = categorise(services, [tid])
    assert result["assigned"] == 1 and result["model"]["questions"] == 0
    assert not backend.calls
    assert detail(services, tid)["label"] == "UK Garage"
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_inference_retries").fetchone()[0] == 0


def test_owner_composite_mapping_resolves_without_model_calls(setup, monkeypatch):
    services, _, tid = setup
    techno = bucket(services, "Techno")
    bucket(services, "Melodic House")
    bucket(services, "Melodic Techno")
    services.genres_set("group", {"name": "Melodic House & Techno", "bucket_id": techno})
    observe(services, tid, names=("Melodic House & Techno",))
    backend = Model()
    backend.failure = True
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    result = categorise(services, [tid])
    assert result["assigned"] == 1 and result["model"]["questions"] == 0
    assert not backend.calls
    assert detail(services, tid)["label"] == "Techno"


def test_owner_grouping_is_used_in_model_inputs_when_other_genres_conflict(setup, monkeypatch):
    services, _, tid = setup
    dance = bucket(services, "Dance")
    bucket(services, "House")
    services.genres_set("group", {"name": "Pop", "bucket_id": dance})
    observe(services, tid, names=("Pop", "House"))
    backend = Model()
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    assert categorise(services, [tid])["model"]["questions"] == 1
    question = backend.calls[0][1][0]
    evidence = json.loads(question.instructions.split(": ", 1)[1])
    terms = evidence["genres"][0]["terms"]
    assert terms[0]["name"] == "Pop" and terms[0]["genres"] == ["Dance"]
    assert terms[1]["name"] == "House" and terms[1]["genres"] == ["House"]


def test_empty_bootstrap_and_personal_crud_are_local(setup, monkeypatch):
    services, _, tid = setup
    assert services.genres_list()["buckets"] == []
    monkeypatch.setattr(
        services, "judge_backend", lambda: pytest.fail("Settings must not construct a model")
    )
    dance = bucket(services, "Dance")
    house = bucket(services, "House")
    concepts = {c["name"]: c["id"] for c in services.genres_list()["concepts"]}
    services.genres_set("alias", {"name": "dance music", "concept_id": concepts["Dance"]})
    services.genres_set("parent", {"child_id": concepts["House"], "parent_id": concepts["Dance"]})
    with pytest.raises(ValueError, match="cycles"):
        services.genres_set(
            "parent", {"child_id": concepts["Dance"], "parent_id": concepts["House"]}
        )
    observe(services, tid, names=("dance music",))
    assert services.genres_recompute()["resolved"] == 1
    assert services.tracks_genre(tid, house)["primary_genre"]["label"] == "House"
    assert services.tracks_genre(tid, None)["primary_genre"]["label"] == "Dance"
    services.genres_set("merge", {"source_id": dance, "target_id": house})
    assert detail(services, tid)["label"] == "House"
    assert services.genres_list()["parents"]


def test_observations_require_current_verified_link_and_never_raw_metadata_mutations(setup):
    services, _, tid = setup
    bucket(services, "Dance")
    observe(services, tid, verified=False)
    assert services.genres_recompute()["resolved"] == 0
    observe(services, tid)
    assert services.genres_recompute()["resolved"] == 1
    with services.db.connect() as conn:
        assert conn.execute("SELECT genre FROM tracks WHERE id=?", (tid,)).fetchone()[0] is None
        conn.execute("UPDATE track_links SET external_id='replacement'")
        assert services.db.genres.observations(conn, [tid], {"store"}) == []


def test_model_cache_is_separate_exact_and_retains_valid_tags_on_failure(setup, monkeypatch):
    services, _, tid = setup
    bucket(services, "Dance")
    bucket(services, "House")
    backend = Model()
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    first = categorise(services, [tid])
    assert first["model"]["questions"] == 1 and first["assigned"] == 1
    assert categorise(services, [tid])["model"]["cached"] == 1
    assert len(backend.calls) == 1
    bucket(services, "Techno")
    backend.failure = True
    result = categorise(services, [tid])
    assert result["assigned"] == 1 and result["model"]["failed"] == 1
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM judgements").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 1
    assert "Unknown" not in str(detail(services, tid))


def test_bucket_merge_preserves_inference_and_confidence_gate(setup):
    services, _, tid = setup
    source, target = bucket(services, "Dance"), bucket(services, "House")
    with services.db.connect() as conn:
        services.db.genres.assign(
            conn,
            [tid],
            source,
            "contextual_inference",
            {
                "status": "inferred",
                "confidence": 0.8,
                "probabilities": {str(source): 1.0},
            },
        )
    services.genres_set("merge", {"source_id": source, "target_id": target})
    tag = detail(services, tid)
    assert tag["label"] == "House" and tag["basis"] == "contextual_inference"
    assert tag["confidence"] == 0.8
    assert tag["bucket_merges"] == [{"source_id": source, "target_id": target}]
    with services.db.connect() as conn:
        conn.execute("UPDATE genre_assignments SET detail=json_set(detail,'$.confidence',0.09)")
    assert detail(services, tid) is None


def test_migration_recovers_old_merged_inference_provenance(setup):
    from crate_digger.db.migrations import MIGRATIONS

    services, _, tid = setup
    bid = bucket(services, "Dance")
    with services.db.connect() as conn:
        services.db.genres.assign(
            conn,
            [tid],
            bid,
            "owner_grouping",
            {
                "status": "inferred",
                "confidence": 0.8,
                "probabilities": {str(bid): 1.0},
            },
        )
        script = next(
            s
            for s in MIGRATIONS
            if "UPDATE genre_assignments SET basis='contextual_inference'" in s
        )
        conn.executescript(script)
    assert detail(services, tid)["basis"] == "contextual_inference"


def test_genre_filter_uses_saved_assignments_before_paging_and_preserves_rank(setup):
    services, _, _ = setup
    add_set(services.db, "filter-extra", ["DJ"], ["Third - Last"])
    cache_assessments(services)
    bid = bucket(services, "House")
    rows = services.queue_list(offline=True)["items"]
    assert len(rows) == 3
    with services.db.connect() as conn:
        services.db.genres.assign(
            conn, [r["track_id"] for r in rows[1:]], bid, "exact_provider_bucket", {}
        )
        answers = conn.execute("SELECT count(*) FROM judgements").fetchone()[0]
    with TestClient(create_app(services, "test")) as client:
        headers = {"Authorization": "Bearer test"}
        page = client.get(f"/api/queue?genre_id={bid}&limit=1&offset=1", headers=headers).json()
        assert page["total"] == 2 and len(page["items"]) == 1
        assert page["items"][0]["track_id"] == rows[2]["track_id"]
        assert page["items"][0]["rank"] == rows[2]["rank"]
        assert page["items"][0]["score"] == rows[2]["score"]
        untagged = client.get("/api/queue?genre_id=0", headers=headers).json()
        assert [r["track_id"] for r in untagged["items"]] == [rows[0]["track_id"]]
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM judgements").fetchone()[0] == answers


def test_unavailable_genre_metadata_uses_a_long_cooldown_without_failing_assignment(setup):
    from crate_digger.providers.provider import LookupUnavailable

    services, store, tid = setup
    bucket(services, "Dance")
    observe(services, tid)
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations")
    store.result = LookupUnavailable("Not available in this territory")
    first = services.genres_enrich(track_ids=[tid])
    assert first["status"] == "done" and first["providers"]["store"]["genres"]["unavailable"] == 1
    services.genres_enrich(track_ids=[tid])
    assert len(store.calls) == 1


def test_unavailable_model_does_not_make_fake_unknown_tag(setup, monkeypatch):
    services, _, tid = setup
    bucket(services, "Dance")
    bucket(services, "House")
    backend = Model()
    backend.failure = True
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    result = categorise(services, [tid])
    assert result["pending"] == 1
    assert detail(services, tid) is None


@pytest.mark.parametrize(
    "confidence,accepted", [(0.0899, False), (0.09, False), (0.0901, True), (0.1, True)]
)
def test_track_genre_confidence_cutoff_applies_to_new_and_cached_answers(
    setup, monkeypatch, confidence, accepted
):
    services, _, tid = setup
    bucket(services, "Dance")
    bucket(services, "House")
    backend = Model()
    backend.confidence = confidence
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    monkeypatch.setattr(services, "providers", lambda *args: [])
    first = services.genres_enrich(limit=2)
    assert first["status"] == "done" and first["remaining"] == 0
    assert first["withheld"] == (0 if accepted else 2)
    assert bool(detail(services, tid)) is accepted
    with services.db.read() as conn:
        assert {r[0] for r in conn.execute("SELECT state FROM genre_backfill_items")} == {
            "done" if accepted else "withheld"
        }
    if accepted:
        with services.db.connect() as conn:
            conn.execute(
                "INSERT INTO genre_inference_retries VALUES (?,'previous-cutoff',1,'2100-01-01')",
                (tid,),
            )
    repeated = services.genres_enrich(track_ids=[tid])
    assert repeated["model"]["questions"] == 0
    assert repeated["model"]["cached"] == 1
    assert repeated["status"] == "done"
    assert bool(detail(services, tid)) is accepted
    assert len(backend.calls) == 1
    if accepted:
        with services.db.read() as conn:
            assert (
                conn.execute(
                    "SELECT 1 FROM genre_inference_retries WHERE track_id=?", (tid,)
                ).fetchone()
                is None
            )


def test_old_low_confidence_genres_are_hidden_and_removed_locally(setup, monkeypatch):
    services, _, tid = setup
    dance = bucket(services, "Dance")
    with services.db.connect() as conn:
        conn.execute(
            "INSERT INTO genre_assignments VALUES (?,?,?,?,0,'2026-10-29')",
            (tid, dance, "contextual_inference", json.dumps({"confidence": 0.09})),
        )
    monkeypatch.setattr(
        services, "judge_backend", lambda: pytest.fail("Local cleanup must not call a model")
    )
    assert detail(services, tid) is None
    assert services.genres_list()["coverage"]["assigned"] == 0
    services.genres_recompute()
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_assignments").fetchone()[0] == 0
    services.tracks_genre(tid, dance)
    assert detail(services, tid)["label"] == "Dance"


def test_low_confidence_retries_back_off_persist_and_resume_due_withheld_items(setup, monkeypatch):
    from crate_digger.genres import retries

    services, _, tid = setup
    bucket(services, "Dance")
    bucket(services, "House")
    backend = Model()
    backend.confidence = 0.09
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    monkeypatch.setattr(services, "providers", lambda *args: [])
    clock = [datetime(2030, 1, 1, tzinfo=UTC)]
    monkeypatch.setattr("crate_digger.genres.engine.now", lambda: clock[0].isoformat())
    monkeypatch.setattr(retries, "now", lambda: clock[0].isoformat())

    first = services.genres_enrich(limit=2)
    assert first["withheld"] == 2 and first["status"] == "done"
    assert services.genres_enrich(limit=2)["recordings"] == 0
    assert categorise(services, [tid])["model"]["cached"] == 1
    assert len(backend.calls) == 1
    for attempts, days in enumerate([1, 2, 4, 8, 16, 30, 30], start=2):
        clock[0] += timedelta(days=days)
        result = services.genres_enrich(limit=2)
        assert result["manifest_id"] == first["manifest_id"]
        assert result["model"]["questions"] == 2 and result["withheld"] == 2
        with services.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM genre_inference_retries WHERE track_id=?", (tid,)
            ).fetchone()
            assert row["attempts"] == attempts
            assert datetime.fromisoformat(row["retry_at"]) == clock[0] + timedelta(
                days=min(days * 2, 30)
            )
    clock[0] += timedelta(days=30)
    backend.confidence = 0.8
    assert services.genres_enrich(limit=2)["assigned"] == 2
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_inference_retries").fetchone()[0] == 0
    assert detail(services, tid)["confidence"] == 0.8


@pytest.mark.parametrize("verdict", ["dismiss", "down"])
def test_negative_review_stops_due_genre_retry_even_when_forced(tmp_path, monkeypatch, verdict):
    services, store, ids = threshold_library(tmp_path, monkeypatch)
    reader = services.judge(offline=True)
    monkeypatch.setattr(services, "judge", lambda **kwargs: reader)
    bucket(services, "House")
    services.genres_set("exclusion", {"name": "Pop"})
    tid = ids["Positive"]
    observe(services, tid, names=("Dance / Pop",))
    backend = Model()
    backend.confidence = 0.09
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    assert services.genres_enrich(track_ids=[tid])["withheld"] == 1
    with services.db.connect() as conn:
        equivalent = legacy_track(conn, "Positive", "Yes (Original Mix)")
    services.tracks_review(equivalent, verdict)
    with services.db.connect() as conn:
        conn.execute("UPDATE genre_inference_retries SET retry_at='2000-01-01T00:00:00+00:00'")
    store.calls.clear()
    result = services.genres_enrich(track_ids=[tid], force=True)
    assert result["recordings"] == 0
    assert not store.calls and len(backend.calls) == 1


def test_raw_provider_genre_is_not_exposed_before_model_classification(setup, monkeypatch):
    services, _, tid = setup
    bucket(services, "Dance")
    bucket(services, "House")
    services.genres_set("exclusion", {"name": "Pop"})
    observe(services, tid, names=("Dance / Pop",))
    assert services.tracks_show(tid)["primary_genre"] is None
    reader = services.judge(offline=True)
    monkeypatch.setattr(services, "judge", lambda **kwargs: reader)

    class CheckedModel(Model):
        def choose_many(self, text, questions):
            assert services.tracks_show(tid)["primary_genre"] is None
            evidence = json.loads(
                questions[0].instructions.split("Choose the best-supported offered bucket: ", 1)[1]
            )
            assert evidence["genres"][0]["terms"][0]["name"] == "Dance / Pop"
            assert evidence["genres"][0]["terms"][0]["genres"] == ["Dance", "Pop"]
            with services.db.read() as conn:
                assert services.db.genres.assignment(conn, [tid]) is None
            return super().choose_many(text, questions)

    monkeypatch.setattr(services, "judge_backend", lambda: CheckedModel())
    result = categorise(services, [tid])
    assert result["model"]["questions"] == 1
    tag = services.tracks_show(tid)["primary_genre"]
    assert tag["label"] == "Dance"
    assert tag["basis"] == "contextual_inference"


def test_collect_accounts_for_budget_and_preserves_previous_evidence_on_error(setup):
    services, store, tid = setup
    observe(services, tid)
    assert collect(services, store, [tid], LookupBudget(0), force=True)["deferred"] == 1
    store.result = TimeoutError("offline")
    assert collect(services, store, [tid], LookupBudget(1), force=True)["failed"] == 1
    with services.db.read() as conn:
        assert (
            services.db.genres.observations(conn, [tid], {"store"})[0]["terms"][0]["name"]
            == "Dance"
        )
    assert collect(services, store, [tid], LookupBudget(1))["skipped"] == 1


@pytest.mark.parametrize("outcome", ["matched", "missed", "failed"])
def test_replacement_match_does_not_inherit_genre_attempt_cooldown(setup, outcome):
    services, store, tid = setup
    observe(services, tid)
    with services.db.connect() as conn:
        services.db.genres.attempt(conn, tid, store.name, outcome)
        track = services.db.tracks.get(conn, tid)
        evidence = {
            "method": "reference",
            "target": {"artist": track["artist"], "title": track["title"]},
            "candidate": {"external_id": "replacement"},
        }
        services.db.links.set(
            conn, tid, store.name, "replacement", "https://test.example/new", None, evidence
        )
    result = collect(services, store, [tid], LookupBudget(1))
    assert store.calls == ["replacement"]
    assert result["matched"] == 1
    with services.db.read() as conn:
        assert (
            services.db.genres.observations(conn, [tid], {store.name})[0]["external_id"]
            == "replacement"
        )


def test_rechecking_same_match_preserves_genre_failure_cooldown(setup):
    services, store, tid = setup
    observe(services, tid)
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations")
        services.db.genres.attempt(conn, tid, store.name, "failed")
    observe(services, tid, names=())
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations")
    assert collect(services, store, [tid], LookupBudget(1))["deferred"] == 1
    assert store.calls == []


@pytest.mark.parametrize("mode", ["failure", "unavailable", "budget", "missing_answer"])
def test_retained_genre_tag_does_not_complete_a_deferred_model_refresh(setup, monkeypatch, mode):
    # Provider evidence can be observed again while the model refresh is deferred.
    # Hold its timestamp fixed so equality checks the complete retained tag.
    monkeypatch.setattr("crate_digger.db.genres.now", lambda: "2026-10-01T00:00:00+00:00")
    services, store, tid = setup
    store.result = []
    bucket(services, "Dance")
    bucket(services, "House")
    second = track_id(services.db, "Other - Another")
    observe(services, tid, names=())
    observe(services, second)
    backend = Model()
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    assert categorise(services, [tid])["assigned"] == 1
    retained = detail(services, tid)
    bucket(services, "Techno")
    if mode == "failure":
        backend.failure = True
    elif mode == "unavailable":
        monkeypatch.setattr(backend, "available", lambda: False)
    elif mode == "budget":
        services.genres_set("policy", {"model_questions": 0})
    else:
        monkeypatch.setattr(backend, "choose_many", lambda *args: ({}, 0))

    first = services.genres_enrich(limit=2)
    assert first["remaining"] == 1
    assert first["status"] == "partial"
    assert detail(services, tid) == retained
    with services.db.read() as conn:
        states = dict(conn.execute("SELECT track_id,state FROM genre_backfill_items"))
    assert states == {tid: "pending", second: "done"}

    backend.failure = False
    monkeypatch.setattr(backend, "available", lambda: True)
    monkeypatch.setattr(backend, "choose_many", Model.choose_many.__get__(backend))
    services.genres_set("policy", {"model_questions": 200})
    second_pass = services.genres_enrich(limit=2)
    assert second_pass["manifest_id"] == first["manifest_id"]
    assert second_pass["remaining"] == 0
    assert second_pass["status"] == "done"
    assert second_pass["model"]["questions"] == 1


def test_source_only_bucket_cannot_be_restored_until_exclusion_is_removed(setup):
    services, _, tid = setup
    bid = bucket(services, "House")
    services.genres_remove("bucket", {"id": bid})
    services.genres_set("exclusion", {"name": "House"})
    with pytest.raises(ValueError, match="source-only"):
        services.genres_set("bucket", {"id": bid, "state": "active"})
    assert services.genres_list()["buckets"][0]["state"] == "retired"
    assert categorise(services, [tid])["assigned"] == 0
    services.genres_remove("exclusion", {"name": "House"})
    services.genres_set("bucket", {"id": bid, "state": "active"})
    observe(services, tid, names=("House",))
    assert services.genres_recompute()["resolved"] == 1


def test_conflicting_equivalent_overrides_need_deliberate_resolution(setup):
    services, _, tid = setup
    dance, house = bucket(services, "Dance"), bucket(services, "House")
    with services.db.connect() as conn:
        other = legacy_track(conn, "Maker", "Tune (Original Mix)")
        services.db.genres.override(conn, [tid], dance)
        services.db.genres.override(conn, [other], house)
    assert services.genres_recompute()["conflicts"] == 1
    assert detail(services, tid) is None
    assert services.tracks_genre(other, dance)["primary_genre"]["label"] == "Dance"


def test_conflicting_collection_labels_do_not_keep_a_stale_inference(setup):
    from crate_digger.genres.collection import admit
    from crate_digger.text.timeutil import now

    services, _, tid = setup
    house = bucket(services, "House")
    bucket(services, "Techno")
    with services.db.connect() as conn:
        other = legacy_track(conn, "Maker", "Tune (Original Mix)")
        conn.executemany(
            "INSERT INTO owned_copies(track_id,collection,genre,synced_at) VALUES (?,'rekordbox',?,?)",
            [(tid, "House", now()), (other, "Techno", now())],
        )
        services.db.genres.assign(
            conn, [tid, other], house, "contextual_inference", {"confidence": 0.95}
        )
    admit(services)
    assert services.genres_recompute()["conflicts"] == 1
    assert detail(services, tid) is None
    assert services.tracks_genre(tid, house)["primary_genre"]["basis"] == "override"


def test_known_collection_label_takes_precedence_over_provider_genre(setup):
    from crate_digger.text.timeutil import now

    services, _, tid = setup
    bucket(services, "House")
    bucket(services, "Techno")
    observe(services, tid, names=("Techno",))
    with services.db.connect() as conn:
        conn.execute(
            "INSERT INTO owned_copies(track_id,collection,genre,synced_at) VALUES (?,'rekordbox','House',?)",
            (tid, now()),
        )
    services.genres_recompute()
    assert detail(services, tid)["label"] == "House"
    assert detail(services, tid)["basis"] == "collection"


def test_clean_install_admission_needs_distinct_recordings_artists_and_not_inference(
    setup, monkeypatch
):
    services, _, tid = setup
    backend = Model()
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    services.genres_set("policy", {"minimum_recordings": 2, "minimum_artists": 2})
    observe(services, tid, names=("Jump-Up",))
    assert categorise(services, [tid])["vocabulary"]["admitted"] == 0
    other = track_id(services.db, "Other - Another")
    observe(services, other, names=("Jump-Up",))
    result = categorise(services, [tid, other])
    assert result["vocabulary"]["admitted"] == 1 and result["assigned"] == 2
    assert [b["name"] for b in services.genres_list()["buckets"]] == ["Jump-Up"]


def test_source_only_exclusions_and_retired_buckets_survive_admission(setup, monkeypatch):
    services, _, tid = setup
    backend = Model()
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    services.genres_set("policy", {"minimum_recordings": 1, "minimum_artists": 1})
    services.genres_set("exclusion", {"name": "Pop"})
    dance = bucket(services, "Dance")
    services.genres_remove("bucket", {"id": dance})
    observe(services, tid, names=("Pop", "Dance"))
    result = categorise(services, [tid])
    assert result["vocabulary"]["admitted"] == 0 and result["pending"] == 1
    assert not backend.calls


def test_backfill_manifest_is_frozen_resumable_and_cache_only_ranking_unchanged(setup, monkeypatch):
    services, _, tid = setup
    bucket(services, "Dance")
    cache_assessments(services)
    before = services.queue_list(offline=True)
    monkeypatch.setattr(services, "providers", lambda *args: [])
    first = services.genres_enrich(limit=1)
    assert first["remaining"] == 1
    add_set(services.db, "later", ["DJ"], ["Third - Later"])
    second = services.genres_enrich(limit=1)
    assert first["manifest_id"] == second["manifest_id"] and second["remaining"] == 0
    after = services.queue_list(offline=True)
    assert [(r["track_id"], r["score"]) for r in before["items"]] == [
        (r["track_id"], r["score"]) for r in after["items"]
    ]
    third = services.genres_enrich(restart=True, limit=10)
    assert third["manifest_id"] != first["manifest_id"] and third["recordings"] == 3


def test_api_configuration_and_track_override_are_authenticated_and_local(setup):
    services, _, tid = setup
    with TestClient(create_app(services, token="secret")) as client:
        assert client.get("/api/genres").status_code == 401
        headers = {"Authorization": "Bearer secret"}
        response = client.patch(
            "/api/genres", headers=headers, json={"resource": "bucket", "values": {"name": "Dance"}}
        )
        assert response.status_code == 200
        bid = response.json()["buckets"][0]["id"]
        assert (
            client.patch(
                f"/api/tracks/{tid}/genre", headers=headers, json={"bucket_id": bid}
            ).json()["primary_genre"]["label"]
            == "Dance"
        )


def test_batched_decisions_keeps_explicit_shared_cache_and_validates_complete_answers(db):
    payloads = []

    def api(request):
        payload = json.loads(request.content)
        payloads.append(payload)
        answers = [
            {
                "type": "choice",
                "name": q["name"],
                "choice": "1",
                "confidence": 0.9,
                "probabilities": [
                    {"value": "1", "probability": 0.8},
                    {"value": "2", "probability": 0.2},
                ],
            }
            for q in payload["questions"]
        ]
        return httpx.Response(200, json={"answers": answers, "usage": {"input_tokens": 100}})

    services = type("S", (), {"db": db, "judge_backend": lambda self: judge(db, api).backend})()
    from crate_digger.judging.questions import ChoiceQuestion

    model = GenreModel(services, 1)
    questions = [
        ChoiceQuestion(str(i), "Evidence", (("1", "Dance"), ("2", "House"))) for i in range(2)
    ]
    answers = model.answers("Shared vocabulary", questions)
    assert len(answers) == 1 and model.remaining == 0
    assert payloads[0]["prompt_cache_options"] == {"mode": "explicit", "ttl": "30m"}
    assert model.answers("Shared vocabulary", questions) == answers
    assert len(payloads) == 1


def test_personal_grouping_is_local_without_claiming_synonymy(setup):
    services, _, tid = setup
    house = bucket(services, "House")
    with services.db.connect() as conn:
        cid = services.db.genres.concept(conn, "French House")
    services.genres_set("group", {"concept_id": cid, "bucket_id": house})
    observe(services, tid, names=("French House",), priority=0)
    assert services.genres_recompute()["resolved"] == 1
    with services.db.read() as conn:
        assignment = services.db.genres.assignment(conn, [tid])
        assert assignment["basis"] == "owner_grouping" and assignment["label"] == "House"
        assert conn.execute("SELECT count(*) FROM genre_aliases").fetchone()[0] == 0


def test_manifest_advances_past_deferred_recordings_and_does_not_complete_them(setup, monkeypatch):
    services, store, tid = setup
    bucket(services, "Dance")
    second = track_id(services.db, "Other - Another")
    observe(services, tid)
    observe(services, second)
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations")
    store.config.lookup_budget = 1
    first = services.genres_enrich(limit=2, force=True)
    assert first["remaining"] == 1, json.dumps(first)
    with services.db.read() as conn:
        assert (
            conn.execute("SELECT count(*) FROM genre_backfill_items WHERE state='done'").fetchone()[
                0
            ]
            == 1
        )
    second_result = services.genres_enrich(limit=2)
    assert second_result["manifest_id"] == first["manifest_id"] and second_result["remaining"] == 0


def test_bootstrap_aliases_in_the_same_batch_do_not_become_distinct_buckets(setup, monkeypatch):
    services, _, tid = setup
    services.genres_set("policy", {"minimum_recordings": 1, "minimum_artists": 1})
    observe(services, tid, names=("UKG", "UK Garage"))

    class AliasModel(Model):
        def choose_many(self, text, questions):
            answers = {}
            for q in questions:
                choice = (
                    next((value for value, name in q.choices if name == "UK Garage"), "style")
                    if q.instructions.endswith("UKG")
                    else "style"
                )
                answers[q.name] = ChoiceAnswer(
                    choice, {value: float(value == choice) for value, _ in q.choices}, 0.95
                )
            return answers, 100

    monkeypatch.setattr(services, "judge_backend", lambda: AliasModel())
    result = categorise(services, [tid])
    assert result["vocabulary"] == {"admitted": 1, "aliases": 1}
    assert [b["name"] for b in services.genres_list()["buckets"]] == ["UK Garage"]


def test_source_only_alias_cannot_reenter_and_removed_parent_stays_removed(setup):
    services, _, tid = setup
    bucket(services, "House")
    data = services.genres_list()
    cid = data["concepts"][0]["id"]
    services.genres_set("exclusion", {"name": "Broad term"})
    with pytest.raises(ValueError, match="source-only"):
        services.genres_set("alias", {"name": "Broad term", "concept_id": cid})
    services.genres_set("alias", {"name": "House music", "concept_id": cid})
    with pytest.raises(ValueError, match="Retire"):
        services.genres_set("exclusion", {"name": "House music"})
    with services.db.connect() as conn:
        track = services.db.tracks.get(conn, tid)
        services.db.links.set(
            conn,
            tid,
            "store",
            "42",
            "https://test.example/42",
            100,
            {
                "method": "reference",
                "target": {"artist": track["artist"], "title": track["title"]},
                "candidate": {"external_id": "42"},
            },
        )
        terms = [{"name": "Child style", "parent": "House", "specific": True}]
        services.db.genres.observe(conn, tid, "store", "42", terms, 100)
    parent = services.genres_list()["parents"][0]
    services.genres_remove("parent", parent)
    with services.db.connect() as conn:
        services.db.genres.observe(conn, tid, "store", "42", terms, 100)
    assert services.genres_list()["parents"] == []


def test_metadata_failure_stays_pending_across_retry_cooldown(setup):
    services, store, tid = setup
    bucket(services, "Dance")
    observe(services, tid)
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations")
    store.result = TimeoutError("offline")
    first = services.genres_enrich(track_ids=[tid])
    assert first["providers"]["store"]["genres"]["failed"] == 1
    calls = len(store.calls)
    second = services.genres_enrich(track_ids=[tid])
    assert second["providers"]["store"]["genres"]["deferred"] == 1
    assert len(store.calls) == calls


def test_empty_provider_genres_are_retried_after_the_miss_cooldown(setup):
    services, store, tid = setup
    observe(services, tid)
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations")
    store.result = []
    assert collect(services, store, [tid], LookupBudget(2))["missed"] == 1
    assert collect(services, store, [tid], LookupBudget(2))["skipped"] == 1
    assert len(store.calls) == 1
    with services.db.connect() as conn:
        conn.execute("UPDATE genre_attempts SET checked_at='2000-01-01T00:00:00+00:00'")
    store.result = [GenreTerm("House")]
    assert collect(services, store, [tid], LookupBudget(2))["matched"] == 1
    assert len(store.calls) == 2


def test_bucket_rename_changes_personal_label_without_inventing_musical_alias(setup):
    services, _, tid = setup
    bid = bucket(services, "House")
    observe(services, tid, names=("House",))
    services.genres_set("bucket", {"id": bid, "name": "My house bucket"})
    data = services.genres_list()
    assert data["aliases"] == []
    assert detail(services, tid)["label"] == "My house bucket"


def threshold_library(tmp_path, monkeypatch):
    from conftest import FakeApi

    services = Services(
        AppConfig.model_validate({"database": {"path": str(tmp_path / "threshold.db")}})
    )
    store = Store()
    monkeypatch.setattr(services, "providers", lambda *args: [store])
    add_set(
        services.db,
        "threshold",
        ["DJ"],
        ["Positive - Yes", "Negative - No", "Neutral - Zero", "Pending - Unassessed"],
    )
    ids = {
        r["artist"]: r["id"]
        for r in services.ranker(services.judge(offline=True)).corpus.tracks.values()
    }
    with services.db.connect() as conn:
        services.db.settings.set_taste(conn, "judge_enabled", True)
    for artist, probability in [("Positive", 0.9), ("Negative", 0.1), ("Neutral", 0.5)]:
        services.ranker(judge(services.db, FakeApi(probability=probability))).judgements(
            [ids[artist]]
        )
    bucket(services, "Dance")
    for tid in ids.values():
        observe(services, tid)
    return services, store, ids


def test_genre_provider_and_model_work_skip_nonrecommended_and_unassessed_tracks(
    tmp_path, monkeypatch
):
    from crate_digger.genres.selection import recommended_ids

    services, store, ids = threshold_library(tmp_path, monkeypatch)
    assert recommended_ids(services, list(ids.values())) == [ids["Positive"]]
    assert services.tracks_show(ids["Neutral"])["recommendation_score"] == 0
    counts = collect(services, store, list(ids.values()), LookupBudget(10), force=True)
    assert store.calls == [str(ids["Positive"])]
    assert counts["skipped_below_threshold"] == 3
    store.calls.clear()
    blocked = [ids[a] for a in ("Negative", "Neutral", "Pending")]
    monkeypatch.setattr(
        "crate_digger.genres.enrichment.GenreModel",
        lambda *args: pytest.fail("No genre model work below the recommendation gate"),
    )
    assert categorise(services, blocked)["skipped_below_threshold"] == 3
    result = services.genres_enrich(track_ids=blocked, force=True)
    assert result["recordings"] == 0 and result["skipped_below_threshold"] == 3
    assert store.calls == [] and result["providers"] == {}


def test_backfill_is_recommendations_only_and_rechecks_a_frozen_scopes_gate(tmp_path, monkeypatch):
    from conftest import FakeApi

    from crate_digger.genres.enrichment import manifest

    services, store, ids = threshold_library(tmp_path, monkeypatch)
    add_set(services.db, "more", ["DJ"], ["Second - Also Yes"])
    second = track_id(services.db, "Second - Also Yes")
    services.ranker(judge(services.db, FakeApi())).judgements([second])
    observe(services, second)
    manifest_id = manifest(services)
    with services.db.read() as conn:
        rows = [
            r[0]
            for r in conn.execute(
                "SELECT track_id FROM genre_backfill_items WHERE manifest_id=?", (manifest_id,)
            )
        ]
    assert set(rows) == {ids["Positive"], second}
    services.tracks_review(second, "down")
    result = services.genres_enrich(force=True)
    assert store.calls == [str(ids["Positive"])]
    assert result["skipped_below_threshold"] == 1 and result["remaining"] == 0
    with services.db.read() as conn:
        assert (
            conn.execute(
                "SELECT state FROM genre_backfill_items WHERE manifest_id=? AND track_id=?",
                (manifest_id, second),
            ).fetchone()[0]
            == "below_threshold"
        )


@pytest.mark.parametrize("verdict", ["up", "down", "dismiss"])
def test_visible_untagged_reviews_allow_provider_and_model_work(tmp_path, monkeypatch, verdict):
    services, store, ids = threshold_library(tmp_path, monkeypatch)
    tid = ids["Positive"]
    bucket(services, "House")
    services.tracks_review(tid, verdict)
    backend = Model()
    # Broad single-provider evidence needs inference, even after a successful lookup.
    store.result = [GenreTerm("Broad label")]
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations WHERE track_id=?", (tid,))
        conn.execute("DELETE FROM genre_assignments WHERE track_id=?", (tid,))
    assert services.genres_enrich(track_ids=[tid])["recordings"] == 0
    assert not store.calls and not backend.calls
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    result = services.genres_enrich(track_ids=[tid], visible=True)
    assert result["assigned"] == 1
    assert store.calls == [str(tid)] and len(backend.calls) == 1
    assert result["items"][0]["primary_genre"]["label"] == "Dance"
    with services.db.read() as conn:
        assert (
            conn.execute("SELECT verdict FROM reviews WHERE track_id=?", (tid,)).fetchone()[0]
            == verdict
        )
    repeated = services.genres_enrich(track_ids=[tid], visible=True)
    assert repeated["recordings"] == 0
    assert repeated["items"][0]["primary_genre"]["label"] == "Dance"
    assert store.calls == [str(tid)] and len(backend.calls) == 1


def test_visible_genres_keep_confidence_retry_and_recording_deduplication(tmp_path, monkeypatch):
    services, store, ids = threshold_library(tmp_path, monkeypatch)
    tid = ids["Positive"]
    bucket(services, "House")
    services.tracks_review(tid, "down")
    backend = Model()
    backend.confidence = 0.09
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    with services.db.connect() as conn:
        duplicate = legacy_track(conn, "Positive", "Yes (Original Mix)")
        conn.execute("DELETE FROM genre_observations WHERE track_id=?", (tid,))
        conn.execute("DELETE FROM genre_assignments WHERE track_id=?", (tid,))
    store.result = [GenreTerm("Broad label")]
    first = services.genres_enrich(track_ids=[tid, duplicate], visible=True)
    assert first["recordings"] == 1 and first["withheld"] == 1
    assert {item["track_id"] for item in first["items"]} == {tid, duplicate}
    assert all(item["primary_genre"] is None for item in first["items"])
    second = services.genres_enrich(track_ids=[duplicate], visible=True)
    assert second["withheld"] == 1
    assert store.calls == [str(tid)] and len(backend.calls) == 1
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_backfills").fetchone()[0] == 0


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"track_ids": []},
        {"track_ids": [1], "force": True},
        {"track_ids": [1], "restart": True},
        {"track_ids": list(range(1, 52))},
    ],
)
def test_visible_genre_requests_require_small_explicit_scopes(setup, params):
    services, _, _ = setup
    with pytest.raises(ValueError, match="1–50"):
        services.genres_enrich(**params, visible=True)


def test_shared_provider_enrichment_does_not_fetch_or_infer_genres_below_threshold(
    tmp_path, monkeypatch
):
    from crate_digger.providers import artwork

    services, store, ids = threshold_library(tmp_path, monkeypatch)
    with services.db.connect() as conn:
        conn.execute("DELETE FROM genre_observations")
    report = artwork.enrich(services, list(ids.values()), categorise_genres=True)
    assert store.calls == [str(ids["Positive"])]
    assert report["providers"]["store"]["genres"]["skipped_below_threshold"] == 3
    assert report["genres"]["recordings"] == 1
    with services.db.read() as conn:
        assert [r[0] for r in conn.execute("SELECT track_id FROM genre_assignments")] == [
            ids["Positive"]
        ]


def test_named_variant_reuses_alias_identity_and_remains_local(setup):
    services, store, tid = setup
    dance = bucket(services, "Dance")
    house = bucket(services, "House")
    services.genres_set("group", {"name": "Dance music", "bucket_id": dance})
    data = services.genres_list()
    concept = next(c for c in data["concepts"] if c["name"] == "Dance music")
    services.genres_set("alias", {"name": "Dance tunes", "concept_id": concept["id"]})
    services.genres_set("group", {"name": "Dance tunes", "bucket_id": house})
    data = services.genres_list()
    assert next(c for c in data["concepts"] if c["id"] == concept["id"])["bucket_id"] == house
    assert not any(c["name"] == "Dance tunes" for c in data["concepts"])
    observe(services, tid, names=("Dance tunes",))
    services.genres_recompute()
    assert detail(services, tid)["label"] == "House"
    assert store.calls == []
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0


def test_rename_accepts_new_name_and_keeps_old_name_as_variant(setup):
    services, store, tid = setup
    bid = bucket(services, "Dance")
    services.genres_set("bucket", {"id": bid, "name": "Dancefloor"})
    data = services.genres_list()
    assert {c["name"] for c in data["concepts"] if c["bucket_id"] == bid} == {"Dance", "Dancefloor"}
    for name in ("Dance", "Dancefloor"):
        observe(services, tid, names=(name,))
        services.genres_recompute()
        assert detail(services, tid)["label"] == "Dancefloor"
    assert not store.calls
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0


def test_genre_descriptions_are_not_accepted_or_sent_to_the_model(setup, monkeypatch):
    services, _, tid = setup
    bid = bucket(services, "Dance")
    bucket(services, "House")
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        services.genres_set("bucket", {"id": bid, "definition": "Custom description"})
    assert all("definition" not in b for b in services.genres_list()["buckets"])
    backend = Model()
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    categorise(services, [tid])
    assert len(backend.calls) == 1
    assert '"definition"' not in backend.calls[0][0]


def test_genre_interpretation_preferences_are_rejected_and_absent_from_requests(setup, monkeypatch):
    services, _, tid = setup
    bucket(services, "Dance")
    bucket(services, "House")
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        services.genres_set("policy", {"instructions": "Custom interpretation"})
    assert "instructions" not in services.genres_list()["policy"]
    backend = Model()
    monkeypatch.setattr(services, "judge_backend", lambda: backend)
    categorise(services, [tid])
    assert len(backend.calls) == 1
    assert "Owner policy" not in backend.calls[0][0]
    assert "Custom interpretation" not in backend.calls[0][0]


def test_adding_approved_genre_as_variant_merges_once_and_prevents_competing_restore(setup):
    services, store, tid = setup
    source, target = bucket(services, "Breaks"), bucket(services, "Breakbeat")
    services.genres_set("group", {"name": "Nu Breaks", "bucket_id": source})
    data = services.genres_list()
    source_concept = next(c["id"] for c in data["concepts"] if c["name"] == "Breaks")
    target_concept = next(c["id"] for c in data["concepts"] if c["name"] == "Breakbeat")
    with pytest.raises(ValueError, match="approved genre"):
        services.genres_set("alias", {"name": "Breaks", "concept_id": target_concept})
    services.genres_set("alias", {"name": "Broken beats", "concept_id": source_concept})
    services.tracks_genre(tid, source)
    with pytest.raises(ValueError, match="already resolves to Breaks"):
        services.genres_set("group", {"name": "Broken beats", "bucket_id": target})
    assert detail(services, tid)["label"] == "Breaks"
    services.genres_set("group", {"name": "Breaks", "bucket_id": target})
    data = services.genres_list()
    assert next(b for b in data["buckets"] if b["id"] == source)["state"] == "retired"
    assert {c["bucket_id"] for c in data["concepts"] if c["name"] in {"Breaks", "Nu Breaks"}} == {
        target
    }
    assert detail(services, tid)["label"] == "Breakbeat"
    with services.db.read() as conn:
        assert (
            conn.execute(
                "SELECT bucket_id FROM genre_overrides WHERE track_id=?", (tid,)
            ).fetchone()[0]
            == target
        )
        assert services.db.genres.lookup(conn)[("broken beats", "")] == source_concept
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0
    for values in ({"id": source, "state": "active"}, {"name": "Breaks"}):
        with pytest.raises(ValueError, match="Breaks already resolves to Breakbeat"):
            services.genres_set("bucket", values)
    with pytest.raises(ValueError, match="Broken beats already resolves to Breakbeat"):
        services.genres_set("bucket", {"name": "Broken beats"})
    assert store.calls == []


def test_adding_removed_unmapped_genre_reuses_its_id_and_preserves_kind(setup):
    services, _, _ = setup
    services.genres_set("bucket", {"name": "Tools", "kind": "organisational"})
    data = services.genres_list()
    bid = data["buckets"][0]["id"]
    cid = data["concepts"][0]["id"]
    services.genres_remove("bucket", {"id": bid})
    services.genres_remove("group", {"concept_id": cid})
    services.genres_set("bucket", {"name": "Tools"})
    data = services.genres_list()
    assert len(data["buckets"]) == 1
    assert data["buckets"][0]["id"] == bid
    assert data["buckets"][0]["state"] == "active"
    assert data["buckets"][0]["kind"] == "organisational"
    assert data["concepts"][0]["bucket_id"] == bid
