"""Genre configuration and cached display through the real app on desktop and phone."""

from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_roundtrip import library_page as library_page
from web_helpers import open_grouping


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("highlight", ["violet", "lime", "cyan", "pink", "amber"])
def test_selected_track_genre_badge_stays_distinct(browser_page, theme, highlight):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.add_init_script(
        f'localStorage.setItem("crate-digger-theme", "{theme}");'
        f'localStorage.setItem("crate-digger-highlight", "{highlight}");'
    )
    track = {
        "track_id": 1,
        "artist": "Producer",
        "title": "Discovery",
        "primary_genre": {"id": 1, "label": "House", "basis": "contextual_inference"},
    }
    open_app(page, queue={"items": [track]})
    page.locator(".track-select").first.click()
    row = page.locator(".track-row.selected")
    badge = row.locator('.track-genre [data-slot="badge"]')
    expect(badge).to_be_visible()
    expect(badge).to_have_text("House")
    for hovered in (False, True):
        if hovered:
            row.hover()
        else:
            page.mouse.move(0, 0)
        assert badge.evaluate("""badge => {
            const style = getComputedStyle(badge);
            const row = getComputedStyle(badge.closest('.track-row'));
            return style.backgroundColor !== row.backgroundColor
                && style.backgroundColor !== 'rgba(0, 0, 0, 0)'
                && style.borderTopColor !== 'rgba(0, 0, 0, 0)';
        }""")
    if theme == "dark" and highlight == "violet":
        evidence = Path(__file__).parents[1] / ".local" / "genre-ui-polish"
        evidence.mkdir(parents=True, exist_ok=True)
        row.screenshot(path=str(evidence / "selected-genre.png"))


@pytest.mark.parametrize("width", [390, 1440])
def test_visible_reviewed_rows_request_missing_genres_and_update_in_place(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 700})
    open_app(page)
    tracks = [
        {
            "track_id": tid,
            "artist": "Producer",
            "title": f"Song {tid}",
            "verdict": "down" if tid % 2 else "dismiss",
        }
        for tid in range(1, 41)
    ]
    requests = []
    tags = {}
    page.route(
        "**/api/genres?*",
        lambda route: route.fulfill(
            json={"buckets": [{"id": 1, "name": "House", "state": "active"}]}
        ),
    )
    page.route(
        "**/api/tracks/reviewed?*", lambda route: route.fulfill(json={"items": tracks, "total": 40})
    )
    page.route(
        "**/api/tracks/1",
        lambda route: route.fulfill(json={**tracks[0], "primary_genre": tags.get(1)}),
    )

    def run(route):
        body = route.request.post_data_json
        if route.request.method != "POST" or body.get("kind") != "genres-enrich":
            return route.fallback()
        assert body["params"]["visible"] is True
        ids = body["params"]["track_ids"]
        requests.extend(ids)
        for tid in ids:
            tags[tid] = {"id": 1, "label": "House", "basis": "contextual_inference"}
        route.fulfill(
            json={
                "id": 5,
                "kind": "genres-enrich",
                "status": "running",
            }
        )

    def finished(route):
        route.fulfill(
            json={
                "id": 5,
                "kind": "genres-enrich",
                "status": "done",
                "result": {
                    "items": [{"track_id": tid, "primary_genre": tag} for tid, tag in tags.items()]
                },
            }
        )

    page.route("**/api/runs", run)
    page.route("**/api/runs/5", finished)
    page.goto("http://crate.test/?view=reviewed#token=fixture")
    expect(page.locator(".track-row")).to_have_count(40)
    page.evaluate("window.genreAudio = document.querySelector('audio')")
    spinner = page.locator(".track-row").first.locator(
        '[role="status"][aria-label="Retrieving genre"]'
    )
    if width == 1440:
        expect(spinner).to_be_visible()
    else:
        # The compact phone layout hides the whole genre column.
        expect(spinner).to_be_attached()
    expect(page.locator(".track-row").first.locator(".track-genre")).to_have_text("House")
    assert requests and 40 not in requests
    initial = set(requests)
    page.locator(".track-row").last.scroll_into_view_if_needed()
    expect(page.locator(".track-row").last.locator(".track-genre")).to_have_text("House")
    assert 40 in requests and set(requests) != initial
    assert len(requests) == len(set(requests))
    assert page.evaluate("document.querySelector('audio') === window.genreAudio")
    assert page.locator(".track-row .track-title strong").all_text_contents() == [
        t["title"] for t in tracks
    ]


