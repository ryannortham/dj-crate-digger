from dataclasses import asdict

import httpx
import pytest
from conftest import add_set, cache_assessments, legacy_track, track_id, tracklist

from crate_digger.app.runner import Runner
from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.integrations.soundcloud.parsing import ParsedUpload
from crate_digger.integrations.soundcloud.plugin import SoundCloud, SoundCloudConfig
from crate_digger.integrations.tracklists_1001.extractor import OneThousandOneTracklistsExtractor
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001, Tracklists1001Config
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers import links
from crate_digger.providers.matching import best_match
from crate_digger.providers.provider import Candidate, Provider, ProviderConfig


class Store(Provider):
    name = "store"
    label = "Store"
    config_model = ProviderConfig

    def __init__(self):
        super().__init__(ProviderConfig())
        self.result = [Candidate("new", "https://store.test/new", "Song", ["Artist"])]
        self.calls = []

    def search(self, track):
        self.calls.append(track.title)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def setup(db):
    add_set(db, "u", ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    with db.connect() as conn:
        db.links.set(conn, tid, "store", "old", "https://store.test/old", 99)
    return tid, Store()


def test_force_replaces_success_and_keeps_normal_idempotence(db):
    tid, provider = setup(db)
    assert links.match(db, provider, [tid])["checked"] == 0
    report = links.match(db, provider, [tid], force=True)
    assert report["replaced"] == 1 and report["matched"] == 1
    with db.connect() as conn:
        saved = db.links.for_provider(conn, "store")[tid]
    assert saved.external_id == "new"
    assert saved.evidence["candidate"] == asdict(provider.result[0])
    assert links.match(db, provider, [tid])["checked"] == 0


def test_failure_preserves_link_then_confirmed_miss_invalidates(db):
    tid, provider = setup(db)
    provider.result = TimeoutError("offline")
    with db.connect() as conn:
        before = dict(conn.execute("SELECT * FROM track_links").fetchone())
    report = links.match(db, provider, [tid], force=True)
    assert report["failed"] == 1 and report["outcomes"][0]["preserved_link"]
    with db.connect() as conn:
        assert dict(conn.execute("SELECT * FROM track_links").fetchone()) == before
    assert links.match(db, provider, [tid])["checked"] == 0
    provider.result = []
    report = links.match(db, provider, [tid], force=True)
    assert report["invalidated"] == 1 and report["missed"] == 1
    with db.connect() as conn:
        assert db.links.for_provider(conn, "store")[tid].external_id is None
    assert links.match(db, provider, [tid])["checked"] == 0


def test_per_track_failures_do_not_stop_later_tracks(db):
    add_set(db, "u", ["DJ"], ["Artist - Broken", "Artist - Song"])

    class Partial(Store):
        def search(self, track):
            if track.title == "Broken":
                raise RuntimeError("temporary")
            return super().search(track)

    report = links.match(
        db, Partial(), [track_id(db, "Artist - Broken"), track_id(db, "Artist - Song")]
    )
    assert report["failed"] == 1 and report["matched"] == 1 and report["status"] == "partial"


@pytest.mark.parametrize(
    "target,version",
    [
        ("Song", "One Remix"),
        ("Song (One Remix)", "Two Remix"),
        ("Song (VIP)", ""),
        ("Song (Instrumental)", ""),
        ("Song (Club Mix)", ""),
        ("Song (Radio Edit)", ""),
    ],
)
def test_provider_matching_preserves_versions(target, version):
    candidate = Candidate("1", "https://store.test/1", "Song", ["Artist"], version)
    assert best_match([candidate], "Artist", target) is None


def test_explicit_extended_remix_matches_and_wrong_artist_does_not():
    candidate = Candidate("1", "https://store.test/1", "Song", ["Artist"], "One Extended Remix")
    assert best_match([candidate], "Artist", "Song (One Remix)")[1] == 100
    assert best_match([candidate], "Unrelated", "Song (One Remix)")[1] < 85


@pytest.mark.parametrize("other", ["Part Two", "Part 2", "Pt. II", "", "Part Eleven"])
def test_numbered_parts_never_fuzzy_match_different_or_missing_part(other):
    candidate = Candidate("1", "https://store.test/1", f"Night Signal ({other})", ["Artist"])
    assert best_match([candidate], "Artist", "Night Signal (Part One)") is None


@pytest.mark.parametrize("same", ["Part One", "Part 1", "Pt. I", "Part 01"])
def test_equivalent_numbered_part_spellings_match(same):
    candidate = Candidate("1", "https://store.test/1", f"Night Signal ({same})", ["Artist"])
    assert best_match([candidate], "Artist", "Night Signal (Part One)")[1] == 100


def test_ordinary_part_word_is_preserved():
    candidate = Candidate("1", "https://store.test/1", "Part Of Me", ["Artist"])
    assert best_match([candidate], "Artist", "Part Of Me")[1] == 100


def test_invalid_url_preserves_old_link(db):
    tid, provider = setup(db)
    provider.result = [Candidate("x", "javascript:alert(1)", "Song", ["Artist"])]
    assert links.match(db, provider, [tid], force=True)["failed"] == 1
    with db.connect() as conn:
        assert db.links.for_provider(conn, "store")[tid].external_id == "old"


def test_revalidates_stored_candidate_when_target_changes(db):
    tid, provider = setup(db)
    links.match(db, provider, [tid], force=True)
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET title='Song (VIP)' WHERE id=?", (tid,))
    report = links.match(db, provider, [tid])
    assert report["invalidated"] == 1


def test_migration_keeps_legacy_matches_and_misses_unverified(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for script in MIGRATIONS[:10]:
            conn.executescript(script)
        conn.execute("PRAGMA user_version=10")
        for i in (1, 2):
            conn.execute(
                "INSERT INTO tracks(id,artist,title,canonical_key,created_at,updated_at) VALUES (?,'Artist','Song',?,'x','x')",
                (i, str(i)),
            )
        conn.execute(
            "INSERT INTO track_links VALUES (1,'store','old','https://store.test/old',90,'x')"
        )
        conn.execute("INSERT INTO track_links VALUES (2,'store',NULL,NULL,NULL,'x')")
    db.migrate()
    with db.connect() as conn:
        result = db.links.for_provider(conn, "store")
        assert result[1].external_id == "old" and result[1].evidence is None
        assert result[2].external_id is None and result[2].checked_at == "x"


def soundcloud(transport):
    provider = SoundCloud(SoundCloudConfig(enabled=True), httpx.MockTransport(transport))
    # Isolate source-reference recovery from paid metadata extraction.
    provider.uploads.parser.parse = lambda metadata, budget=None: ParsedUpload(
        base_title=metadata["title"], artist_candidates=[], versions=[], is_single_track=True
    )
    # These tests isolate source-reference recovery; public search has its own coverage.
    provider.uploads.search = lambda track, budget=None: None
    return provider


def refs():
    return [
        dict(
            source="1001tracklists",
            reference="123",
            source_url="https://www.1001tracklists.com/tracklist/example.html",
            tracklist_id=1,
        )
    ]


def test_soundcloud_validates_reference_without_reading_iframe():
    calls = []

    def transport(request):
        calls.append(str(request.url))
        if "get_medialink" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": [
                        {"source": "10", "playerId": "2", "isDeleted": True},
                        {"source": "10", "playerId": "<script>", "isDeleted": False},
                        {
                            "source": "10",
                            "playerId": "3",
                            "isDeleted": False,
                            "url": "https://evil.test/track",
                            "player": "<script>danger</script>",
                        },
                    ],
                },
            )
        assert request.url.params["url"] == "https://api.soundcloud.com/tracks/3"
        return httpx.Response(
            200,
            json={
                "provider_name": "SoundCloud",
                "title": "Song by Artist",
                "thumbnail_url": "https://i1.sndcdn.com/artworks-example-t500x500.jpg",
                "html": "<script>danger</script>",
            },
        )

    result = soundcloud(transport).resolve(TrackRef("Artist", "Song"), refs())
    assert result.external_id == "3" and result.url.startswith("https://w.soundcloud.com/player/")
    assert result.provenance["reference"] == "123" and len(calls) == 2
    assert result.artwork_url == "https://i1.sndcdn.com/artworks-example-t500x500.jpg"
    assert "danger" not in str(asdict(result))


