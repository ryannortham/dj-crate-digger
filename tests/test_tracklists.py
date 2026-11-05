from __future__ import annotations

from pathlib import Path

import pytest
from conftest import own, tracklist

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import Database
from crate_digger.discovery.fetch import fetch
from crate_digger.discovery.manual import add, parse_pasted_tracklist
from crate_digger.discovery.source import (
    Feed,
    FetchConfig,
    SearchResult,
    SourceBlocked,
    TracklistSource,
)
from crate_digger.integrations import REGISTRY
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001
from crate_digger.models.tracklist import Tracklist

TL_URL = "https://www.1001tracklists.com/tracklist/x/a.html"


class Stub:
    """Canned search results and fetched pages per source, with the calls made."""

    def __init__(self) -> None:
        self.results: dict[str, SearchResult] = {}
        self.pages: dict[str, Tracklist] = {}
        self.calls: list[tuple[str, list[str]]] = []

    def search(self, source: TracklistSource, people: list[str]) -> SearchResult:
        self.calls.append((source.name, people))
        return self.results.get(source.name, SearchResult())

    def fetch(self, source: TracklistSource, url: str) -> Tracklist:
        self.calls.append((source.name, [url]))
        return self.pages[url]


class Crates(TracklistSource):
    """A second set source registered only in tests."""

    name = "crates"
    label = "crate charts"
    capabilities = ("people", "url")
    url_patterns = (r"https://crates\.test/",)
    stub: Stub

    def search(self, people, known_urls, stop_after, progress=None) -> SearchResult:
        return self.stub.search(self, people)

    def fetch(self, url: str) -> Tracklist:
        return self.stub.fetch(self, url)


@pytest.fixture
def stub(monkeypatch) -> Stub:
    stub = Stub()
    monkeypatch.setitem(REGISTRY.plugins, ("source", "crates"), Crates)
    monkeypatch.setattr(Crates, "stub", stub, raising=False)
    monkeypatch.setattr(
        Tracklists1001, "search", lambda self, people, *args, **kw: stub.search(self, people)
    )
    monkeypatch.setattr(Tracklists1001, "fetch", lambda self, url: stub.fetch(self, url))
    return stub


def services(tmp_path: Path, **sources: dict) -> Services:
    config = {"database": {"path": str(tmp_path / "db.sqlite")}, "sources": sources}
    return Services(AppConfig.model_validate(config))


def found(source: str, url: str, track: str = "New - Tune") -> SearchResult:
    return SearchResult(
        tracklists=[tracklist(url, ["DJ One"], ["Owned - Tune", track], source=source)],
        checks=[{"artist": "Owned", "outcome": "productive"}],
    )


class OneSource(TracklistSource):
    name = "1001tracklists"
    label = "1001tracklists"
    capabilities = ("people",)

    def __init__(self, result: SearchResult):
        super().__init__(None)
        self.result = result
        self.calls: list[list[str]] = []

    def search(self, people, known_urls, stop_after, progress=None) -> SearchResult:
        self.calls.append(people)
        return self.result


def test_fetch_stores_whole_sets_with_owned_tracks_flagged(db: Database) -> None:
    own(db, "Owned - Tune")
    source = OneSource(
        SearchResult(
            tracklists=[tracklist(TL_URL, ["DJ One"], ["Owned - Tune", "New - Tune", "ID - ID"])],
            checks=[{"artist": "Owned", "outcome": "productive"}],
        )
    )
    source.result.tracklists[0].entries[1].cue = "12:00"

    result = fetch(db, FetchConfig(), [source])["sources"]["1001tracklists"]

    assert source.calls == [["Owned"]]
    assert result["status"] == "done" and result["tracks"] == 2
    assert result["unidentified_tracks"] == 1
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT t.artist, t.owned, st.cue FROM tracklist_tracks st JOIN tracks t ON t.id = st.track_id "
            "ORDER BY st.position"
        ).fetchall()
        person = db.people.find(conn, "Owned")
        checks = db.people.search_target_checks(conn, "1001tracklists")
    assert [tuple(row) for row in rows] == [("Owned", 1, None), ("New", 0, "12:00")]
    assert checks[person["id"]]["outcome"] == "productive"


def test_blocked_fetch_can_retry_immediately(db: Database) -> None:
    own(db, "Owned - Tune")
    source = OneSource(SearchResult(blocked=True, reason="challenge page"))

    first = fetch(db, FetchConfig(), [source], artists=["Owned"])
    second = fetch(db, FetchConfig(), [source], artists=["Owned"])
    plan = fetch(db, FetchConfig(), [source], dry_run=True)["sources"]["1001tracklists"]

    assert first["status"] == "blocked"
    assert second["status"] == "blocked"
    assert second["sources"]["1001tracklists"]["reason"] == "challenge page"
    assert len(source.calls) == 2
    assert "blocked_until" not in plan
    assert [entry["name"] for entry in plan["plan"]] == ["Owned"]
    with db.read() as conn:
        assert db.settings.get(conn, "backoff:1001tracklists") is None


