from __future__ import annotations

from contextlib import contextmanager

from conftest import own

from crate_digger.config import AppConfig, Tracklists1001Config
from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet, SetTrack
from crate_digger.extractors import tracklists_1001
from crate_digger.extractors.tracklists_1001 import OneThousandOneTracklistsExtractor
from crate_digger.harvest import (
    HarvestResult,
    harvest,
    import_set,
    parse_pasted_tracklist,
)


class FakeSource:
    name = "1001tracklists"

    def __init__(self, result: HarvestResult):
        self.result = result
        self.calls: list[list[str]] = []

    def harvest(self, anchors, known_urls, progress=None) -> HarvestResult:
        self.calls.append(anchors)
        return self.result

    def fetch(self, url: str) -> ScrapedSet:
        raise NotImplementedError


def scraped(url: str = "https://www.1001tracklists.com/tracklist/x/a.html") -> ScrapedSet:
    return ScrapedSet(
        source="1001tracklists",
        url=url,
        title="DJ One @ Club, City 2026-10-01",
        tracks=[SetTrack("Owned", "Tune"), SetTrack("New", "Tune", "12:00"), SetTrack("ID", "ID")],
    )


def test_harvest_stores_whole_sets_with_owned_tracks_flagged(db: Database) -> None:
    own(db, "Owned - Tune")
    source = FakeSource(
        HarvestResult(sets=[scraped()], checks=[{"artist": "Owned", "outcome": "productive"}])
    )

    result = harvest(AppConfig(), db, source)

    assert source.calls == [["Owned"]]
    assert result["status"] == "done" and result["tracks"] == 2
    assert result["unidentified_tracks"] == 1
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT t.artist, t.owned, st.cue FROM set_tracks st JOIN tracks t ON t.id = st.track_id "
            "ORDER BY st.position"
        ).fetchall()
        person = db.people.find(conn, "Owned")
    assert [tuple(row) for row in rows] == [("Owned", 1, None), ("New", 0, "12:00")]
    assert person["anchor_outcome"] == "productive"


def test_blocked_harvest_backs_off(db: Database) -> None:
    own(db, "Owned - Tune")
    source = FakeSource(HarvestResult(blocked=True, reason="challenge page"))

    first = harvest(AppConfig(), db, source, anchors=["Owned"])
    second = harvest(AppConfig(), db, source, anchors=["Owned"])

    assert first["status"] == "blocked"
    assert second["status"] == "blocked" and "backing off" in second["reason"]
    assert len(source.calls) == 1


def test_pasted_tracklist_import(db: Database) -> None:
    text = "01. Artist A - First\n[12:30] Artist B - Second (Remix)\nw/ something\nID - ID\n"
    assert [t.artist for t in parse_pasted_tracklist(text)] == ["Artist A", "Artist B", "ID"]

    result = import_set(db, text=text, title="Me @ Home")
    again = import_set(db, text=text, title="Me @ Home")

    assert result["tracks"] == 2 and result["set_id"] == again["set_id"]


def test_challenge_page_ends_extraction_as_blocked_without_waiting(monkeypatch) -> None:
    class Page:
        url = "https://www.1001tracklists.com/"

        def goto(self, *args, **kwargs) -> None: ...
        def is_closed(self) -> bool:
            return False

        def content(self) -> str:
            return '<iframe src="https://challenges.cloudflare.com/turnstile"></iframe>'

        def title(self) -> str:
            return "Just a moment..."

        def set_default_timeout(self, timeout) -> None: ...

    class Browser:
        def new_page(self) -> Page:
            return Page()

        def close(self) -> None: ...

    @contextmanager
    def fake_playwright():
        yield None

    def no_input(*args):
        raise AssertionError("must not wait for input")

    monkeypatch.setattr(tracklists_1001, "sync_playwright", fake_playwright)
    monkeypatch.setattr(tracklists_1001.Stealth, "apply_stealth_sync", lambda self, page: None)
    monkeypatch.setattr(
        OneThousandOneTracklistsExtractor, "_launch_browser", lambda self, pw: Browser()
    )
    monkeypatch.setattr("builtins.input", no_input)
    config = Tracklists1001Config(save_debug_artifacts=False, delay_between_artists_seconds=0)

    result = OneThousandOneTracklistsExtractor(config, ["Anchor"]).extract_with_stats()

    assert result.stats.blocked and result.stats.aborted
    assert [check["outcome"] for check in result.stats.artist_checks] == ["blocked"]