def test_genres_share_the_compact_catalogue_and_do_not_poll(library_page):
    page, _ = library_page
    page.clock.install()
    requests = []
    page.on(
        "request",
        lambda request: (
            requests.append(request.url)
            if request.method == "GET" and "/api/genres" in request.url
            else None
        ),
    )
    page.reload()
    expect(page.get_by_role("button", name="Toggle track filters")).to_be_visible()
    page.get_by_role("button", name="Settings", exact=True).click()
    with page.expect_response(lambda response: response.url.endswith("/api/genres?details=false")):
        open_grouping(page, "Merge genres")
    expect(page.get_by_role("heading", name="Merge genres", exact=True)).to_be_visible()
    assert requests and all(url.endswith("/api/genres?details=false") for url in requests)
    count = len(requests)
    page.clock.fast_forward(16000)
    expect(page.get_by_role("heading", name="Merge genres", exact=True)).to_be_visible()
    assert len(requests) == count
    page.get_by_role("tab", name="General", exact=True).click()
    with page.expect_response(lambda response: response.url.endswith("/api/genres?details=false")):
        open_grouping(page, "Merge genres")
    expect(page.get_by_role("heading", name="Merge genres", exact=True)).to_be_visible()
    assert len(requests) == count + 1


@pytest.mark.parametrize("width", [390, 1440])
def test_pending_genre_creation_accepts_variants_and_rename_across_navigation(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    held = []
    released = set()

    def hold_edit(route):
        if route.request.method == "PATCH" and route.request.post_data not in released:
            held.append(route)
        else:
            route.fallback()

    def release(index):
        route = held[index]
        released.add(route.request.post_data)
        route.fallback()

    page.route("**/api/genres?*", hold_edit)
    page.get_by_label("New genre", exact=True).fill("Dance")
    page.get_by_role("button", name="Add genre", exact=True).click()
    page.get_by_label("Add a genre", exact=True).fill("Dance music")
    page.get_by_role("button", name="Add genre to Dance", exact=True).click()
    page.get_by_role("button", name="Rename genre Dance", exact=True).click()
    page.get_by_label("Genre name", exact=True).fill("Dancefloor")
    page.get_by_role("button", name="Save genre name", exact=True).click()
    expect(
        page.get_by_role("button", name="Included genres for Dancefloor", exact=True)
    ).to_be_visible()
    assert len(held) == 1
    page.get_by_role("tab", name="General", exact=True).click()
    open_grouping(page, "Merge genres")
    expect(
        page.get_by_role("button", name="Included genres for Dancefloor", exact=True)
    ).to_be_visible()
    with page.expect_request(
        lambda request: request.method == "PATCH" and request.post_data not in released
    ):
        release(0)
    expect(
        page.get_by_role("button", name="Included genres for Dancefloor", exact=True)
    ).to_be_visible()
    assert held[1].request.post_data_json["values"]["bucket_id"] > 0
    with page.expect_request(
        lambda request: request.method == "PATCH" and request.post_data not in released
    ):
        release(1)
    expect(
        page.get_by_role("button", name="Included genres for Dancefloor", exact=True)
    ).to_be_visible()
    rename = held[2].request.post_data
    with page.expect_response(
        lambda response: (
            response.request.method == "PATCH"
            and response.request.post_data == rename
            and response.ok
        )
    ):
        release(2)
    page.get_by_role("button", name="Included genres for Dancefloor", exact=True).click()
    expect(page.get_by_role("list", name="Genres included in Dancefloor")).to_contain_text(
        "Dance music"
    )
    assert services.genres_list()["buckets"][0]["name"] == "Dancefloor"


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("variant", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_genre_add_updates_immediately_and_rolls_back_failed_changes(
    library_page, width, variant, fails
):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        services.db.genres.bucket(conn, None, {"name": "House"})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    if variant:
        page.get_by_role("button", name="Included genres for House", exact=True).click()
    held = []
    page.route(
        "**/api/genres?*",
        lambda route: held.append(route) if route.request.method == "PATCH" else route.fallback(),
    )
    field = page.get_by_label("Add a genre" if variant else "New genre", exact=True)
    action = page.get_by_role(
        "button", name="Add genre to House" if variant else "Add genre", exact=True
    )
    field.fill("Deep House")
    action.click()
    expect(page.locator(".genre-settings [role=status]")).to_have_count(0)
    expect(field).to_have_value("")
    expect(field).to_be_enabled()
    if variant:
        expect(page.get_by_role("list", name="Genres included in House")).to_contain_text(
            "Deep House"
        )
    else:
        expect(
            page.get_by_role("button", name="Included genres for Deep House", exact=True)
        ).to_be_visible()
    if fails:
        held[0].fulfill(status=500, json={"detail": "Couldn’t add genre"})
        expect(field).to_be_enabled()
        expect(field).to_have_value("Deep House")
        expect(action).to_be_enabled()
        if variant:
            expect(page.get_by_role("list", name="Genres included in House")).to_have_count(0)
        else:
            expect(
                page.get_by_role("button", name="Included genres for Deep House", exact=True)
            ).to_have_count(0)
    else:
        held[0].fallback()
        expect(field).to_have_value("")
        if variant:
            expect(page.get_by_role("list", name="Genres included in House")).to_contain_text(
                "Deep House"
            )
        else:
            expect(
                page.get_by_role("button", name="Included genres for Deep House", exact=True)
            ).to_be_visible()
    expect(page.locator(".genre-settings [role=status]")).to_have_count(0)


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("variant", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_genre_removal_offers_immediate_undo_and_queues_it_after_deletion(
    library_page, width, variant, fails
):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        repo = services.db.genres
        house = repo.bucket(conn, None, {"name": "House"})
        repo.group(conn, repo.concept(conn, "Deep House"), house)
    page.locator(".track-row").first.click()
    if width == 390:
        expect(page.locator("#detail")).to_be_visible()
        page.keyboard.press("Escape")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    if variant:
        page.get_by_role("button", name="Included genres for House", exact=True).click()
    held = []
    page.route("**/api/tracks/*", lambda route: held.append(route))
    deleting = []
    restoring = []
    page.route(
        "**/api/genres?*",
        lambda route: (
            deleting.append(route)
            if route.request.method == "DELETE"
            else restoring.append(route)
            if route.request.method == "PATCH"
            else route.fallback()
        ),
    )
    name = "Deep House" if variant else "House"
    kind = "included genre" if variant else "genre"
    page.get_by_role("button", name=f"Remove {kind} {name}", exact=True).click()
    expect(page.locator(".genre-settings [role=status]")).to_have_count(0)
    expect(page.get_by_role("button", name=f"Remove {kind} {name}", exact=True)).to_have_count(0)
    expect(page.get_by_text(f"{name} removed", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Undo", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Undo", exact=True).click()
    page.get_by_role("button", name="Undo", exact=True).click()
    assert not restoring
    expect(page.get_by_role("button", name=f"Remove {kind} {name}", exact=True)).to_be_enabled()
    if fails:
        deleting[0].fulfill(status=500, json={"detail": "Couldn’t remove genre"})
        expect(page.get_by_role("button", name=f"Remove {kind} {name}", exact=True)).to_be_enabled()
        expect(page.get_by_text(f"{name} removed", exact=True)).to_have_count(0)
        expect(page.locator('[data-slot="toast"][data-type="error"]')).to_be_visible()
        assert not restoring
        return
    with page.expect_request(lambda request: request.method == "PATCH"):
        deleting[0].fallback()
    expect(page.get_by_role("button", name=f"Remove {kind} {name}", exact=True)).to_be_visible()
    assert len(restoring) == 1
    with page.expect_request(lambda request: "/api/tracks/" in request.url):
        restoring[0].fallback()
    if variant:
        expect(page.get_by_role("list", name="Genres included in House")).to_contain_text(name)
    else:
        expect(
            page.get_by_role("button", name="Included genres for House", exact=True)
        ).to_be_visible()
    expect(page.get_by_text(f"{name} removed", exact=True)).to_have_count(0)
    assert held


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("fails", [False, True])
def test_genre_rename_updates_immediately_and_rolls_back_on_error(library_page, width, fails):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        services.db.genres.bucket(conn, None, {"name": "House"})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    held = []
    page.route(
        "**/api/genres?*",
        lambda route: held.append(route) if route.request.method == "PATCH" else route.fallback(),
    )
    page.get_by_role("button", name="Rename genre House", exact=True).click()
    page.get_by_label("Genre name", exact=True).fill("Deep House")
    page.get_by_role("button", name="Save genre name", exact=True).click()
    expect(
        page.get_by_role("button", name="Included genres for Deep House", exact=True)
    ).to_be_visible()
    expect(page.get_by_label("Genre name", exact=True)).to_have_count(0)
    expect(page.locator(".genre-settings [role=status]")).to_have_count(0)
    if fails:
        held[0].fulfill(status=500, json={"detail": "Couldn’t save genre"})
        expect(
            page.get_by_role("button", name="Included genres for House", exact=True)
        ).to_be_visible()
        expect(
            page.get_by_role("button", name="Included genres for Deep House", exact=True)
        ).to_have_count(0)
    else:
        held[0].fallback()
        expect(
            page.get_by_role("button", name="Included genres for Deep House", exact=True)
        ).to_be_visible()


@pytest.mark.parametrize("width", [390, 1440])
def test_genre_filter_reads_saved_tags_and_survives_navigation_without_replacing_audio(
    library_page, width
):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        # Keep saved tags fixed while exercising filtering and navigation.
        policy = services.db.genres.policy(conn).model_dump() | {"enabled": False}
        services.db.settings.put(conn, "genre_policy", policy)
        bid = services.db.genres.bucket(conn, None, {"name": "House"})
        tid = conn.execute("SELECT id FROM tracks WHERE title='First'").fetchone()[0]
        services.db.genres.assign(conn, [tid], bid, "exact_provider_bucket", {})
    page.reload()
    expect(page.get_by_role("button", name="Toggle track filters")).to_be_visible()
    page.evaluate("window.filterAudio = document.querySelector('audio')")
    if (
        page.get_by_role("button", name="Toggle track filters").get_attribute("aria-expanded")
        != "true"
    ):
        page.get_by_role("button", name="Toggle track filters").click()
    page.get_by_role("button", name="Filter genres", exact=True).click()
    page.get_by_role("option", name="House", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("First")
    assert page.evaluate("document.querySelector('audio') === window.filterAudio")
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    page.get_by_role("tab", name="New", exact=True).click()
    expect(page.get_by_role("button", name="Remove House filter", exact=True)).to_be_visible()
    expect(page.locator(".track-row")).to_have_count(1)
    if (
        page.get_by_role("button", name="Toggle track filters").get_attribute("aria-expanded")
        != "true"
    ):
        page.get_by_role("button", name="Toggle track filters").click()
    page.get_by_role("button", name="Filter genres", exact=True).click()
    page.get_by_role("option", name="Unset", exact=True).click()
    page.get_by_role("button", name="Remove House filter", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("Second")
    if (
        page.get_by_role("button", name="Toggle track filters").get_attribute("aria-expanded")
        != "true"
    ):
        page.get_by_role("button", name="Toggle track filters").click()
    page.get_by_role("button", name="Filter genres", exact=True).click()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(2)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [390, 1440])
def test_personal_genres_drafts_relationships_and_cached_track_tag(library_page, width):
    page, services = library_page
    with services.db.connect() as conn:
        policy = services.db.genres.policy(conn).model_dump() | {"minimum_recordings": 7}
        services.db.settings.put(conn, "genre_policy", policy)
    page.set_viewport_size({"width": width, "height": 1000})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    expect(page.get_by_role("heading", name="Merge genres", exact=True)).to_be_visible()
    expect(page.get_by_label("Minimum artists", exact=True)).not_to_be_visible()
    page.get_by_label("New genre", exact=True).fill("Dance")
    page.get_by_role("tab", name="General", exact=True).click()
    open_grouping(page, "Merge genres")
    expect(page.get_by_label("New genre", exact=True)).to_have_value("Dance")
    page.get_by_role("button", name="Add genre", exact=True).click()
    expect(page.get_by_label("New genre", exact=True)).to_have_value("")
    expect(page.get_by_role("button", name="Included genres for Dance", exact=True)).to_be_visible()
    page.get_by_label("Add a genre", exact=True).fill("Dance music")
    page.get_by_role("tab", name="General", exact=True).click()
    open_grouping(page, "Merge genres")
    page.get_by_role("button", name="Included genres for Dance", exact=True).click()
    expect(page.get_by_label("Add a genre", exact=True)).to_have_value("Dance music")
    with page.expect_response(
        lambda response: (
            response.request.method == "PATCH"
            and "/api/genres" in response.url
            and response.status == 200
            and response.request.post_data_json.get("resource") == "group"
        )
    ):
        page.get_by_role("button", name="Add genre to Dance", exact=True).click()
    expect(page.get_by_role("list", name="Genres included in Dance")).to_contain_text("Dance music")
    expect(
        page.get_by_role("button", name="Included genres for Dance", exact=True)
    ).to_contain_text("Included genres: 1")
    expect(page.get_by_label("Search genres and variants")).to_have_count(0)
    expect(page.get_by_label("Meaning for you", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Rename genre Dance", exact=True).click()
    page.get_by_label("Genre name", exact=True).fill("Cancelled name")
    page.get_by_label("Genre name", exact=True).press("Escape")
    expect(page.get_by_role("button", name="Included genres for Dance", exact=True)).to_be_visible()
    page.get_by_role("button", name="Rename genre Dance", exact=True).click()
    expect(page.get_by_label("Genre name", exact=True)).to_have_value("Dance")
    page.get_by_label("Genre name", exact=True).fill("Dancefloor")
    page.get_by_label("Genre name", exact=True).press("Enter")
    expect(
        page.get_by_role("button", name="Included genres for Dancefloor", exact=True)
    ).to_be_visible()
    expect(page.get_by_role("button", name="Enrichment settings", exact=True)).to_have_count(0)
    expect(page.get_by_label("Minimum verified recordings", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Enrich recommendations", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Recompute saved evidence", exact=True)).to_have_count(0)
    data = services.genres_list()
    assert data["policy"] == policy
    assert "instructions" not in data["policy"]
    assert (
        next(c for c in data["concepts"] if c["name"] == "Dance music")["bucket_id"]
        == data["buckets"][0]["id"]
    )
    page.get_by_role("button", name="Remove genre Dancefloor", exact=True).click()
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    expect(page.get_by_text("Dancefloor removed", exact=True)).to_be_visible()
    page.get_by_role("tab", name="General", exact=True).click()
    page.get_by_role("button", name="Undo", exact=True).click()
    open_grouping(page, "Merge genres")
    expect(
        page.get_by_role("button", name="Included genres for Dancefloor", exact=True)
    ).to_be_visible()
    page.get_by_role("button", name="Remove genre Dancefloor", exact=True).click()
    expect(
        page.get_by_role("button", name="Included genres for Dancefloor", exact=True)
    ).to_have_count(0)
    expect(page.get_by_role("button", name="Removed genres (1)", exact=True)).to_have_count(0)
    expect(page.get_by_text("Dancefloor removed", exact=True)).to_be_visible()
    page.locator("[data-slot=toast-close]").click()
    page.get_by_label("New genre", exact=True).fill("Dancefloor")
    page.get_by_role("button", name="Add genre", exact=True).click()
    expect(page.get_by_role("list", name="Genres included in Dancefloor")).to_contain_text(
        "Dance music"
    )
    page.get_by_role("button", name="Remove included genre Dance music", exact=True).click()
    expect(page.get_by_role("list", name="Genres included in Dancefloor")).not_to_contain_text(
        "Dance music"
    )
    page.get_by_role("button", name="Undo", exact=True).click()
    expect(page.get_by_role("list", name="Genres included in Dancefloor")).to_contain_text(
        "Dance music"
    )
    evidence = Path(__file__).parents[1] / ".local" / "genre-app-implementation"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(
        path=str(evidence / f"settings-{width}.png"), full_page=True, animations="disabled"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    with services.db.read() as conn:
        tid = conn.execute("SELECT id FROM tracks ORDER BY id LIMIT 1").fetchone()[0]
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0
    services.tracks_genre(tid, data["buckets"][0]["id"])
    page.goto("http://crate.test/?view=queue#token=fixture")
    page.locator(".track-row").first.click()
    expect(page.locator(".track-primary-genre [data-slot=badge]")).to_have_text("Dancefloor")
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0


@pytest.mark.parametrize("width", [390, 1440])
def test_genre_variants_show_only_effective_mappings(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        repo = services.db.genres
        house = repo.bucket(conn, None, {"name": "House"})
        cid = repo.concept(conn, "House")
        deep = repo.concept(conn, "Deep House")
        repo.group(conn, deep, house)
        repo.alias(conn, "House music", cid)
        repo.alias(conn, "Deep-house", deep, "store")
        repo.exclude(conn, "Pop")
        pop = repo.concept(conn, "Pop")
        repo.parent(conn, pop, cid)
    page.reload()
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    trigger = page.get_by_role("button", name="Included genres for House", exact=True)
    expect(trigger).to_contain_text("Included genres: 3")
    trigger.click()
    expect(page.get_by_role("group", name="Actions for House", exact=True)).to_be_visible()
    mappings = page.get_by_role("list", name="Genres included in House")
    expect(mappings).to_contain_text("Deep House")
    expect(mappings).to_contain_text("deep-house")
    expect(mappings).to_contain_text("house music")
    expect(mappings).not_to_contain_text("Pop")
    evidence = Path(__file__).parents[1] / ".local" / "genre-ui-settings"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / f"variants-{width}.png"), animations="disabled")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="Remove included genre house music", exact=True).click()
    expect(mappings).not_to_contain_text("house music")
    page.get_by_role("button", name="Remove included genre Deep House", exact=True).click()
    expect(trigger).to_contain_text("Included genres: 0")
    assert not services.genres_list()["concepts"][0]["bucket_id"]


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("reduced", [False, True])
@pytest.mark.parametrize("tagged", [False, True])
def test_owned_sidebar_tags_are_display_only_with_shared_skeletons(
    browser_page, width, reduced, tagged
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    track = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "owned": True,
        "primary_genre": {"id": 1, "label": "House", "basis": "contextual_inference"},
        "facts": {
            "genres": ["House", "Techno"],
            "credits": [{"person_id": 7, "name": "Producer", "role": "artist"}],
        },
    }
    open_app(page, queue={"items": [track]})
    held, genre_requests = [], []
    page.route("**/api/tracks/1", lambda route: held.append(route))
    page.on(
        "request",
        lambda request: (
            genre_requests.append(request.url)
            if (request.method != "GET" and "/api/genres" in request.url)
            or request.url.endswith("/genre")
            else None
        ),
    )
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '320ms')")
    page.reload()
    page.locator(".track-select").first.click()
    expect(page.locator("#detail-heading h2 [data-slot=skeleton]")).to_be_visible()
    expect(page.locator("#detail .track-primary-genre")).to_have_count(0)
    expect(page.get_by_text("Genre pending", exact=True)).to_have_count(0)
    evidence = Path(__file__).parents[1] / ".local" / "genre-ui-polish"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / f"sidebar-loading-{width}.png"), animations="disabled")
    held[0].fulfill(json={**track, "primary_genre": track["primary_genre"] if tagged else None})
    expect(page.locator("#detail .detail-ready")).to_be_visible()
    slot = page.locator("#detail .track-primary-genre")
    expect(slot.get_by_role("button")).to_have_count(0)
    expect(slot.get_by_role("combobox")).to_have_count(0)
    expect(slot.locator("[data-slot=badge]")).to_have_count(1 if tagged else 0)
    if not tagged:
        expect(slot).to_have_css("height", "0px")
    if tagged:
        expect(slot.locator("[data-slot=badge]")).to_have_text("House")
        expect(slot.locator("[data-slot=badge]")).to_have_attribute("data-variant", "secondary")
    expect(page.get_by_role("button", name="Add genre", exact=True)).to_have_count(0)
    expect(page.get_by_role("dialog", name="Track genre", exact=True)).to_have_count(0)
    expect(page.get_by_role("heading", name="Set genres", exact=True)).to_have_count(0)
    expect(page.locator('#detail .credit-roles [data-slot="badge"]')).to_have_count(1)
    if width == 390:
        assert page.locator("#detail").evaluate(
            "el => getComputedStyle(el.querySelector('.track-transition-content')).backgroundColor === getComputedStyle(el.closest('[data-slot=sheet-content]')).backgroundColor"
        )
    page.screenshot(path=str(evidence / f"sidebar-ready-{width}.png"), animations="disabled")
    assert not genre_requests
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [390, 1440])
def test_sidebar_genre_replacement_round_trip(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.route(
        "**/api/runs", lambda route: route.fulfill(json={"id": 99, "status": "done", "result": {}})
    )
    assert services.operation_lock.acquire(timeout=10)
    services.operation_lock.release()
    house = services.genres_set("bucket", {"name": "House"})["buckets"][0]["id"]
    data = services.genres_set("bucket", {"name": "Techno"})
    techno = next(b["id"] for b in data["buckets"] if b["name"] == "Techno")
    with services.db.read() as conn:
        tid = conn.execute("SELECT id FROM tracks ORDER BY id LIMIT 1").fetchone()[0]
    services.tracks_genre(tid, house)
    before = services.queue_list(100, offline=True)
    page.reload()
    page.locator(f'[data-track-id="{tid}"]').click()
    badge = page.locator("#detail").get_by_role("combobox", name="Edit genre: House")
    expect(badge).to_be_visible()
    expect(page.locator(".track-row").get_by_role("combobox")).to_have_count(0)
    badge.click()
    expect(page.get_by_role("listbox", name="Approved genres")).to_be_visible()
    expect(
        page.get_by_role("option", name="Techno", exact=True).locator("[data-slot=badge]")
    ).to_have_text("Techno")
    expect(page.get_by_role("option", name="House", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    evidence = Path(__file__).parents[1] / ".local" / "genre-tag-editing"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / f"picker-{width}.png"), animations="disabled")
    page.get_by_role("option", name="Techno", exact=True).click()
    expect(
        page.locator("#detail").get_by_role("combobox", name="Edit genre: Techno")
    ).to_be_enabled()
    expect(
        page.locator(".track-row")
        .filter(has=page.locator(f'[data-track-id="{tid}"]'))
        .locator(".track-genre")
    ).to_have_text("Techno")
    page.reload()
    expect(
        page.locator("#detail").get_by_role("combobox", name="Edit genre: Techno")
    ).to_be_visible()
    after = services.queue_list(100, offline=True)
    assert [(t["track_id"], t["score"]) for t in before["items"]] == [
        (t["track_id"], t["score"]) for t in after["items"]
    ]
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0
    assert services.tracks_show(tid)["primary_genre"]["id"] == techno
    if width == 390:
        page.get_by_role("button", name="Close", exact=True).click()
    if (
        page.get_by_role("button", name="Toggle track filters").get_attribute("aria-expanded")
        != "true"
    ):
        page.get_by_role("button", name="Toggle track filters").click()
    page.get_by_role("button", name="Filter genres", exact=True).click()
    page.get_by_role("option", name="Techno", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    page.locator(f'[data-track-id="{tid}"]').click()
    page.locator("#detail").get_by_role("combobox", name="Edit genre: Techno").click()
    page.get_by_role("option", name="House", exact=True).click()
    if width == 390:
        page.get_by_role("button", name="Close", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_sidebar_genre_failed_save_keeps_current_tag(browser_page):
    page = browser_page
    track = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "primary_genre": {"id": 1, "label": "House", "basis": "contextual_inference"},
    }
    open_app(page, queue={"items": [track]})
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=track))
    page.route(
        "**/api/genres?details=false",
        lambda route: route.fulfill(
            json={
                "buckets": [
                    {"id": i, "name": name, "state": state}
                    for i, name, state in [
                        (1, "House", "active"),
                        (2, "Techno", "active"),
                        (3, "Retired", "retired"),
                    ]
                ],
                "concepts": [],
                "aliases": [],
                "parents": [],
            }
        ),
    )
    page.route(
        "**/api/tracks/1/genre",
        lambda route: route.fulfill(status=409, json={"detail": "Wait for the current operation"}),
    )
    page.reload()
    badge = page.locator("#detail").get_by_role("combobox", name="Edit genre: House")
    badge.click()
    expect(page.get_by_role("option", name="Retired", exact=True)).to_have_count(0)
    page.keyboard.press("Escape")
    expect(badge).to_be_focused()
    badge.press("Enter")
    page.get_by_role("option", name="Techno", exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text("Another task is running")
    expect(badge).to_be_enabled()
    expect(page.locator("#detail .track-primary-genre [data-slot=badge]")).to_have_text("House")


@pytest.mark.parametrize("reduced", [False, True])
def test_sidebar_tags_stay_with_settled_track_during_interrupted_navigation(browser_page, reduced):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    tracks = [
        {
            "track_id": tid,
            "artist": "Producer",
            "title": f"Song {tid}",
            "primary_genre": {"id": tid, "label": genre, "basis": "contextual_inference"},
        }
        for tid, genre in [(1, "House"), (2, "Techno"), (3, "Disco")]
    ]
    open_app(page, queue={"items": tracks})
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=tracks[0]))
    pending = {}
    for tid in [2, 3]:
        page.route(
            f"**/api/tracks/{tid}",
            lambda route: pending.__setitem__(int(route.request.url.rsplit("/", 1)[-1]), route),
        )
    page.reload()
    expect(
        page.locator("#detail .track-primary-genre [data-slot=badge]").filter(has_text="House")
    ).to_be_visible()
    page.locator('[data-track-id="2"]').click()
    expect(page.locator("#detail")).to_have_attribute("aria-busy", "true")
    expect(
        page.locator("#detail .track-primary-genre [data-slot=badge]").filter(has_text="House")
    ).to_be_visible()
    page.locator('[data-track-id="3"]').click()
    pending[3].fulfill(json=tracks[2])
    expect(page.locator("#detail-heading h2")).to_have_text("Song 3")
    expect(
        page.locator("#detail .track-primary-genre [data-slot=badge]").filter(has_text="Disco")
    ).to_be_visible()
    pending[2].fulfill(json=tracks[1])
    expect(page.locator("#detail-heading h2")).to_have_text("Song 3")
    expect(
        page.locator("#detail .track-primary-genre [data-slot=badge]").filter(has_text="Techno")
    ).to_have_count(0)
    expect(page.get_by_text("Genre pending", exact=True)).to_have_count(0)


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("reduced", [False, True])
def test_background_classification_reveals_only_the_final_genre(browser_page, width, reduced):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    track = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "primary_genre": None,
        "genre": "Raw provider label",
        "facts": {"genres": ["Raw set label"]},
    }
    open_app(page, queue={"items": [track]})
    stored = {"genre": None, "reads": 0}

    def read(route):
        stored["reads"] += 1
        route.fulfill(json={**track, "primary_genre": stored["genre"]})

    page.route("**/api/tracks/1", read)
    page.reload()
    page.locator(".track-select").first.click()
    expect(page.locator("#detail .detail-ready")).to_be_visible()
    slot = page.locator("#detail .track-primary-genre")
    expect(slot).to_have_css("height", "0px")
    expect(slot.locator("[data-slot=badge]")).to_have_count(0)
    expect(page.get_by_text("Raw provider label", exact=True)).to_have_count(0)
    expect(page.get_by_text("Raw set label", exact=True)).to_have_count(0)
    expect(page.get_by_role("heading", name="Set genres", exact=True)).to_have_count(0)
    page.evaluate(
        "window.genreAudio = document.querySelector('audio'); document.documentElement.style.setProperty('--motion-content', '2s'); document.documentElement.style.setProperty('--ease-standard', 'linear')"
    )
    with page.expect_response(
        lambda response: response.url.endswith("/api/tracks/1"), timeout=8000
    ):
        stored["genre"] = {"id": 2, "label": "Deep House", "basis": "contextual_inference"}
    expect(slot.locator("[data-slot=badge]")).to_have_text("Deep House")
    animation = slot.evaluate("""el => {
        const content = el.querySelector('[data-slot=collapsible-content]');
        const animations = el.getAnimations({subtree: true});
        for (const a of animations) { a.pause(); a.currentTime = 1000; }
        const result = {
            durations: animations.map(a => a.effect.getTiming().duration),
            names: animations.map(a => a.animationName),
            height: content.getBoundingClientRect().height,
            fullHeight: parseFloat(getComputedStyle(content).getPropertyValue('--radix-collapsible-content-height')),
            opacity: parseFloat(getComputedStyle(el.querySelector('[data-slot=badge]')).opacity),
        };
        for (const a of animations) a.finish();
        return result;
    }""")
    if reduced:
        # Reduced-motion CSS may expose a near-instant animation for one frame.
        assert all(duration <= 1 for duration in animation["durations"])
    else:
        assert "collapsible-down" in animation["names"]
        assert all(duration == 2000 for duration in animation["durations"])
        assert 0 < animation["height"] < animation["fullHeight"]
        assert 0 < animation["opacity"] < 1
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery")
    assert page.evaluate("document.querySelector('audio') === window.genreAudio")
    assert not page.locator("#detail").evaluate(
        "el => el.getAnimations({subtree:true}).some(a => a.id === 'track-crossfade')"
    )
    if width == 1440 and not reduced:
        page.wait_for_timeout(5500)
        assert stored["reads"] == 2