def test_soundcloud_deleted_missing_malformed_and_errors():
    assert (
        soundcloud(lambda r: httpx.Response(200, json={"success": True, "data": []})).resolve(
            TrackRef("A", "B"), refs()
        )
        is None
    )
    with pytest.raises(RuntimeError, match="Malformed"):
        soundcloud(lambda r: httpx.Response(200, json=[])).resolve(TrackRef("A", "B"), refs())

    def deleted(request):
        return (
            httpx.Response(
                200,
                json={
                    "success": True,
                    "data": [{"source": "10", "playerId": "3", "isDeleted": False}],
                },
            )
            if "get_medialink" in request.url.path
            else httpx.Response(404)
        )

    assert soundcloud(deleted).resolve(TrackRef("A", "B"), refs()) is None
    assert (
        soundcloud(lambda r: pytest.fail("No reference should call network")).resolve(
            TrackRef("A", "B"), []
        )
        is None
    )


def test_extracted_media_reference_keeps_provenance(db):
    html = """<title>DJ @ Club 2026-10-01</title><div class="tlpItem"><span class="trackValue">Artist - Song</span><button onclick="MediaViewer(5,123,10)">play</button></div>"""
    discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(
        html, "https://www.1001tracklists.com/tracklist/example.html"
    )
    [listing] = Tracklists1001(Tracklists1001Config())._tracklists(discoveries)
    assert listing.entries[0].media_references == {"soundcloud": "123"}
    with db.connect() as conn:
        sid = db.tracklists.save(conn, listing)
        saved = list(conn.execute("SELECT * FROM media_references"))
        assert (
            len(saved) == 1 and saved[0]["tracklist_id"] == sid and saved[0]["reference"] == "123"
        )