def test_dry_run_shows_the_plan_without_searching_or_storing(db: Database) -> None:
    own(db, "Owned - Tune")
    source = OneSource(SearchResult())

    plan = fetch(db, FetchConfig(), [source], dry_run=True)["sources"]["1001tracklists"]

    assert source.calls == []
    assert plan["plan"][0]["name"] == "Owned" and plan["plan"][0]["pool"] in ("yield", "explore")
    assert {"score", "collection", "collection_credit"} <= set(plan["plan"][0])
    assert not {"yield", "tracklists", "good_finds"} & set(plan["plan"][0])
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 0


def test_every_enabled_source_runs_in_one_fetch(tmp_path, stub) -> None:
    app = services(tmp_path)
    own(app.db, "Owned - Tune")
    stub.results = {
        "1001tracklists": found("1001tracklists", TL_URL),
        "crates": found("crates", "https://crates.test/chart/1", "Chart - Tune"),
    }

    result = app.tracklists_fetch()

    assert stub.calls == [("1001tracklists", ["Owned"]), ("crates", ["Owned"])]
    assert result["status"] == "done" and result["tracklists"] == 2
    assert {name: s["tracklists"] for name, s in result["sources"].items()} == {
        "1001tracklists": 1,
        "crates": 1,
    }
    assert [s["source"] for s in app.tracklists_list()] == ["crates", "1001tracklists"]


def test_a_disabled_source_is_not_searched(tmp_path, stub) -> None:
    app = services(tmp_path, **{"1001tracklists": {"enabled": False}})
    own(app.db, "Owned - Tune")

    result = app.tracklists_fetch()

    assert list(result["sources"]) == ["crates"] and stub.calls == [("crates", ["Owned"])]
    with pytest.raises(ValueError, match="'1001tracklists' is not enabled"):
        app.tracklists_fetch(source="1001tracklists")


def test_a_blocked_source_leaves_the_others_running(tmp_path, stub) -> None:
    app = services(tmp_path)
    own(app.db, "Owned - Tune")
    stub.results = {
        "1001tracklists": found("1001tracklists", TL_URL),
        "crates": SearchResult(blocked=True, reason="challenge page"),
    }

    first = app.tracklists_fetch()
    plans = app.tracklists_fetch(dry_run=True)["sources"]
    again = app.tracklists_fetch(source="crates")

    assert first["status"] == "blocked" and first["tracklists"] == 1
    assert first["sources"]["1001tracklists"]["status"] == "done"
    # Only the successful search records an individual search cooldown.
    assert "Owned" not in [entry["name"] for entry in plans["1001tracklists"]["plan"]]
    assert "Owned" in [entry["name"] for entry in plans["crates"]["plan"]]
    assert again["sources"]["crates"]["reason"] == "challenge page"
    assert len(stub.calls) == 3


def test_tracklists_add_routes_by_url(tmp_path, stub) -> None:
    app = services(tmp_path)
    chart = "https://crates.test/chart/1"
    stub.pages = {
        chart: tracklist(chart, ["Chart Author"], ["Chart - Tune"], source="crates"),
        TL_URL: tracklist(TL_URL, ["DJ One"], ["New - Tune"]),
    }

    added = app.tracklists_add(url=chart)
    app.tracklists_add(url=TL_URL)

    assert added["tracks"] == 1
    assert stub.calls == [("crates", [chart]), ("1001tracklists", [TL_URL])]
    with pytest.raises(ValueError, match="No enabled source reads .*1001tracklists, crate charts"):
        app.tracklists_add(url="https://elsewhere.test/set")


def test_pasted_tracklist_import(db: Database) -> None:
    text = "01. Artist A - First\n[12:30] Artist B - Second (Remix)\nw/ something\nID - ID\n"
    assert [t.artist for t in parse_pasted_tracklist(text)] == ["Artist A", "Artist B", "ID"]

    result = add(db, text=text, title="Me @ Home 2026-10-01")
    again = add(db, text=text, title="Me @ Home 2026-10-01")

    assert result["tracks"] == 2 and result["tracklist_id"] == again["tracklist_id"]
    with db.connect() as conn:
        row = conn.execute("SELECT source, event, recorded_at FROM tracklists").fetchone()
        djs = conn.execute(
            "SELECT p.name FROM tracklist_curators JOIN people p ON p.id = person_id"
        )
        assert tuple(row) == ("manual", "Home", "2026-10-01")
        assert [r["name"] for r in djs] == ["Me"]


class Charts(TracklistSource):
    """A feeds-only source registered only in tests: genre charts, never people."""

    name = "charts"
    label = "Chart Shop"
    capabilities = ("feeds",)
    reads: list[str] = []
    editions: dict[str, list[str]] = {}
    failing: dict[str, Exception] = {}

    def feeds(self) -> list[Feed]:
        return [
            Feed(self.name, "top-100/tech-house", "Tech House Top 100"),
            Feed(self.name, "staff/picks", "Staff picks", "playlist"),
        ]

    def read_feed(self, feed: str) -> Tracklist:
        self.reads.append(feed)
        if feed in self.failing:
            raise self.failing[feed]
        edition = len(self.reads)
        return tracklist(
            f"https://charts.test/{feed}#{edition}",
            [],
            self.editions.get(feed, ["Chart - Tune"]),
            title=f"{feed} 2026-10-14",
            source=self.name,
        )


