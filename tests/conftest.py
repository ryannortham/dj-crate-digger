from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from crate_digger.app.config import DecisionsConfig
from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet, SetTrack
from crate_digger.integrations.openai_decisions.client import DecisionsClient
from crate_digger.judging.judge import Judge


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "crate_digger.db")
    database.migrate()
    return database


def add_set(
    db: Database, url: str, djs: list[str], tracks: list[str], title: str | None = None
) -> int:
    """Store a set from 'Artist - Title' strings."""
    with db.connect() as conn:
        return db.sets.save(
            conn,
            ScrapedSet(
                source="1001tracklists",
                url=url,
                title=title or f"{' & '.join(djs)} @ Test Venue 2026-10-01",
                tracks=[SetTrack(*track.split(" - ", 1)) for track in tracks],
                djs=djs,
            ),
        )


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
        self, fit: float = 2.0, status: int = 200, refuse: bool = False, fail_first: int = 0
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
    monkeypatch.delenv("CRATE_DIGGER_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CRATE_DIGGER_TEST_KEY", "test-key")


def judge(db: Database, api: FakeApi, retries: int = 0, **kwargs) -> Judge:
    config = DecisionsConfig.model_validate(
        {"api_key": {"env": "CRATE_DIGGER_TEST_KEY"}, "max_retries": retries}
    )
    return Judge(db, DecisionsClient(config, httpx.MockTransport(api)), **kwargs)


def enable(db: Database) -> None:
    with db.connect() as conn:
        db.settings.set_taste(conn, "decisions_enabled", True)