def test_reference_backfill_is_scoped_idempotent_and_respects_challenges(db):
    from crate_digger.discovery.source import FetchConfig, SourceBlocked, TracklistSource
    from crate_digger.plugins import PluginConfig
    from crate_digger.providers.references import backfill

    source_lists = {}

    class Source(TracklistSource):
        name = "sample"
        label = "Sample"
        capabilities = ("url",)
        calls = []

        def fetch(self, url):
            self.calls.append(url)
            value = source_lists[url]
            if isinstance(value, Exception):
                raise value
            return value

    a = add_set(db, "a", ["DJ"], ["Artist - Song", "Other - New"], source="sample")
    add_set(db, "b", ["DJ"], ["Unrequested - Song"], source="sample")
    requested = track_id(db, "Artist - Song")
    loaded = tracklist("a", ["DJ"], ["Artist - Song", "Other - New"], source="sample")
    for entry in loaded.entries:
        entry.media_references = {"soundcloud": "123"}
    source_lists["a"] = loaded
    source = Source(PluginConfig())
    provider = SoundCloud(SoundCloudConfig(enabled=True))
    first = backfill(db, [source], provider, [requested], FetchConfig())
    assert first["found"] == 1 and source.calls == ["a"]
    with db.connect() as conn:
        assert [tuple(r)[:2] for r in conn.execute("SELECT * FROM media_references")] == [
            (requested, a)
        ]
        assert conn.execute("SELECT COUNT(*) FROM tracklist_tracks").fetchone()[0] == 3
    assert backfill(db, [source], provider, [requested], FetchConfig())["checked"] == 0
    other = track_id(db, "Other - New")
    source_lists["a"] = SourceBlocked("challenge")
    assert backfill(db, [source], provider, [other], FetchConfig())["status"] == "blocked"
    source.calls.clear()
    assert (
        backfill(db, [source], provider, [other], FetchConfig(), force=True)["status"] == "blocked"
    )
    assert source.calls == ["a"]


