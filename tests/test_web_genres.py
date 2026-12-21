"""Genre configuration and cached display through the real app on desktop and phone."""

from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_roundtrip import library_page as library_page
from web_helpers import open_grouping


def test_visible_reviewed_rows_request_missing_genres_and_update_in_place(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 700})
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
    expect(spinner).to_be_visible()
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


def test_personal_genres_drafts_relationships_and_cached_track_tag(library_page):
    page, services = library_page
    with services.db.connect() as conn:
        policy = services.db.genres.policy(conn).model_dump() | {"minimum_recordings": 7}
        services.db.settings.put(conn, "genre_policy", policy)
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge genres")
    expect(page.get_by_role("heading", name="Merge genres", exact=True)).to_be_visible()
    expect(page.get_by_label("Minimum artists", exact=True)).not_to_be_visible()
    page.get_by_label("New genre", exact=True).fill("Dance")
    page.get_by_role("tab", name="Discovery", exact=True).click()
    open_grouping(page, "Merge genres")
    expect(page.get_by_label("New genre", exact=True)).to_have_value("Dance")
    page.get_by_role("button", name="Add genre", exact=True).click()
    expect(page.get_by_label("New genre", exact=True)).to_have_value("")
    expect(page.get_by_role("button", name="Included genres for Dance", exact=True)).to_be_visible()
    page.get_by_label("Add a genre", exact=True).fill("Dance music")
    page.get_by_role("tab", name="Discovery", exact=True).click()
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
    variants = page.get_by_role("list", name="Genres included in Dance")
    expect(variants.locator("[data-genre-tag]")).to_have_text("Dance music")
    bucket = page.get_by_role("button", name="Included genres for Dance", exact=True)
    expect(bucket.locator("[data-genre-tag]")).to_have_text("Dance")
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
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 390, "height": 1000})
    # Wait for the phone shell before expanding the newly mounted sections.
    expect(page.get_by_role("button", name="Back to settings")).to_be_visible()
    open_grouping(page, "Merge genres")
    page.get_by_role("button", name="Remove genre Dancefloor", exact=True).click()
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    expect(page.get_by_text("Dancefloor removed", exact=True)).to_be_visible()
    page.get_by_role("button", name="Back to settings").click()
    page.get_by_role("button", name="Discovery", exact=True).click()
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
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    with services.db.read() as conn:
        tid = conn.execute("SELECT id FROM tracks ORDER BY id LIMIT 1").fetchone()[0]
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0
    services.tracks_genre(tid, data["buckets"][0]["id"])
    page.goto("http://crate.test/?view=queue#token=fixture")
    page.locator(".track-row").first.click()
    expect(page.get_by_role("button", name="Edit genre: Dancefloor")).to_have_text("Dancefloor")
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0