@pytest.fixture
def charts(monkeypatch) -> type[Charts]:
    monkeypatch.setitem(REGISTRY.plugins, ("source", "charts"), Charts)
    monkeypatch.setattr(Charts, "reads", [])
    monkeypatch.setattr(Charts, "failing", {})
    return Charts


def test_followed_feeds_are_read_until_unfollowed(tmp_path, stub, charts) -> None:
    app = services(tmp_path)

    with pytest.raises(ValueError, match="1001tracklists offers no feeds"):
        app.feeds_follow("1001tracklists", "anything")
    with pytest.raises(KeyError, match="no feed 'nope'"):
        app.feeds_follow("charts", "nope")
    assert app.feeds_list(available=True)["available"][1]["kind"] == "playlist"
    followed = app.feeds_follow("charts", "top-100/tech-house")["followed"]
    assert [(f["feed"], f["kind"], f["label"]) for f in followed] == [
        ("top-100/tech-house", "chart", "Tech House Top 100")
    ]

    first = app.tracklists_fetch(source="charts")
    second = app.tracklists_fetch(source="charts")
    with app.db.connect() as conn:
        conn.execute("UPDATE feeds SET checked_at = '2026-01-01T00:00:00+00:00'")
    third = app.tracklists_fetch(source="charts")
    app.feeds_unfollow("charts", "top-100/tech-house")
    fourth = app.tracklists_fetch(source="charts")

    assert first["sources"]["charts"]["feeds"][0]["outcome"] == "read"
    assert first["tracklists"] == 1 and second["sources"]["charts"]["feeds"] == []
    assert third["tracklists"] == 1 and fourth["tracklists"] == 0
    assert charts.reads == ["top-100/tech-house"] * 2
    [stored, *_] = app.tracklists_list()
    assert (stored["kind"], stored["feed"], stored["source"]) == (
        "chart",
        "top-100/tech-house",
        "charts",
    )
    with pytest.raises(KeyError):
        app.feeds_unfollow("charts", "top-100/tech-house")


def test_failed_and_blocked_feeds_can_retry_without_a_pause(tmp_path, stub, charts) -> None:
    app = services(tmp_path)
    app.feeds_follow("charts", "top-100/tech-house")
    app.feeds_follow("charts", "staff/picks")
    charts.failing = {"staff/picks": OSError("timeout")}

    first = app.tracklists_fetch(source="charts")["sources"]["charts"]
    charts.failing = {"top-100/tech-house": SourceBlocked("challenge page")}
    with app.db.connect() as conn:
        conn.execute("UPDATE feeds SET checked_at = '2026-01-01T00:00:00+00:00'")
    second = app.tracklists_fetch(source="charts")
    third = app.tracklists_fetch(source="charts")

    assert [(f["feed"], f["outcome"]) for f in first["feeds"]] == [
        ("staff/picks", "error"),
        ("top-100/tech-house", "read"),
    ]
    assert second["status"] == "blocked"
    # The feed that failed is retried at once and now reads; the block stops the source.
    assert [f["outcome"] for f in second["sources"]["charts"]["feeds"]] == ["read", "blocked"]
    assert third["sources"]["charts"]["reason"] == "challenge page"
    assert [f["outcome"] for f in third["sources"]["charts"]["feeds"]] == ["blocked"]


def test_artists_requested_search_people_only(tmp_path, stub, charts) -> None:
    app = services(tmp_path)
    app.feeds_follow("charts", "top-100/tech-house")

    result = app.tracklists_fetch(artists=["Someone"])

    assert charts.reads == [] and ("1001tracklists", ["Someone"]) in stub.calls
    assert result["sources"]["charts"]["reason"] == "no people to search and no followed feeds"


def test_requested_order_searches_entire_list_without_automatic_selection(db, monkeypatch):
    import crate_digger.discovery.fetch as module

    names = [f"Person {i}" for i in reversed(range(15))]
    source = OneSource(SearchResult())
    monkeypatch.setattr(
        module, "plan_searches", lambda *a, **k: pytest.fail("Must use chosen list")
    )
    seen = []

    def search(people, known_urls, stop_after, progress=None):
        seen.append((people, stop_after))
        return SearchResult(checks=[{"artist": p, "outcome": "productive"} for p in people])

    monkeypatch.setattr(source, "search", search)
    result = fetch(db, FetchConfig(max_search_targets=2), [source], artists=names)
    assert seen == [(names, 15)]
    assert [p["name"] for p in result["sources"][source.name]["plan"]] == names
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM person_prefs").fetchone()[0] == 0


@pytest.mark.parametrize("artists", [[], [""], ["   "], "Name", [42]])
def test_invalid_requested_list_never_falls_back_to_automatic_search(db, artists):
    source = OneSource(SearchResult())
    with pytest.raises(ValueError, match="Choose at least one"):
        fetch(db, FetchConfig(), [source], artists=artists)
    assert source.calls == []