def test_providers_match_independently_and_partial_failures_are_visible(tmp_path, monkeypatch):
    from crate_digger.app.config import AppConfig
    from crate_digger.app.services import Services
    from crate_digger.integrations import REGISTRY

    class EnabledStore(Store):
        def __init__(self, config):
            super().__init__()
            self.config = config

    monkeypatch.setitem(REGISTRY.plugins, ("provider", "store"), EnabledStore)
    calls = []

    def resolve(self, track, references, budget=None):
        calls.append(track.title)
        return Candidate(
            "sc", "https://soundcloud.com/artist/song", track.title, provenance={"source": "sample"}
        )

    monkeypatch.setattr(SoundCloud, "resolve", resolve)
    config = AppConfig.model_validate(
        {
            "database": {"path": str(tmp_path / "db")},
            "providers": {
                "tidal": {"enabled": False},
                "store": {},
                "soundcloud": {"enabled": True},
            },
        }
    )
    svc = Services(config)
    sid = add_set(svc.db, "u", ["DJ"], ["Artist - Song"])
    cache_assessments(svc)
    with svc.db.connect() as conn:
        conn.execute("INSERT INTO media_references VALUES (1, ?, 'soundcloud', '123')", (sid,))
    result = svc.links_match()
    assert result["providers"]["store"]["matched"] == 1
    assert result["providers"]["soundcloud"]["matched"] == 1 and calls == ["Song"]
    config.providers["store"].enabled = False
    result = svc.links_match()
    assert result["providers"]["soundcloud"]["skipped"] == 1 and calls == ["Song"]

    def failed(*args):
        raise RuntimeError("network unavailable")

    monkeypatch.setattr(SoundCloud, "resolve", failed)
    run = Runner(svc).run("links-match", {"force": True})
    assert run["status"] == "failed" and run["result"]["providers"]["soundcloud"]["failed"] == 1
    with svc.db.connect() as conn:
        assert svc.db.links.for_provider(conn, "soundcloud")[1].external_id == "sc"


def test_successful_alias_link_is_reused_and_force_repairs_all_aliases(db):
    from conftest import legacy_track

    tid, provider = setup(db)
    with db.connect() as conn:
        alias = legacy_track(conn, "Artist", "Song (Extended Mix)")
        db.links.set(conn, alias, "store", "old", "https://store.test/old", 99)
        conn.execute("DELETE FROM track_links WHERE track_id=?", (tid,))
    assert links.match(db, provider, [tid])["checked"] == 0
    assert links.match(db, provider, [tid], force=True)["replaced"] == 1
    with db.connect() as conn:
        saved = db.links.for_provider(conn, "store")
        assert saved[tid].external_id == saved[alias].external_id == "new"


def test_quoted_media_control_and_refresh_replace_current_reference(db):
    html = """<div class="tlpItem"><span class="trackValue">Artist - Song</span><button onclick="MediaViewer('5','123','10')">play</button></div>"""
    source = Tracklists1001(Tracklists1001Config())
    [listing] = source._tracklists(
        OneThousandOneTracklistsExtractor.parse_tracklist(html, "https://www.1001tracklists.com/x")
    )
    assert listing.entries[0].media_references == {"soundcloud": "123"}
    with db.connect() as conn:
        db.tracklists.save(conn, listing)
        listing.entries[0].media_references = {"soundcloud": "456"}
        db.tracklists.save(conn, listing)
        assert [r[0] for r in conn.execute("SELECT reference FROM media_references")] == ["456"]
        assert any(
            "123" in r[0] for r in conn.execute("SELECT payload FROM tracklist_observations")
        )


