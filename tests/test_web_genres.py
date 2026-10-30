"""Genre configuration and cached display through the real app on desktop and phone."""

from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_roundtrip import library_page as library_page


@pytest.mark.parametrize("width", [390, 1440])
def test_genre_filter_reads_saved_tags_and_survives_navigation_without_replacing_audio(
    library_page, width
):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        bid = services.db.genres.bucket(conn, None, {"name": "House"})
        tid = conn.execute("SELECT id FROM tracks WHERE title='First'").fetchone()[0]
        services.db.genres.assign(conn, [tid], bid, "exact_provider_bucket", {})
    page.reload()
    expect(page.get_by_role("combobox", name="Filter by genre")).to_be_visible()
    page.evaluate("window.filterAudio = document.querySelector('audio')")
    page.get_by_role("combobox", name="Filter by genre").click()
    page.get_by_role("option", name="House", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("First")
    assert page.evaluate("document.querySelector('audio') === window.filterAudio")
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    page.get_by_role("tab", name="Current", exact=True).click()
    expect(page.get_by_role("combobox", name="Filter by genre")).to_have_text("House")
    expect(page.locator(".track-row")).to_have_count(1)
    page.get_by_role("combobox", name="Filter by genre").click()
    page.get_by_role("option", name="No genre yet", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("Second")
    page.get_by_role("combobox", name="Filter by genre").click()
    page.get_by_role("option", name="All genres", exact=True).click()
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
    page.get_by_role("tab", name="Genres", exact=True).click()
    expect(page.get_by_role("heading", name="Approved genres", exact=True)).to_be_visible()
    expect(page.get_by_label("Minimum artists", exact=True)).not_to_be_visible()
    page.get_by_label("New genre", exact=True).fill("Dance")
    page.get_by_role("tab", name="Discovery", exact=True).click()
    page.get_by_role("tab", name="Genres", exact=True).click()
    expect(page.get_by_label("New genre", exact=True)).to_have_value("Dance")
    page.get_by_role("button", name="Add genre", exact=True).click()
    expect(page.get_by_label("New genre", exact=True)).to_have_value("")
    expect(page.get_by_role("button", name="Variants for Dance", exact=True)).to_be_visible()
    page.get_by_label("Add a variant", exact=True).fill("Dance music")
    page.get_by_role("tab", name="Discovery", exact=True).click()
    page.get_by_role("tab", name="Genres", exact=True).click()
    page.get_by_role("button", name="Variants for Dance", exact=True).click()
    expect(page.get_by_label("Add a variant", exact=True)).to_have_value("Dance music")
    page.get_by_role("button", name="Add variant to Dance", exact=True).click()
    expect(page.get_by_role("list", name="Variants mapped to Dance")).to_contain_text("Dance music")
    expect(page.get_by_role("button", name="Variants for Dance", exact=True)).to_contain_text(
        "1 variant"
    )
    expect(page.get_by_label("Search genres and variants")).to_have_count(0)
    expect(page.get_by_label("Meaning for you", exact=True)).to_have_count(0)
    page.get_by_label("Genre name", exact=True).fill("Dancefloor")
    page.get_by_label("Genre name", exact=True).press("Tab")
    expect(page.get_by_role("button", name="Variants for Dancefloor", exact=True)).to_be_visible()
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
    page.get_by_role("tab", name="Discovery", exact=True).click()
    page.get_by_role("button", name="Undo", exact=True).click()
    page.get_by_role("tab", name="Genres", exact=True).click()
    expect(page.get_by_role("button", name="Variants for Dancefloor", exact=True)).to_be_visible()
    page.get_by_role("button", name="Remove genre Dancefloor", exact=True).click()
    expect(page.get_by_role("button", name="Variants for Dancefloor", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Removed genres (1)", exact=True)).to_have_count(0)
    expect(page.get_by_text("Dancefloor removed", exact=True)).to_be_visible()
    page.locator("[data-slot=toast-close]").click()
    page.get_by_label("New genre", exact=True).fill("Dancefloor")
    page.get_by_role("button", name="Add genre", exact=True).click()
    expect(page.get_by_role("list", name="Variants mapped to Dancefloor")).to_contain_text(
        "Dance music"
    )
    page.get_by_role("button", name="Remove variant Dance music", exact=True).click()
    expect(page.get_by_role("list", name="Variants mapped to Dancefloor")).not_to_contain_text(
        "Dance music"
    )
    page.get_by_role("button", name="Undo", exact=True).click()
    expect(page.get_by_role("list", name="Variants mapped to Dancefloor")).to_contain_text(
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
    page.get_by_role("tab", name="Genres", exact=True).click()
    trigger = page.get_by_role("button", name="Variants for House", exact=True)
    expect(trigger).to_contain_text("3 variants")
    trigger.click()
    expect(page.get_by_role("group", name="Actions for House", exact=True)).to_be_visible()
    mappings = page.get_by_role("list", name="Variants mapped to House")
    expect(mappings).to_contain_text("Deep House")
    expect(mappings).to_contain_text("deep-house")
    expect(mappings).to_contain_text("house music")
    expect(mappings).not_to_contain_text("Pop")
    evidence = Path(__file__).parents[1] / ".local" / "genre-ui-settings"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / f"variants-{width}.png"), animations="disabled")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="Remove variant house music", exact=True).click()
    expect(mappings).not_to_contain_text("house music")
    page.get_by_role("button", name="Remove variant Deep House", exact=True).click()
    expect(trigger).to_contain_text("0 variants")
    assert not services.genres_list()["concepts"][0]["bucket_id"]


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("reduced", [False, True])
@pytest.mark.parametrize("tagged", [False, True])
def test_sidebar_tags_are_display_only_with_shared_skeletons(browser_page, width, reduced, tagged):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    track = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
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
    page.get_by_role("tab", name="Genres", exact=True).click()
    expect(page.get_by_role("button", name="Variants for Breaks", exact=True)).to_be_visible()
    page.get_by_role("button", name="Variants for Breakbeat", exact=True).click()
    page.get_by_label("Add a variant", exact=True).fill("Breaks")
    page.get_by_role("button", name="Add variant to Breakbeat", exact=True).click()
    expect(page.get_by_role("button", name="Variants for Breaks", exact=True)).to_have_count(0)
    mappings = page.get_by_role("list", name="Variants mapped to Breakbeat")
    expect(mappings).to_contain_text("Breaks")
    expect(mappings).to_contain_text("Nu Breaks")
    expect(page.get_by_text("Removed genres", exact=False)).to_have_count(0)
    expect(page.get_by_role("button", name="Restore Breaks", exact=True)).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0