def test_sidebar_genre_replacement_round_trip(library_page):
    page, services = library_page
    page.set_viewport_size({"width": 390, "height": 1000})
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
    badge = page.locator("#sheet-embed").get_by_role("button", name="Edit genre: House")
    expect(badge).to_be_visible()
    expect(badge.locator("[data-genre-tag]")).to_have_text("House")
    bounds = badge.bounding_box()
    assert bounds["width"] >= 44 and bounds["height"] >= 44
    expect(page.locator(".track-row").get_by_role("combobox")).to_have_count(0)
    badge.click()
    picker = page.get_by_role("dialog", name="Track genre")
    expect(picker).to_be_visible()
    expect(page.locator('[role="dialog"]')).to_have_count(1)
    expect(page.locator("#sheet-embed")).to_be_hidden()
    expect(picker.get_by_role("textbox", name="Search genres")).not_to_be_focused()
    active = picker.get_by_role("button", name="House", exact=True)
    expect(active).to_have_attribute("aria-pressed", "true")
    expect(active.locator("[data-genre-tag]")).to_have_text("House")
    choice = picker.get_by_role("button", name="Techno", exact=True)
    expect(choice.locator("[data-genre-tag]")).to_have_text("Techno")
    picker.get_by_role("textbox", name="Search genres").fill("Tech")
    expect(picker.get_by_role("button", name="House", exact=True)).to_have_count(0)
    choice.click()
    expect(picker).not_to_be_visible()
    updated = page.locator("#sheet-embed").get_by_role("button", name="Edit genre: Techno")
    expect(updated).to_be_enabled()
    expect(updated).to_be_focused()
    expect(updated.locator("[data-genre-tag]")).to_have_text("Techno")
    expect(page.locator('.track-row[data-media-card="cover"] .track-genre')).to_have_count(0)
    page.reload()
    expect(
        page.locator("#sheet-embed").get_by_role("button", name="Edit genre: Techno")
    ).to_be_visible()
    after = services.queue_list(100, offline=True)
    assert [(t["track_id"], t["score"]) for t in before["items"]] == [
        (t["track_id"], t["score"]) for t in after["items"]
    ]
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0
    assert services.tracks_show(tid)["primary_genre"]["id"] == techno
    page.get_by_role("button", name="Close", exact=True).click()
    # The genre is a detail on phones and a visible column on desktop.
    page.set_viewport_size({"width": 1900, "height": 1000})
    genre = page.locator(".track-row").filter(has=page.locator(f'[data-track-id="{tid}"]'))
    expect(genre.locator(".track-genre")).to_be_visible()
    expect(genre.locator(".track-genre [data-genre-tag]")).to_have_text("Techno")
    page.set_viewport_size({"width": 390, "height": 1000})
    expect(page.locator('.track-row[data-media-card="cover"]').first).to_be_visible()
    if (
        page.get_by_role("button", name="Toggle track filters").get_attribute("aria-expanded")
        != "true"
    ):
        page.get_by_role("button", name="Toggle track filters").click()
    page.get_by_role("button", name="Filter genres", exact=True).click()
    techno_option = page.get_by_role("option", name="Techno", exact=True)
    expect(techno_option.locator("[data-genre-tag]")).to_have_text("Techno")
    techno_option.click()
    chip = page.get_by_role("button", name="Remove Techno filter", exact=True)
    expect(chip).to_have_attribute("data-genre-tag", "true")
    expect(page.locator(".track-row")).to_have_count(1)
    page.locator(f'[data-track-id="{tid}"]').click()
    page.locator("#sheet-embed").get_by_role("button", name="Edit genre: Techno").click()
    picker.get_by_role("button", name="House", exact=True).click()
    expect(picker).not_to_be_visible()
    page.get_by_role("button", name="Close", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_long_genre_pills_truncate_and_reveal_the_full_label(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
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
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 320, "height": 640})
    page.get_by_role("button", name="Track details: Discovery", exact=True).click()
    sheet = page.get_by_role("main", name="Track details", exact=True)
    edit = sheet.get_by_role("button", name=f"Edit genre: {label}", exact=True)
    expect(edit).to_be_in_viewport(ratio=1)
    tag = edit.locator("[data-genre-tag]")
    expect(tag).to_have_text(label)
    assert tag.locator('[data-slot="badge-label"]').evaluate(
        "text => text.scrollWidth <= text.clientWidth && text.scrollHeight <= text.clientHeight"
    )
    assert edit.evaluate("button => button.scrollWidth <= button.clientWidth")
    assert sheet.evaluate("node => node.scrollWidth <= node.clientWidth")
    edit.press("Enter")
    expect(page.get_by_role("dialog", name="Track genre")).to_be_visible()
    page.keyboard.press("Escape")
    expect(edit).to_be_focused()
    expect(tag).to_have_css("outline-style", "solid")
    assert tag.evaluate("""tag => {
        const style = getComputedStyle(tag);
        const ring = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
        const box = tag.getBoundingClientRect();
        for (let el = tag.parentElement; el; el = el.parentElement) {
            const rect = el.getBoundingClientRect();
            const {overflowX, overflowY} = getComputedStyle(el);
            if (overflowX !== 'visible' &&
                (box.left - ring < rect.left || box.right + ring > rect.right)) return false;
            if (overflowY !== 'visible' &&
                (box.top - ring < rect.top || box.bottom + ring > rect.bottom)) return false;
        }
        return ring > 0;
    }""")