def test_search_failure_without_references_does_not_invalidate_a_working_link(db):
    add_set(db, "u", ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    with db.connect() as conn:
        db.links.set(conn, tid, "soundcloud", "old", "https://soundcloud.com/artist/song", None)
    provider = soundcloud(lambda r: pytest.fail("No reference must not make a request"))

    def failed(*args):
        raise TimeoutError("Search unavailable")

    provider.uploads.search = failed
    report = links.match(db, provider, [tid], force=True)
    assert report["failed"] == 1 and report["invalidated"] == 0
    with db.connect() as conn:
        assert db.links.for_provider(conn, "soundcloud")[tid].external_id == "old"


@pytest.mark.parametrize("credit", ["feat.", "ft.", "featuring", "FEAT", "FT"])
@pytest.mark.parametrize("brackets", [True, False])
def test_featured_credit_can_move_between_artist_and_title(credit, brackets):
    suffix = f"{credit} Clementine Douglas"
    title = f"Miracle Maker ({suffix})" if brackets else f"Miracle Maker {suffix}"
    candidate = Candidate(
        "235427321",
        "https://tidal.com/track/235427321",
        title,
        ["Dom Dolla", "Clementine Douglas"],
    )
    assert best_match([candidate], "Dom Dolla ft. Clementine Douglas", "Miracle Maker")[1] == 100
    plain = Candidate("1", "https://store.test/1", "Miracle Maker", candidate.artists)
    assert best_match([plain], "Dom Dolla", title)[1] == 100


@pytest.mark.parametrize("version", ["Maddix Edit", "Ejeca Remix", "VIP", "Instrumental", "Live"])
def test_featured_credit_does_not_hide_version_mismatch(version):
    original = Candidate(
        "1",
        "https://store.test/1",
        "Miracle Maker (feat. Clementine Douglas)",
        ["Dom Dolla", "Clementine Douglas"],
    )
    assert best_match([original], "Dom Dolla", f"Miracle Maker ({version})") is None
    remix = Candidate(
        "2",
        "https://store.test/2",
        original.title,
        original.artists,
        version,
    )
    assert best_match([remix], "Dom Dolla", "Miracle Maker") is None
    assert best_match([remix], "Dom Dolla", f"Miracle Maker ({version})")[1] == 100
    assert best_match([remix], "Dom Dolla", "Miracle Maker (Different Remix)") is None


def test_non_credit_title_labels_and_wrong_artists_still_reduce_match():
    candidate = Candidate("1", "https://store.test/1", "Song (Different Song)", ["Artist"])
    assert best_match([candidate], "Artist", "Song")[1] < 85
    featured = Candidate("2", "https://store.test/2", "Song (feat. Singer)", ["Unrelated"])
    assert best_match([featured], "Artist", "Song")[1] < 85


@pytest.mark.parametrize(
    "artists", [["Nathan G"], ["Nathan Nicholson"], ["Unrelated", "Nathan Nicholson"]]
)
def test_shared_first_name_or_featured_singer_cannot_supply_primary_credit(artists):
    candidate = Candidate("1", "https://store.test/1", "Multiply", artists)
    assert (
        best_match(
            [candidate], "Walker & Royce ft. Nathan Nicholson", "Multiply", ["Walker & Royce"]
        )[1]
        < 85
    )


def test_complete_primary_credit_preserves_featured_artist_match():
    candidate = Candidate("1", "https://store.test/1", "Multiply", ["Walker & Royce"])
    assert (
        best_match(
            [candidate], "Walker & Royce ft. Nathan Nicholson", "Multiply", ["Walker & Royce"]
        )[1]
        == 100
    )


@pytest.mark.parametrize(
    "artist,title,artists",
    [
        ("Chris Lake & Abel Balder", "Ease My Mind (Odd Mob Remix)", ["Chris Lake", "Odd Mob"]),
        (
            "Marlon Hoffstadt aka DJ Daddy Trance",
            "It's That Time (FISHER Remix)",
            ["Marlon Hoffstadt", "Fisher"],
        ),
    ],
)
def test_explicit_remixer_does_not_obscure_original_artist(artist, title, artists):
    candidate = Candidate("1", "https://store.test/1", title, artists)
    assert best_match([candidate], artist, title)[1] == 100


@pytest.mark.parametrize("artists", [["Odd Mob"], ["Unrelated", "Odd Mob"]])
def test_remixer_credit_does_not_substitute_for_original_artist(artists):
    candidate = Candidate("1", "https://store.test/1", "Ease My Mind (Odd Mob Remix)", artists)
    assert best_match([candidate], "Chris Lake & Abel Balder", candidate.title)[1] < 85


def test_remixer_artist_list_still_requires_exact_version_and_original():
    candidate = Candidate(
        "1", "https://store.test/1", "Song", ["Artist", "Remixer"], "Remixer Remix"
    )
    for title in ["Song", "Song (Different Remix)", "Song (VIP)"]:
        assert best_match([candidate], "Artist & Singer", title) is None
    assert best_match([candidate], "Artist & Singer", "Song (Remixer Edit)")[1] == 100
    assert best_match([candidate], "Unrelated", "Song (Remixer Remix)")[1] < 85
    self_remix = Candidate("2", "https://store.test/2", "Song (Artist Remix)", ["Artist"])
    assert best_match([self_remix], "Artist", self_remix.title)[1] == 100


@pytest.mark.parametrize("target_kind,candidate_kind", [("Remix", "Edit"), ("Edit", "Remix")])
def test_named_remix_and_edit_are_equivalent_only_with_matching_credits(
    target_kind, candidate_kind
):
    target = f"Song (Gorgon City {target_kind})"
    candidate = Candidate(
        "1", "https://store.test/1", "Song", ["Artist"], f"Gorgon City {candidate_kind}"
    )
    assert best_match([candidate], "Artist", target)[1] == 100
    assert best_match([candidate], "Artist", f"Song (Other {target_kind})") is None
    assert best_match([candidate], "Artist", "Song") is None
    assert best_match([candidate], "Unrelated", target)[1] < 85


@pytest.mark.parametrize("credit", ["", "Radio ", "Club ", "VIP "])
def test_generic_remix_edit_labels_are_not_artist_equivalence(credit):
    candidate = Candidate("1", "https://store.test/1", f"Song ({credit}Remix)", ["Artist"])
    assert best_match([candidate], "Artist", f"Song ({credit}Edit)") is None


@pytest.mark.parametrize("limit", [0, 1, 2])
def test_soundcloud_accounts_for_every_reference_and_oembed_request(limit):
    from crate_digger.providers.provider import LookupBudget, LookupDeferred

    requests = []

    def transport(request):
        requests.append(request)
        if "get_medialink" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": [{"source": "10", "playerId": "3", "isDeleted": False}],
                },
            )
        return httpx.Response(200, json={"provider_name": "SoundCloud", "title": "Song by Artist"})

    allowance = LookupBudget(limit)
    provider = soundcloud(transport)
    if limit < 2:
        with pytest.raises(LookupDeferred):
            provider.resolve(TrackRef("Artist", "Song"), refs(), budget=allowance)
    else:
        assert (
            provider.resolve(TrackRef("Artist", "Song"), refs(), budget=allowance).external_id
            == "3"
        )
    assert len(requests) == allowance.used == limit


