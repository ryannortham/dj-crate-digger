from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from audio_helpers import browser_audio

from crate_digger.db import Database
from crate_digger.integrations.openai_decisions.plugin import OpenAIDecisions, OpenAIDecisionsConfig
from crate_digger.judging.judge import Judge
from crate_digger.models.tracklist import Tracklist, TracklistEntry, TrackRef
from crate_digger.text.set_titles import event_from_title, first_date


@pytest.fixture(scope="session")
def web_playwright():
    from playwright.sync_api import sync_playwright

    with browser_audio(), sync_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
def chromium(web_playwright):
    """Share the browser process; each test still gets fresh contexts and storage."""
    from playwright.sync_api import Error

    try:
        browser = web_playwright.chromium.launch()
    except Error as error:
        if os.environ.get("CRATE_DIGGER_REQUIRE_BROWSERS") == "1":
            pytest.fail(f"Chromium is required for this check. Run `make init`: {error}")
        pytest.skip(f"Chromium is unavailable: {error}")
    yield browser
    browser.close()


@pytest.fixture
def web_browser(chromium):
    yield chromium
    # Includes mobile contexts and popups created by review-control helpers.
    for context in chromium.contexts:
        context.close()


@pytest.fixture(scope="module")
def media_firefox(web_playwright):
    browser = web_playwright.firefox.launch(firefox_user_prefs={"media.autoplay.default": 0})
    yield browser
    browser.close()


@pytest.fixture(params=["chromium", "firefox"])
def media_page(request):
    browser = request.getfixturevalue(
        "chromium" if request.param == "chromium" else "media_firefox"
    )
    page = reduced_motion_page(browser)
    try:
        yield page
    finally:
        page.context.close()


@pytest.fixture
def browser_page(web_browser):
    return reduced_motion_page(web_browser)


def reduced_motion_page(browser):
    page = browser.new_page()
    page.set_default_timeout(5000)
    page.emulate_media(reduced_motion="reduce")
    return page


@pytest.fixture
def rekordbox_database(tmp_path, monkeypatch):
    """A copied database with native content rows; no real rekordbox files are opened."""
    from crate_digger.integrations.rekordbox.plugin import RekordboxConfig

    source = tmp_path / "rekordbox"
    source.mkdir()
    (source / "master.db").write_bytes(b"fixture database")
    config = RekordboxConfig(db_dir=source, copy_dir=tmp_path / "copies")
    contents = [
        SimpleNamespace(
            ID=index,
            ArtistName=artist,
            Title=title,
            GenreName=genre,
            BPM=bpm,
            StockDate=added,
            DJPlayCount=plays,
            Rating=rating,
            FolderPath=f"/Music/{artist}/{title}.m4a",
            KeyName=key,
            ReleaseYear=year,
        )
        for index, (artist, title, genre, bpm, added, plays, rating, key, year) in enumerate(
            [
                ("Sammy Virji", "Late Tune", "UKG", 13200, "2024-11-30", 9, 0, "8A", 2024),
                (
                    "Anti Up, Chris Lake",
                    "Do You Know",
                    "Tech House",
                    12800,
                    "2024-11-30",
                    6,
                    5,
                    "7A",
                    2024,
                ),
                (
                    "Chase & Status",
                    "Baddadan",
                    "Drum & Bass",
                    17400,
                    "2024-10-06",
                    4,
                    0,
                    "4A",
                    2023,
                ),
                ("Gorgon City", "Older Tune", "House", 12400, "2024-10-06", 11, 0, "6A", 2023),
            ],
            start=1,
        )
    ]
    opened, closed = [], []
    history = [
        {
            "ID": "play-1",
            "HistoryID": "session-1",
            "ContentID": "1",
            "TrackNo": 1,
            "DateCreated": "2026-10-01",
            "Name": "HISTORY 2026-10-01",
        }
    ]

    class DatabaseDouble:
        def __init__(self, *, path, db_dir):
            self.path = Path(path)
            assert self.path.parent == config.copy_dir
            assert Path(db_dir) == config.copy_dir
            assert self.path.read_bytes() == b"fixture database"
            opened.append(self.path)
            self.session = self

        def execute(self, query):
            return SimpleNamespace(scalar=lambda: "ok", mappings=lambda: history)

        def get_content(self):
            return contents

        def close(self):
            closed.append(self.path)

    monkeypatch.setitem(
        sys.modules, "pyrekordbox", SimpleNamespace(Rekordbox6Database=DatabaseDouble)
    )
    return SimpleNamespace(config=config, contents=contents, opened=opened, closed=closed)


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
        self,
        fit: float = 3.0,
        status: int = 200,
        refuse: bool = False,
        fail_first: int = 0,
        probability: float = 0.9,
    ):
        self.fit, self.status, self.refuse, self.fail_first = fit, status, refuse, fail_first
        self.probability = probability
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
                answers.append(
                    {"type": "predicate", "name": question["name"], "probability": self.probability}
                )
        return httpx.Response(200, json={"answers": answers, "usage": {"input_tokens": 100}})


@pytest.fixture(autouse=True)
def api_key(monkeypatch, tmp_path: Path) -> None:
    # A real key in the developer's shell or .local/secrets must never reach tests.
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_TOKEN", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_CONFIG", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_DATA_DIR", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_CONFIG_TEMPLATE", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_BEATPORT_USERNAME", raising=False)
    monkeypatch.delenv("CRATE_DIGGER_BEATPORT_PASSWORD", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CRATE_DIGGER_TEST_KEY", "test-key")


def judge(db: Database, api: FakeApi, retries: int = 0, **kwargs) -> Judge:
    config = OpenAIDecisionsConfig.model_validate(
        {
            "api_key": {"env": "CRATE_DIGGER_TEST_KEY"},
            "max_retries": retries,
            "request_spacing_seconds": 0,
        }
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
    # Any non-JSON legacy key forces production to derive identity from the raw recording.
    values = dict(
        artist=artist,
        title=title,
        canonical_key=f"legacy:{artist}:{title}",
        created_at="2026-10-01",
        updated_at="2026-10-01",
        **metadata,
    )
    return conn.execute(
        f"INSERT INTO tracks ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
        tuple(values.values()),
    ).lastrowid


def choose_setting(page, label, choice):
    page.get_by_role("radiogroup", name=label, exact=True).get_by_role(
        "radio", name=choice, exact=True
    ).click()


@pytest.fixture(autouse=True)
def no_portrait_network(monkeypatch):
    def unavailable(url):
        raise ValueError("Portrait downloads are disabled in tests")

    monkeypatch.setattr("crate_digger.providers.portrait_crops.fetch", unavailable)
