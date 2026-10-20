from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from crate_digger.db import Database
from crate_digger.integrations.openai_decisions.plugin import OpenAIDecisions, OpenAIDecisionsConfig
from crate_digger.judging.judge import Judge
from crate_digger.models.tracklist import Tracklist, TracklistEntry, TrackRef
from crate_digger.text.set_titles import event_from_title, first_date


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "crate_digger.db")
    database.migrate()
    return database


def tracklist(
    url: str,
    djs: list[str],
    tracks: list[str],
    title: str | None = None,
    source: str = "1001tracklists",
    plays: dict[str, int] | None = None,
) -> Tracklist:
    """A tracklist from 'Artist - Title' strings, dated and placed from its title."""
    title = title or f"{' & '.join(djs)} @ Test Venue 2026-10-01"
    return Tracklist(
        source=source,
        url=url,
        title=title,
        entries=[
            TracklistEntry(
                position,
                TrackRef(*track.split(" - ", 1)),
                signals={"plays": (plays or {}).get(track)},
            )
            for position, track in enumerate(tracks, start=1)
        ],
        curators=djs,
        event=event_from_title(title),
        recorded_at=first_date(title),
    )


def add_set(
    db: Database,
    url: str,
    djs: list[str],
    tracks: list[str],
    title: str | None = None,
    source: str = "1001tracklists",
    plays: dict[str, int] | None = None,
) -> int:
    """Store a set from 'Artist - Title' strings."""
    with db.connect() as conn:
        return db.tracklists.save(conn, tracklist(url, djs, tracks, title, source, plays))


def own(db: Database, *tracks: str) -> None:
    with db.connect() as conn:
        for track in tracks:
            artist, title = track.split(" - ", 1)
            db.tracks.upsert(conn, artist, title, owned=True, date_added="2026-09-01")


def track_id(db: Database, track: str) -> int:
    with db.connect() as conn:
        row = db.tracks.find(conn, *track.split(" - ", 1))
    assert row is not None
    return int(row["id"])


def review(db: Database, track: str, verdict: str) -> None:
    with db.connect() as conn:
        db.reviews.set(conn, track_id(db, track), verdict)


class FakeApi:
    """Mock Decisions endpoint returning fixed values and recording requests."""

    def __init__(
        self, fit: float = 3.0, status: int = 200, refuse: bool = False, fail_first: int = 0
    ):
        self.fit, self.status, self.refuse, self.fail_first = fit, status, refuse, fail_first
        self.requests: list[dict] = []
        self.headers: list[httpx.Headers] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body | {"path": request.url.path})
        self.headers.append(request.headers)
        if len(self.requests) <= self.fail_first:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": "slow down"})
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "boom"})
        answers = []
        for question in body["questions"]:
            if self.refuse:
                answers.append({"type": "refusal", "name": question["name"]})
            elif question["type"] == "score":
                answers.append({"type": "score", "name": question["name"], "score": self.fit})
            else:
                answers.append({"type": "predicate", "name": question["name"], "probability": 0.9})
        return httpx.Response(200, json={"answers": answers, "usage": {"input_tokens": 100}})


@pytest.fixture(autouse=True)
def api_key(monkeypatch, tmp_path: Path) -> None:
    # A real key in the developer's shell or .local/secrets must never reach tests.
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CRATE_DIGGER_TEST_KEY", "test-key")


def judge(db: Database, api: FakeApi, retries: int = 0, **kwargs) -> Judge:
    config = OpenAIDecisionsConfig.model_validate(
        {"api_key": {"env": "CRATE_DIGGER_TEST_KEY"}, "max_retries": retries}
    )
    return Judge(db, OpenAIDecisions(config, httpx.MockTransport(api)), **kwargs)


def enable(db: Database) -> None:
    with db.connect() as conn:
        db.settings.set_taste(conn, "judge_enabled", True)


def cache_assessments(services) -> None:
    """Give listening fixtures valid exact-input answers without touching a real API."""
    enable(services.db)
    ranker = services.ranker(judge(services.db, FakeApi()))
    ranker.judgements(list(ranker.corpus.candidates()))


def legacy_track(conn, artist: str, title: str, **metadata) -> int:
    """Seed an old schema without calling repositories that require the latest migration."""
    from crate_digger.text.normalise import canonical_key

    values = dict(
        artist=artist,
        title=title,
        canonical_key=" | ".join(canonical_key(artist, title)),
        created_at="2026-10-01",
        updated_at="2026-10-01",
        **metadata,
    )
    return conn.execute(
        f"INSERT INTO tracks ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
        tuple(values.values()),
    ).lastrowid