@pytest.mark.parametrize("failures,hours", [(1, 1), (2, 24), (3, 168), (4, 720), (8, 720)])
def test_repeated_provider_errors_persist_and_escalate(db, monkeypatch, failures, hours):
    from datetime import UTC, datetime, timedelta

    add_set(db, "cooldown", ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    provider = Store()
    provider.result = TimeoutError("offline")
    for _ in range(failures):
        assert links.match(db, provider, [tid], force=True)["failed"] == 1
    with db.read() as conn:
        assert (
            conn.execute("SELECT consecutive_failures FROM link_attempts").fetchone()[0] == failures
        )
        attempted = datetime.fromisoformat(
            conn.execute("SELECT attempted_at FROM link_attempts").fetchone()[0]
        )
    reopened = Database(db.path)

    class Clock(datetime):
        instant = attempted + timedelta(hours=hours, seconds=-1)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz or UTC)

    monkeypatch.setattr(links, "datetime", Clock)
    assert links.match(reopened, provider, [tid])["checked"] == 0
    Clock.instant += timedelta(seconds=2)
    assert links.match(reopened, provider, [tid])["failed"] == 1


@pytest.mark.parametrize("recovered", [True, False])
def test_successful_lookup_resets_error_streak(db, recovered):
    add_set(db, "reset", ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    provider = Store()
    result = provider.result
    provider.result = TimeoutError("offline")
    for _ in range(4):
        links.match(db, provider, [tid], force=True)
    provider.result = result if recovered else []
    report = links.match(db, provider, [tid], force=True)
    assert report["matched" if recovered else "missed"] == 1
    with db.read() as conn:
        row = conn.execute("SELECT * FROM link_attempts").fetchone()
        assert row["consecutive_failures"] == 0 and row["error"] is None
    provider.result = TimeoutError("offline again")
    links.match(db, provider, [tid], force=True)
    with db.read() as conn:
        assert conn.execute("SELECT consecutive_failures FROM link_attempts").fetchone()[0] == 1


def test_error_streak_is_shared_by_equivalent_tracks_but_not_providers(db):
    add_set(db, "aliases", ["DJ"], ["Artist - Song", "Artist - Song (Original Mix)"])
    first = track_id(db, "Artist - Song")
    with db.connect() as conn:
        second = legacy_track(conn, "Artist", "Song (Original Mix)")
    provider = Store()
    provider.result = TimeoutError("offline")
    assert links.match(db, provider, [first], force=True)["failed"] == 1
    assert links.match(db, provider, [second])["checked"] == 0
    assert links.match(db, provider, [second], force=True)["failed"] == 1
    with db.read() as conn:
        rows = conn.execute("SELECT consecutive_failures FROM link_attempts").fetchall()
        assert len(rows) == 2 and all(r[0] == 2 for r in rows)
    provider.name = "other"
    assert links.match(db, provider, [first])["failed"] == 1
    with db.read() as conn:
        assert (
            conn.execute(
                "SELECT consecutive_failures FROM link_attempts WHERE provider='other' LIMIT 1"
            ).fetchone()[0]
            == 1
        )


def test_error_streak_migration_preserves_previous_attempts(tmp_path):
    database = Database(tmp_path / "before-cooldowns.db")
    with database.connect() as conn:
        for script in MIGRATIONS[:-1]:
            conn.executescript(script)
        conn.execute(f"PRAGMA user_version={len(MIGRATIONS) - 1}")
        for tid, outcome in enumerate(("failed", "matched", "missed"), start=1):
            conn.execute(
                "INSERT INTO tracks(id,artist,title,canonical_key,created_at,updated_at) "
                "VALUES (?,'Artist','Song',?,'x','x')",
                (tid, str(tid)),
            )
            conn.execute(
                "INSERT INTO link_attempts VALUES (?,'store',?,'original error','2026-10-28T00:00:00+00:00')",
                (tid, outcome),
            )
    assert database.migrate() == len(MIGRATIONS)
    assert database.migrate() == len(MIGRATIONS)
    with database.read() as conn:
        rows = conn.execute("SELECT * FROM link_attempts ORDER BY track_id").fetchall()
        assert [r["consecutive_failures"] for r in rows] == [1, 0, 0]
        assert all(r["attempted_at"] == "2026-10-28T00:00:00+00:00" for r in rows)
        assert all(r["error"] == "original error" for r in rows)