@pytest.mark.parametrize("width", [390, 1440])
def test_approved_genre_becomes_a_variant_in_one_action(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        repo = services.db.genres
        repo.bucket(conn, None, {"name": "Breakbeat"})
        source = repo.bucket(conn, None, {"name": "Breaks"})
        repo.group(conn, repo.concept(conn, "Nu Breaks"), source)
    page.reload()
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    expect(
        page.get_by_role("button", name="Included genres for Breaks", exact=True)
    ).to_be_visible()
    page.get_by_role("button", name="Included genres for Breakbeat", exact=True).click()
    page.get_by_label("Add a genre", exact=True).fill("Breaks")
    page.get_by_role("button", name="Add genre to Breakbeat", exact=True).click()
    expect(page.get_by_role("button", name="Included genres for Breaks", exact=True)).to_have_count(
        0
    )
    mappings = page.get_by_role("list", name="Genres included in Breakbeat")
    expect(mappings).to_contain_text("Breaks")
    expect(mappings).to_contain_text("Nu Breaks")
    expect(page.get_by_text("Removed genres", exact=False)).to_have_count(0)
    expect(page.get_by_role("button", name="Restore Breaks", exact=True)).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0


@pytest.mark.parametrize("width", [390, 1440])
def test_long_genre_pills_truncate_and_reveal_the_full_label(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    label = "Progressive melodic underground house with extended genre context"
    track = {
        "track_id": 1,
        "artist": "Producer",
        "title": "Discovery",
        "primary_genre": {"id": 1, "label": label, "basis": "contextual_inference"},
    }
    open_app(page, queue={"items": [track]})
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=track))
    page.reload()
    if width > 850:
        pill = page.locator(".track-row .track-genre [data-slot=badge]")
        expect(pill).to_be_visible()
        pill.hover()
        expect(page.get_by_role("tooltip")).to_have_text(label)
        page.keyboard.press("Escape")
    page.locator(".track-select").click()
    pill = page.locator("#detail").get_by_role("combobox", name=f"Edit genre: {label}")
    expect(pill).to_be_visible()
    text = pill.locator('[data-slot="badge-label"]')
    expect(text).to_have_css("white-space", "nowrap")
    expect(text).to_have_css("text-overflow", "ellipsis")
    assert text.evaluate("el => el.scrollWidth > el.clientWidth")
    assert pill.bounding_box()["height"] < 32
    pill.hover()
    expect(page.get_by_role("tooltip")).to_have_text(label)
    pill.press("Escape")
    pill.click()
    expect(page.get_by_role("listbox", name="Approved genres")).to_be_visible()
