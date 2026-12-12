"""People, tuning and activity flows with local request doubles and no external side effects."""

import json
import re
from urllib.parse import parse_qs, urlparse

import pytest
from conftest import choose_setting
from playwright.sync_api import expect
from web_helpers import (
    PreparedDigDouble,
    choose,
    fulfil_disabled_download_stream,
    fulfil_owner_auth,
    fulfil_web_asset,
)


@pytest.fixture
def app_page(browser_page):
    return browser_page


def mock_app(page):
    data = {
        "prefs": {"dj": None, "producer": "less"},
        "calls": [],
        "runs": [],
        "settings": {
            "intent_weight": 1.7,
            "freshness_weight": 0.37,
            "freshness_half_life_days": 90,
            "search_target_exploration_share": 0.2,
        },
        "hold_settings": False,
        "held": [],
    }
    item = {"track_id": 1, "artist": "Both", "title": "Discovery", "facts": {}, "links": []}

    def route(request):
        if fulfil_owner_auth(request):
            return
        url = urlparse(request.request.url)
        path, method, query = url.path, request.request.method, parse_qs(url.query)
        # These scenarios assert taste/discovery writes; artwork is covered separately.
        if (
            path == "/api/runs"
            and method == "POST"
            and json.loads(request.request.post_data)["kind"] == "artwork-enrich"
        ):
            request.fulfill(json={"id": 0, "kind": "artwork-enrich", "status": "done"})
            return
        data["calls"].append((method, path, request.request.post_data))
        body, status = {}, 200
        if not path.startswith("/api/"):
            fulfil_web_asset(request)
            return
        if path == "/api/downloads/events":
            fulfil_disabled_download_stream(request)
            return
        if path == "/api/queue":
            body = {"items": [item], "notes": []}
        elif path == "/api/tracks/1":
            body = {**item, "appearances": []}
        elif path == "/api/status":
            body = {"next_steps": [], "judge": {"enabled": False, "ready": False}}
        elif path == "/api/genres" and method == "GET":
            body = {"buckets": []}
        elif path == "/api/names" and method == "GET":
            body = {"items": [], "people": [], "track_counts": {}}
        elif path == "/api/people":
            role = query["role"][0]
            body = {
                "items": [
                    {
                        "person_id": 1,
                        "name": "Both",
                        "role": role,
                        "preference": data["prefs"][role],
                        "liked_tracks": 2,
                        "owned_tracks": 3,
                        "tracklists": 4,
                    }
                ],
                "total": 1,
                "limit": 30,
                "offset": 0,
            }
        elif path == "/api/people/1":
            body = {
                "person_id": 1,
                "name": "Both",
                "role": "dj",
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        elif path == "/api/prefs":
            if method == "PUT":
                change = json.loads(request.request.post_data)
                data["prefs"][change["role"]] = change["preference"]
            elif method == "DELETE":
                data["prefs"][query["role"][0]] = None
            body = [
                {"name": "Both", "role": role, "preference": pref}
                for role, pref in data["prefs"].items()
                if pref
            ]
        elif path == "/api/tracklists/fetch":
            body = {
                "sources": {
                    "test": {
                        "label": "Test source",
                        "stop_after": 1,
                        "selection": {"method": "deterministic"},
                        "plan": [
                            {
                                "name": "Both",
                                "preference": data["prefs"]["dj"],
                                "tracklists": 4,
                                "good_finds": 2,
                                "pool": "yield",
                            }
                        ],
                    }
                }
            }
        elif path == "/api/people/search":
            body = {"items": [{"name": "Both", "person_id": 1}], "errors": []}
        elif path == "/api/people/history":
            body = {"items": [], "total": 0}
        elif path.startswith("/api/affinities/"):
            body = {
                "person_id": int(path.rsplit("/", 1)[-1]),
                "name": "Both",
                "roles": {
                    role: {
                        "value": data.get("affinity_values", {}).get(role, 0.0),
                        "automatic": 0.0,
                        "adjustment": 0.0,
                    }
                    for role in ("producer", "selector")
                },
            }
        elif path == "/api/settings":
            if method == "PATCH":
                change = json.loads(request.request.post_data)
                if change.get("search_target_exploration_share") == 0.4:
                    status, body = 422, {"detail": "Choose a larger value for this fixture"}
                else:
                    data["settings"].update(change)
                    body = data["settings"]
            elif data["hold_settings"]:
                data["held"].append(request)
                return
            else:
                body = data["settings"]
        elif path == "/api/collection-hosts":
            body = {"hosts": [], "local_collections": [], "installers": []}
        elif path == "/api/integrations":
            body = [
                {
                    "kind": "provider",
                    "name": "tidal",
                    "label": "Tidal",
                    "enabled": True,
                    "capabilities": ["login"],
                    "hints": [],
                }
            ]
        elif path == "/api/assessments":
            body = {}
        elif path == "/api/artwork":
            body = {"items": [], "people": []}
        elif path == "/api/runs":
            if method == "POST":
                change = json.loads(request.request.post_data)
                body = {
                    "id": len(data["runs"]) + 1,
                    "kind": change["kind"],
                    "status": "done",
                    "started_at": "2026-10-16",
                    "events": [],
                }
                if change["kind"] == "integrations-login":
                    body["status"] = "running"
                    body["events"] = [
                        {
                            "event": "login",
                            "message": "Open https://login.example/device (code ABCD)",
                        }
                    ]
                data["runs"].append(body)
            else:
                body = data["runs"]
        elif path.startswith("/api/runs/"):
            body = data["runs"][int(path.rsplit("/", 1)[-1]) - 1]
        else:
            raise AssertionError(f"Unexpected request: {method} {path}")
        request.fulfill(status=status, json=body)

    page.route("**/*", route)
    data["dig"] = PreparedDigDouble(
        page,
        [{"name": "Both", "person_id": 1}],
        record=lambda method, path, body: data["calls"].append((method, path, body)),
    )
    page.goto("http://crate.test/?view=queue#token=fixture-only")
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    return data


def test_sign_in_guidance_uses_connection_toast_and_clears_after_completion(app_page):
    data = mock_app(app_page)
    checks = []

    def check(route):
        checks.append(route.request.method)
        route.fulfill(json={"status": "done", "message": "Account verified."})

    app_page.route("**/api/integrations/provider/tidal/check", check)
    app_page.get_by_role("button", name="Settings", exact=True).click()
    app_page.get_by_role("tab", name="Connections", exact=True).click()

    app_page.get_by_role("button", name="Sign in to Tidal").click()
    link = app_page.get_by_role("link", name="Open sign-in", exact=True)
    expect(link).to_have_attribute("href", "https://login.example/device")
    expect(app_page.get_by_role("button", name="Cancel Tidal sign-in")).to_be_visible()
    expect(app_page.locator("#run")).to_have_count(0)
    sign_ins = [run for run in data["runs"] if run["kind"] == "integrations-login"]
    assert len(sign_ins) == 1
    sign_ins[0].update(status="done", result={"logged_in": True})
    expect(link).to_have_count(0)
    expect(app_page.get_by_text("Tidal connected.", exact=True)).to_be_visible()
    assert checks == ["POST"]


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("genres", [[], ["Bass House", "Garage", "House"]])
def test_profile_collection_genre_tags_use_details_without_a_biography(app_page, width, genres):
    app_page.set_viewport_size({"width": width, "height": 900})
    mock_app(app_page)
    app_page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "role": "dj",
                "genre_tags": genres,
                "affinities": {
                    "person_id": 1,
                    "name": "Both",
                    "roles": {
                        role: {"value": 0, "automatic": 0, "adjustment": 0}
                        for role in ("producer", "selector")
                    },
                    "collection_song_count": 3,
                    "average_plays_per_song": 0,
                    "applied": False,
                },
                "collection": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
            }
        ),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    section = app_page.get_by_role("region", name="Genres", exact=True)
    if not genres:
        expect(section).to_have_count(0)
        return
    expect(section.get_by_role("listitem")).to_have_text(genres)
    expect(section.get_by_role("heading", name="Genres", exact=True)).to_be_visible()
    genres_box = section.bounding_box()
    reviews_box = app_page.locator(".profile-facts dl").bounding_box()
    assert (
        genres_box["x"] + genres_box["width"] <= reviews_box["x"]
        or genres_box["y"] + genres_box["height"] <= reviews_box["y"]
    )
    assert section.evaluate("el => Boolean(el.closest('.profile-details'))")
    expect(app_page.locator(".profile-biography")).to_have_count(0)
    assert app_page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_tuning_preserves_custom_values_and_reconciles_validation_error(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="Settings", exact=True).click()
    expect(app_page.get_by_role("combobox")).to_have_count(0)
    expect(app_page.get_by_label("Your notes", exact=True)).to_have_count(0)
    expect(app_page.locator("#workspace")).not_to_contain_text("Rolling tracks")
    assert data["settings"]["intent_weight"] == 1.7
    assert data["settings"]["freshness_weight"] == 0.37
    app_page.route(
        "**/api/settings",
        lambda r: (
            r.fulfill(status=422, json={"detail": "Please try another preference"})
            if r.request.method == "PATCH"
            else r.fallback()
        ),
    )
    field = app_page.locator('[data-setting="popularity_preference"]')
    choice = field.get_by_role("radio", name="Prefer", exact=True)
    choose_setting(app_page, "Popularity", "Prefer")
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Please try another preference"
    )
    expect(choice).to_be_checked()
    expect(
        app_page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-action"]')
    ).to_be_visible()
    app_page.get_by_role("tab", name="Connections", exact=True).click()
    app_page.get_by_role("tab", name="General", exact=True).click()
    expect(choice).to_be_checked()
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Please try another preference"
    )
    app_page.unroute("**/api/settings")
    with app_page.expect_response(lambda r: r.request.method == "PATCH"):
        app_page.locator(
            '[data-slot="toast"][data-type="error"] [data-slot="toast-action"]'
        ).click()
    expect(field).to_have_attribute("aria-busy", "false")
    expect(
        app_page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-action"]')
    ).to_have_count(0)
    assert data["settings"]["popularity_preference"] == 0.5


def test_late_tuning_response_does_not_replace_people_view(app_page):
    data = mock_app(app_page)
    data["hold_settings"] = True
    app_page.get_by_role("button", name="Settings", exact=True).click()
    expect(app_page.locator("#workspace")).to_contain_text("Loading settings")
    app_page.get_by_role("button", name="Artists", exact=True).click()
    expect(
        app_page.get_by_role("button", name="Increase Selector affinity for Both", exact=True)
    ).to_be_visible()
    assert data["held"]
    for request in data["held"]:
        request.fulfill(json=data["settings"])
    expect(app_page.locator("#heading")).to_have_text("Artists")
    expect(
        app_page.get_by_role("button", name="Increase Selector affinity for Both", exact=True)
    ).to_be_visible()
    expect(app_page.get_by_role("button", name="Save your notes", exact=True)).to_have_count(0)


def test_settings_tab_keyboard_routes_and_preserves_selection(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="Settings", exact=True).click()
    taste = app_page.get_by_role("tab", name="General", exact=True)
    taste.focus()
    app_page.keyboard.press("End")
    expect(app_page.get_by_role("tab", name="Activity", exact=True)).to_be_focused()
    expect(app_page.locator("#heading")).to_have_text("Activity")
    app_page.reload()
    expect(app_page.get_by_role("tab", name="Activity", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    app_page.get_by_role("tab", name="General", exact=True).click()
    with app_page.expect_response(lambda r: r.request.method == "PATCH"):
        choose_setting(app_page, "Popularity", "Prefer")
    expect(taste).to_have_attribute("aria-selected", "true")
    app_page.locator("#heading").click()
    app_page.keyboard.press("?")
    expect(app_page).to_have_url("http://crate.test/?view=discovery")
    expect(app_page.get_by_role("heading", name="Keyboard shortcuts")).to_be_visible()
    expect(app_page.locator(".shortcut-list dt")).to_have_count(5)
    expect(app_page.locator(".shortcut-list")).not_to_contain_text("Esc")
    expect(app_page.locator(".shortcut-list dt").nth(1)).to_have_text("↑ ↓")
    expect(app_page.locator(".shortcut-list")).not_to_contain_text("?")
    expect(app_page.get_by_role("heading", name="Playback", exact=True)).to_have_count(0)
    expect(app_page.get_by_role("tab", name="Shortcuts", exact=True)).to_have_count(0)
    expect(taste).to_have_attribute("aria-selected", "true")
    expect(app_page.get_by_role("radio", name="Prefer", exact=True)).to_be_checked()
    writes = [json.loads(body) for method, _, body in data["calls"] if method == "PATCH"]
    assert writes == [{"popularity_preference": 0.5}]
    expect(app_page.get_by_role("button", name="Save", exact=True)).to_have_count(0)


def test_autosave_flushes_edit_made_during_request_even_after_navigation(app_page):
    data = mock_app(app_page)
    held = []

    def hold_first(route):
        if route.request.method == "PATCH" and not held:
            held.append(route)
        else:
            route.fallback()

    app_page.route("**/api/settings", hold_first)
    app_page.get_by_role("button", name="Settings", exact=True).click()
    field = app_page.locator('[data-setting="popularity_preference"]')
    choose_setting(app_page, "Popularity", "Prefer")
    expect(field).to_have_attribute("aria-busy", "true")
    choose_setting(app_page, "Popularity", "Strongly prefer")
    app_page.get_by_role("tab", name="Activity", exact=True).click()
    data["settings"]["popularity_preference"] = 0.5
    with app_page.expect_request(
        lambda r: r.method == "PATCH" and r.post_data_json == {"popularity_preference": 1}
    ):
        held[0].fulfill(json=data["settings"])
    app_page.get_by_role("tab", name="General", exact=True).click()
    expect(field.get_by_role("radio", name="Strongly prefer", exact=True)).to_be_checked()
    assert data["settings"]["popularity_preference"] == 1


@pytest.mark.parametrize("width", [2135, 1440, 1024, 390])
def test_artist_skeletons_follow_directory_and_profile_layouts(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 844})
    mock_app(app_page)
    held = []
    app_page.route("**/api/people?*", lambda route: held.append(route))
    app_page.get_by_role("button", name=re.compile("^(Artists|People)$"), exact=True).click()
    loading = app_page.get_by_role("status", name="Loading artists", exact=True)
    expect(loading).to_be_visible()
    expect(loading.locator(".person-row")).to_have_count(6)
    expect(loading.locator(".people-grid")).to_have_attribute("aria-hidden", "true")
    card = loading.locator(".person-row").first
    identity = card.locator(".person-identity").bounding_box()
    controls = card.locator(".person-preference").bounding_box()
    tags = card.locator(".profile-genre-tags")
    expect(tags.locator("li")).to_have_count(4)
    assert tags.bounding_box()["y"] >= (
        card.locator(".artist-affinities").bounding_box()["y"]
        + card.locator(".artist-affinities").bounding_box()["height"]
    )
    assert abs(card.locator(".person-genres").bounding_box()["x"] - controls["x"]) < 1
    if width == 390:
        assert controls["y"] >= identity["y"] + identity["height"]
    else:
        assert controls["x"] >= identity["x"] + identity["width"]
        assert abs(controls["y"] - identity["y"]) < 1
    assert card.locator('[data-slot="skeleton"]').first.evaluate(
        "el => parseFloat(getComputedStyle(el).animationDuration) < 0.001"
    )
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    held.pop().fulfill(
        json={
            "items": [{"person_id": 1, "name": "Both"}],
            "total": 1,
        }
    )
    expect(loading).to_have_count(0)
    profiles = []
    app_page.route("**/api/people/1?*", lambda route: profiles.append(route))
    # Intent starts one cache-only read before navigation; clicking reuses that request.
    with app_page.expect_request("**/api/people/1?*"):
        app_page.get_by_role("button", name="Both", exact=True).focus()
    expect(app_page.locator(".person-row")).to_be_visible()
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.get_by_role("status", name="Loading artist profile")).to_be_visible()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    assert len(profiles) == 1
    expect(app_page.locator(".profile-heading .profile-hero-image")).to_be_visible()
    expect(app_page.locator(".profile-loading .profile-details")).to_be_visible()
    profile_identity = app_page.locator(".profile-loading .profile-hero-identity")
    profile_links = profile_identity.locator(".profile-links")
    expect(profile_links.locator('[data-slot="skeleton"]')).to_have_count(2)
    expect(app_page.locator(".profile-loading .profile-details .profile-links")).to_have_count(0)
    links_box = profile_links.bounding_box()
    name_box = profile_identity.locator("h1").bounding_box()
    assert links_box["y"] + links_box["height"] <= name_box["y"]
    for icon in profile_links.locator('[data-slot="skeleton"]').all():
        icon_box = icon.bounding_box()
        assert icon_box["width"] == icon_box["height"] == 36
    skeleton_columns = {
        section: app_page.locator(f".profile-loading .profile-{section}").bounding_box()
        for section in ("portrait", "details", "facts", "controls")
    }
    expect(app_page.locator(".profile-sections .profile-section")).to_have_count(3)
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # Navigation remains available while a slow profile request is in flight.
    app_page.get_by_role("button", name="Back", exact=True).click()
    expect(app_page.get_by_role("button", name="Both", exact=True)).to_be_visible()
    profiles.pop().fulfill(
        json={
            "person_id": 1,
            "name": "Both",
            "artwork": [{"provider": "tidal", "biography": "A producer and DJ. " * 40}],
            "collection": {"items": [], "total": 0},
            "recommendations": {"items": [], "total": 0},
            "tracklists": {"items": [], "total": 0},
        }
    )
    expect(app_page.locator(".person-profile")).to_have_count(0)
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    expect(app_page.get_by_role("status", name="Loading artist profile")).to_have_count(0)

    for section, skeleton_box in skeleton_columns.items():
        loaded_box = app_page.locator(f".profile-heading .profile-{section}").bounding_box()
        assert abs(loaded_box["x"] - skeleton_box["x"]) < 1
        assert abs(loaded_box["width"] - skeleton_box["width"]) < 1


def test_cached_profile_stays_visible_when_background_refresh_fails(app_page):
    mock_app(app_page)
    app_page.clock.install()
    requests = []

    def profile(route):
        requests.append(route)
        if len(requests) > 1:
            route.fulfill(status=503, json={"detail": "Temporarily unavailable"})
        else:
            route.fulfill(
                json={
                    "person_id": 1,
                    "name": "Both",
                    "role": "dj",
                    "collection": {"items": [], "total": 0},
                    "recommendations": {"items": [], "total": 0},
                    "tracklists": {"items": [], "total": 0},
                }
            )

    app_page.route("**/api/people/1?*", profile)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    app_page.get_by_role("button", name="Back", exact=True).click()
    app_page.clock.fast_forward(31_000)
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_be_visible()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    expect(app_page.locator(".profile-sections .profile-section")).to_have_count(3)


@pytest.mark.parametrize("width", [2136, 1440, 1024, 390])
def test_people_directory_keeps_preferences_and_profile_navigation(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 844})
    data = mock_app(app_page)
    app_page.route(
        "**/api/people?*",
        lambda r: r.fulfill(
            json={
                "items": [
                    {
                        "person_id": 1,
                        "name": "Both",
                        "collection_tracks": 3,
                        "owned_productions": 2,
                        "tracklists": 3,
                        "liked_tracks": 5,
                        "search_waits": [
                            {"source": "1001tracklists", "until": "2026-10-29T17:46:35Z"}
                        ],
                    }
                ],
                "total": 1,
                "limit": 30,
                "offset": 0,
            }
        ),
    )
    app_page.route(
        "**/api/people/1?*",
        lambda r: r.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "role": "dj",
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    row = app_page.locator(".person-row")
    expect(row).to_have_count(1)
    expect(row.locator(".artist-affinities")).to_be_visible()
    expect(row.get_by_role("combobox")).to_have_count(0)
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    app_page.get_by_role("button", name="Back", exact=True).click()
    expect(row.locator(".artist-affinities")).to_be_visible()
    app_page.get_by_role("button", name="Both", exact=True).focus()
    app_page.keyboard.press("Enter")
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    assert all(method == "GET" for method, _, _ in data["calls"])


@pytest.mark.parametrize("width", [320, 390])
def test_mobile_artist_skeleton_matches_compact_card(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    mock_app(page)
    held = []
    page.route("**/api/people?*", lambda route: held.append(route))
    page.get_by_role("button", name="Artists", exact=True).click()
    loading = page.get_by_role("status", name="Loading artists", exact=True)
    expect(loading).to_be_visible()
    card = loading.locator(".person-row").first
    selectors = [".person-name", ".person-add-skeleton", ".person-identity", ".person-preference"]
    before = [card.locator(selector).bounding_box() for selector in selectors]
    keys = [cell.bounding_box() for cell in card.locator("dt").all()]
    values = [cell.bounding_box() for cell in card.locator("dd").all()]
    bounds = card.bounding_box()
    control_placeholders = card.locator(".artist-affinity > span [data-slot='skeleton']").all()
    assert len(control_placeholders) == 4
    boxes = [placeholder.bounding_box() for placeholder in control_placeholders]
    assert all(box["width"] <= 16 and box["height"] <= 16 for box in boxes)
    assert boxes[2]["y"] > boxes[0]["y"] + boxes[0]["height"]
    assert abs(before[1]["y"] - bounds["y"] - 16) < 1
    assert abs(before[0]["y"] - before[1]["y"]) < 1
    assert keys[1]["x"] > values[0]["x"]
    for route in held:
        route.fulfill(
            json={
                "items": [
                    {
                        "person_id": 1,
                        "name": "Both",
                        "collection_tracks": 3,
                        "search_waits": [{"source": "test", "until": "2026-11-05T00:00:00Z"}],
                        "genre_tags": ["Dance"],
                        "affinities": {
                            "person_id": 1,
                            "name": "Both",
                            "roles": {
                                role: {"value": 0, "automatic": 0, "adjustment": 0}
                                for role in ["producer", "selector"]
                            },
                        },
                    }
                ],
                "total": 1,
            }
        )
    expect(loading).to_have_count(0)
    card = page.locator(".person-row").first
    selectors[1] = ".person-add"
    after = [card.locator(selector).bounding_box() for selector in selectors]
    for placeholder, content in zip(before, after, strict=True):
        for dimension in ("x", "y", "height"):
            assert abs(placeholder[dimension] - content[dimension]) < 1, (dimension, before, after)
    for selector, placeholders in [("dt", keys), ("dd", values)]:
        for cell, placeholder in zip(card.locator(selector).all(), placeholders, strict=True):
            assert abs(cell.bounding_box()["x"] - placeholder["x"]) < 1
    assert card.evaluate("el => el.scrollWidth <= el.clientWidth")


@pytest.mark.parametrize("width", [2700, 2136, 1600, 1440, 1024, 390])
def test_artist_cards_match_history_layout_and_add_to_next_dig(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 1000})
    data = mock_app(app_page)
    app_page.route(
        "**/api/people?*",
        lambda route: route.fulfill(
            json={
                "items": [
                    {
                        "person_id": index,
                        "name": name,
                        "collection_tracks": 3,
                        "search_waits": [{"source": "test", "until": "2026-11-02T15:09:00Z"}],
                        "genre_tags": ["Dance", "Bass House", "Drum & Bass", "Garage", "Techno"]
                        if index == 1
                        else [],
                        "affinities": {
                            "person_id": index,
                            "name": name,
                            "roles": {
                                role: {"value": 0.2, "automatic": 0.2, "adjustment": 0}
                                for role in ["producer", "selector"]
                            },
                        },
                    }
                    for index, name in enumerate(["Both", "Fisher", "Third"], 1)
                ],
                "total": 3,
            }
        ),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    cards = app_page.locator(".person-row")
    expect(cards).to_have_count(3)
    first, second, third = [cards.nth(index).bounding_box() for index in range(3)]
    if width >= 1600:
        assert abs(first["y"] - second["y"]) < 1
        assert second["x"] > first["x"] + first["width"]
        assert third["y"] >= first["y"] + first["height"]
    else:
        assert second["y"] >= first["y"] + first["height"]
    card = cards.first
    tags = card.get_by_role("list", name="Genres", exact=True)
    expect(card.locator(".person-genres > span")).to_have_text("Genres:")
    expect(card.locator(".artist-affinity > span")).to_have_text(["Producer:", "Selector:"])
    labels = card.locator(".artist-affinity > span").all()
    metadata = card.locator(".person-metadata dt").all()
    if width >= 1440:
        for label, fact in zip(labels, metadata, strict=False):
            label_box, fact_box = label.bounding_box(), fact.bounding_box()
            assert (
                abs(
                    (label_box["y"] + label_box["height"] / 2)
                    - (fact_box["y"] + fact_box["height"] / 2)
                )
                < 1
            )

    items = tags.get_by_role("listitem")
    texts = items.all_text_contents()
    genres = ["Dance", "Bass House", "Drum & Bass", "Garage", "Techno"]
    if texts[-1].startswith("+"):
        hidden = int(texts[-1][1:])
        assert texts[:-1] == genres[:-hidden]
        expect(items.last).not_to_have_attribute("title")
        items.last.hover()
        expect(app_page.get_by_role("tooltip")).to_have_text(", ".join(genres[-hidden:]))
        app_page.keyboard.press("Escape")
        expect(app_page.get_by_role("tooltip")).to_have_count(0)
    else:
        assert texts == genres
    boxes = [tag.bounding_box() for tag in items.all()]
    assert max(box["y"] for box in boxes) - min(box["y"] for box in boxes) < 1
    bounds = card.locator(".person-genre-overflow").bounding_box()
    assert boxes[-1]["x"] + boxes[-1]["width"] <= bounds["x"] + bounds["width"] + 1
    expect(card.get_by_role("heading", name="Genres", exact=True)).to_have_count(0)
    expect(cards.nth(1).get_by_role("list", name="Genres", exact=True)).to_have_count(0)
    controls = card.locator(".artist-affinities")
    assert (
        tags.bounding_box()["y"] >= controls.bounding_box()["y"] + controls.bounding_box()["height"]
    )
    name = card.locator(".person-name").bounding_box()
    image = card.locator(".person-portrait").bounding_box()
    toggle = card.locator("button.person-add")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle.locator("svg")).to_have_class(re.compile("lucide-pickaxe"))
    add_box = toggle.bounding_box()
    assert abs(name["x"] - first["x"] - 16) < 1
    assert abs(image["x"] - first["x"]) < 1
    assert abs(image["height"] - first["height"]) < 1
    if width <= 576:
        assert abs(name["y"] + name["height"] / 2 - add_box["y"] - add_box["height"] / 2) < 1
    else:
        assert abs(add_box["y"] - first["y"] - 16) < 1
    assert abs(first["x"] + first["width"] - add_box["x"] - add_box["width"] - 16) < 1
    control_box = controls.bounding_box()
    assert (
        control_box["x"] + control_box["width"] <= add_box["x"] - 8
        or control_box["y"] >= add_box["y"] + add_box["height"] + 8
    )
    assert card.evaluate("el => el.scrollWidth <= el.clientWidth")
    keys = card.locator(".person-metadata dt").all()
    values = card.locator(".person-metadata dd").all()
    if width <= 576:
        for cells in (keys, values):
            boxes = [cell.bounding_box() for cell in cells]
            centres = [box["y"] + box["height"] / 2 for box in boxes]
            assert abs(centres[0] - centres[1]) < 1
            assert abs(centres[2] - centres[3]) < 1
            assert boxes[1]["x"] > boxes[0]["x"] + boxes[0]["width"]
            assert boxes[2]["y"] > boxes[0]["y"]
        for column in (values[::2], values[1::2]):
            assert abs(column[0].bounding_box()["x"] - column[1].bounding_box()["x"]) < 1
        for key, value in zip(keys, values, strict=True):
            key_box, value_box = key.bounding_box(), value.bounding_box()
            assert key_box["x"] + key_box["width"] <= value_box["x"]
    else:
        for cells in (keys, values):
            centres = [
                cell.bounding_box()["y"] + cell.bounding_box()["height"] / 2 for cell in cells
            ]
            gaps = [right - left for left, right in zip(centres, centres[1:], strict=False)]
            assert max(gaps) - min(gaps) < 1
        assert (
            max(key.bounding_box()["x"] for key in keys)
            - min(key.bounding_box()["x"] for key in keys)
            < 1
        )
        assert (
            max(value.bounding_box()["x"] for value in values)
            - min(value.bounding_box()["x"] for value in values)
            < 1
        )
    if width >= 1440:
        identity = card.locator(".person-identity").bounding_box()
        controls = card.locator(".person-preference").bounding_box()
        assert controls["x"] >= identity["x"] + identity["width"]
        assert abs(controls["y"] - identity["y"]) < 1
        assert abs(controls["y"] - first["y"] - 16) < 1
    expect(card.get_by_role("meter")).to_have_count(2)
    expect(card.get_by_role("button", name="Increase Producer affinity for Both")).to_be_visible()
    assert round(card.locator(".artist-affinity-track").first.bounding_box()["width"]) >= 50
    assert (
        abs(
            card.locator(".person-genres").bounding_box()["x"]
            - card.locator(".artist-affinities").bounding_box()["x"]
        )
        < 1
    )
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert data["dig"].rows[0]["removed"]
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    fisher = cards.nth(1).locator("button.person-add")
    expect(fisher).to_have_attribute("aria-pressed", "false")
    fisher.click()
    expect(fisher).to_have_attribute("aria-pressed", "true")
    expect(app_page.locator("#heading")).to_have_text("Artists")
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "Fisher"])
    app_page.get_by_role("button", name="Remove Fisher", exact=True).click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both"])
    app_page.get_by_role("button", name="Artists", exact=True).click()
    expect(cards.first.locator("button.person-add")).to_have_attribute("aria-pressed", "true")
    expect(cards.nth(1).locator("button.person-add")).to_have_attribute("aria-pressed", "false")
    app_page.reload()
    expect(cards.first.locator("button.person-add")).to_have_attribute("aria-pressed", "true")
    expect(cards.nth(1).locator("button.person-add")).to_have_attribute("aria-pressed", "false")
    assert any(
        method == "POST" and path == "/api/digs/selectors" and json.loads(body)["name"] == "Both"
        for method, path, body in data["calls"]
    )
    expect(app_page.locator(".person-profile")).to_have_count(0)


@pytest.mark.parametrize("saved", [False, True])
def test_artist_dig_toggle_reconciles_failed_responses(app_page, saved):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    toggle = app_page.locator("button.person-add")
    expect(toggle).to_have_attribute("aria-pressed", "true")

    def fail_remove(route):
        if saved:
            data["dig"].rows[0].update(included=False, removed=True)
        route.fulfill(status=500, json={"detail": "Response lost"})

    app_page.route("**/api/digs/selectors/1?*", fail_remove)
    toggle.click()
    expect(toggle).to_be_enabled()
    expect(toggle).to_have_attribute("aria-pressed", "false" if saved else "true")
    if not saved:
        expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
            "Couldn’t remove Both"
        )
        app_page.unroute("**/api/digs/selectors/1?*", fail_remove)
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", "false")

    def fail_add(route):
        if saved:
            data["dig"].add({"name": "Both", "manual": True})
        route.fulfill(status=500, json={"detail": "Response lost"})

    app_page.route("**/api/digs/selectors", fail_add)
    toggle.click()
    expect(toggle).to_be_enabled()
    expect(toggle).to_have_attribute("aria-pressed", "true" if saved else "false")
    if not saved:
        expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
            "Couldn’t add Both"
        )
    else:
        expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    expect(app_page.locator("#heading")).to_have_text("Artists")


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize(
    "screen",
    [
        "Listen",
        "Reviewed",
        "Artists",
        "New Dig",
        "General",
        "Connections",
        "Artist settings",
        "Activity",
    ],
)
def test_list_headers_remain_visible_when_scrolling(app_page, width, screen):
    app_page.set_viewport_size({"width": width, "height": 900})
    mock_app(app_page)
    app_page.route(
        "**/api/tracks/reviewed?*",
        lambda route: route.fulfill(json={"items": [], "notes": []}),
    )
    if screen == "Reviewed":
        app_page.get_by_role("tab", name="Reviewed", exact=True).click()
        expect(app_page.locator("main .empty-state")).to_be_visible()
    elif screen in {"General", "Connections", "Artist settings", "Activity"}:
        app_page.get_by_role("button", name="Settings", exact=True).click()
        app_page.get_by_role(
            "tab", name="Grouping" if screen == "Artist settings" else screen, exact=True
        ).click()
    else:
        app_page.get_by_role("button", name=screen, exact=True).click()
    # Loading placeholders can move the scroll anchor when the response arrives.
    if screen == "Activity":
        expect(app_page.locator(".activity-history .empty-state")).to_be_visible()
    elif screen == "Artists":
        expect(app_page.locator("main .person-name").first).to_be_visible()
    # Check both initial layouts and the intermediate breakpoints on resize.
    check_list_header(app_page, screen, width)
    width = 1000 if width == 390 else 1200
    resize_and_settle(app_page, width, 900)
    check_list_header(app_page, screen, width)


def resize_and_settle(page, width, height):
    page.set_viewport_size({"width": width, "height": height})
    # Let media queries and ResizeObserver callbacks update the DOM before measuring.
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )


def check_list_header(app_page, screen, width):
    header_selector = (
        ".main-panel .dig-page-header" if screen == "New Dig" else ".main-panel .page-header"
    )
    header = app_page.locator(header_selector)
    expect(header).to_be_visible()
    app_page.wait_for_function(
        """selector => {
        const el = document.querySelector(selector);
        if (!el?.closest(".main-panel") || !el.querySelector("h1")) return false;
        const narrow = window.innerWidth <= 1400;
        const box = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        const title = el.querySelector('h1').getBoundingClientRect();
        const artistFilters = el.querySelector('[aria-label="Artist filters"]');
        const listening = el.querySelector('#listening-tabs');
        const pane = el.closest('.main-panel').getBoundingClientRect().width;
        const adapted = listening && pane <= 896;
        const padding = narrow ? 32 : 40;
        const expectedHeight = adapted ? (pane <= 672 ? 84 : 36) + padding : (narrow ? 116 : 76);
        return (artistFilters ? box.height >= (narrow ? 112 : 128) : box.height === expectedHeight)
            && parseFloat(style.paddingTop) === (narrow ? 16 : 20)
            && style.paddingTop === style.paddingBottom
            && title.left - box.left === parseFloat(style.paddingLeft)
            && title.height === 36
            && [...el.querySelectorAll('input, [data-slot="tabs-list"]')]
                .every(control => control.getBoundingClientRect().height === 36);
    }""",
        arg=header_selector,
    )
    for tabs in header.get_by_role("tablist").all():
        assert tabs.evaluate("""list => {
            const bounds = list.getBoundingClientRect();
            return list.scrollHeight === list.clientHeight
                && [...list.querySelectorAll('[role=tab]')].every(tab => {
                    const box = tab.getBoundingClientRect();
                    return box.height >= 28 && box.top >= bounds.top + 2
                        && box.bottom <= bounds.bottom - 2
                        && tab.scrollWidth <= tab.clientWidth;
                });
        }""")
    assert (
        app_page.locator(
            '[data-slot="button"]'
        ).evaluate_all("""buttons => buttons.flatMap(button => {
        if (!button.checkVisibility() || button.closest('[inert]')) return [];
        const bounds = button.getBoundingClientRect();
        return [...button.childNodes].filter(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim())
            .flatMap(node => {
                const range = document.createRange();
                range.selectNodeContents(node);
                const text = range.getBoundingClientRect();
                return text.left < bounds.left - 1 || text.right > bounds.right + 1
                    || text.top < bounds.top - 1 || text.bottom > bounds.bottom + 1
                    ? [node.textContent.trim()] : [];
            });
    })""")
        == []
    )
    expected_inset = 0 if screen in {"Listen", "Reviewed"} else 22 if width == 390 else 28
    assert (
        app_page.locator("main").evaluate("el => parseFloat(getComputedStyle(el).paddingTop)")
        == expected_inset
    )
    # Give every screen enough content to exercise the same scrolling workspace.
    header.evaluate("""el => {
        const content = document.createElement('div');
        content.style.minHeight = '2000px';
        content.id = 'scroll-fixture';
        document.querySelector('main').appendChild(content);
    }""")
    before = header.bounding_box()
    app_page.locator("main").evaluate("el => el.scrollTop = 450")
    expect(app_page.locator("main")).to_have_js_property("scrollTop", 450)
    after = header.bounding_box()
    main_box = app_page.locator("main").bounding_box()
    assert before and after and main_box
    assert abs(after["y"] - before["y"]) < 1
    assert abs(after["y"] + after["height"] - main_box["y"]) < 1
    expect(app_page.locator("main")).to_have_css("overflow-y", "auto")
    expect(app_page.locator("main")).to_have_css("border-top-left-radius", "8px")
    expect(app_page.locator("main")).to_have_css("border-top-right-radius", "8px")
    assert app_page.locator("main").evaluate("""el => {
        const box = el.getBoundingClientRect();
        return [box.left + 0.5, box.right - 0.5].every(x =>
            !el.contains(document.elementFromPoint(x, box.top + 0.5)));
    }""")
    assert header.evaluate("""el => {
        const box = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + 1));
    }""")
    app_page.locator("main").evaluate("el => el.scrollTop = 0")
    app_page.locator("#scroll-fixture").evaluate("el => el.remove()")
    if screen == "Artists":
        toggle = header.get_by_role("button", name="Toggle artist filters", exact=True)
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(header.get_by_role("group", name="Artist filters", exact=True)).to_have_count(0)
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "true")
        expect(header.get_by_role("button", name="Filter artists", exact=True)).to_be_visible()
        expect(header.get_by_role("button", name="Filter genres", exact=True)).to_be_visible()
        assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "false")
    elif screen in {"Listen", "Reviewed", "New Dig"}:
        expect(header.locator("input")).to_be_visible()
        assert header.locator(".dig-add, .library-search-controls").evaluate("""el => {
            const header = el.closest('header');
            if (header.querySelector('#listening-tabs')) {
                const box = el.getBoundingClientRect();
                const parent = header.getBoundingClientRect();
                return box.width >= 160 && box.left >= parent.left && box.right <= parent.right;
            }
            const gutter = parseFloat(getComputedStyle(document.querySelector('main')).paddingLeft);
            const available = innerWidth - (innerWidth <= 850 ? 2 * gutter : 640);
            return Math.abs(el.getBoundingClientRect().width - Math.min(384, available)) < 1;
        }""")
    else:
        expect(header.locator("#settings-tabs")).to_be_visible()


@pytest.mark.parametrize("reviewed", [False, True])
def test_track_headings_stay_below_top_bar_after_scroll_and_resize(app_page, reviewed):
    app_page.set_viewport_size({"width": 1440, "height": 900})
    mock_app(app_page)
    items = [
        {"track_id": pid, "artist": "Producer", "title": f"Track {pid}", "facts": {}}
        for pid in range(1, 41)
    ]
    app_page.route(
        "**/api/tracks/reviewed?*",
        lambda route: route.fulfill(json={"items": items, "notes": []}),
    )
    app_page.route(
        "**/api/queue?*",
        lambda route: route.fulfill(json={"items": items, "notes": []}),
    )
    app_page.reload()
    if reviewed:
        app_page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(app_page.locator(".track-row")).to_have_count(40)
    for width in [1440, 1000, 1440]:
        app_page.set_viewport_size({"width": width, "height": 900})
        app_page.locator("main").evaluate("el => el.scrollTop = 450")
        app_page.wait_for_function("""() => {
            const header = document.querySelector('.listening-header').getBoundingClientRect();
            const columns = document.querySelector('.list-heading').getBoundingClientRect();
            return Math.abs(columns.top - header.bottom) < 1;
        }""")
        assert app_page.locator(".list-heading").evaluate("""el => {
            const box = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + 2));
        }""")


@pytest.mark.parametrize("width", [390, 1440])
def test_artist_and_genre_chips_filter_full_directory(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    mock_app(app_page)
    reads = []
    rows = [
        {
            "person_id": pid,
            "name": f"Artist {pid}",
            "genre_tags": ["Deep House" if pid % 2 else "Techno"],
        }
        for pid in range(1, 62)
    ]

    def people(route):
        query = parse_qs(urlparse(route.request.url).query)
        if query.get("filter_options"):
            route.fulfill(
                json={
                    "items": [],
                    "total": 61,
                    "filter_options": {
                        "artists": [{"id": row["person_id"], "name": row["name"]} for row in rows],
                        "genres": ["Deep House", "Techno"],
                    },
                }
            )
            return
        reads.append(query)
        selected = rows
        if query.get("search"):
            selected = [
                row for row in selected if query["search"][0].casefold() in row["name"].casefold()
            ]
        if query.get("artists") or query.get("name_contains"):
            selected = [
                row
                for row in selected
                if str(row["person_id"]) in query.get("artists", [])
                or any(
                    term.casefold() in row["name"].casefold()
                    for term in query.get("name_contains", [])
                )
            ]
        if query.get("genres") or query.get("genre_contains"):
            selected = [
                row
                for row in selected
                if any(
                    tag in query.get("genres", [])
                    or any(
                        term.casefold() in tag.casefold()
                        for term in query.get("genre_contains", [])
                    )
                    for tag in row["genre_tags"]
                )
            ]
        if query.get("contains"):
            selected = [
                row
                for row in selected
                if any(
                    term.casefold() in value.casefold()
                    for term in query["contains"]
                    for value in [row["name"], *row["genre_tags"]]
                )
            ]
        offset = int(query["offset"][0])
        limit = int(query["limit"][0])
        route.fulfill(json={"items": selected[offset : offset + limit], "total": len(selected)})

    page = app_page
    page.route("**/api/people?*", people)
    page.route(
        re.compile(r"/api/people/\d+(?:\?.*)?$"),
        lambda route: route.fulfill(
            json={
                **rows[int(urlparse(route.request.url).path.rsplit("/", 1)[1]) - 1],
                "role": "dj",
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    page.get_by_role("button", name="Artists", exact=True).click()
    cards = page.locator(".people-grid [role=article]")
    expect(page.get_by_role("button", name="Artist 1", exact=True)).to_be_visible()
    directory_search = page.get_by_role("combobox", name="Search artists", exact=True)
    expect(directory_search).to_have_attribute("placeholder", "Search artists…")
    expect(page.locator(".artist-directory-search > svg")).to_have_count(0)
    toggle = page.get_by_role("button", name="Toggle artist filters", exact=True)
    expect(toggle.locator(".lucide-funnel")).to_be_visible()
    group = page.locator(".artist-directory-search")
    neutral_action_background = toggle.evaluate("el => getComputedStyle(el).backgroundColor")
    active_dig = page.locator('.dig-membership-toggle[aria-pressed="true"]').first
    active_background = active_dig.evaluate("el => getComputedStyle(el).backgroundColor")
    active_colour = active_dig.evaluate("el => getComputedStyle(el).color")
    action_box, field_box = toggle.bounding_box(), group.bounding_box()
    assert abs(action_box["x"] + action_box["width"] - field_box["x"] - field_box["width"]) <= 1
    expect(group).to_have_attribute("data-slot", "input-group")
    directory_search.focus()
    expect(directory_search).to_have_css("border-top-width", "0px")
    assert group.evaluate("el => getComputedStyle(el).boxShadow") != "none"
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(page.get_by_role("group", name="Artist filters", exact=True)).to_have_count(0)
    directory_search.fill("Artist 61")
    expect(cards).to_have_count(12)
    suggestion = page.get_by_role("option", name="Artist 61", exact=True)
    expect(suggestion.locator(".portrait")).to_be_visible()
    directory_search.press("ArrowDown")
    directory_search.press("Enter")
    expect(directory_search).to_have_value("")
    expect(cards).to_have_count(1)
    expect(cards.first).to_contain_text("Artist 61")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.get_by_role("button", name="Remove Artist 61 filter", exact=True)).to_be_visible()
    filter_bar = page.get_by_role("group", name="Artist filters", exact=True)
    subheading = filter_bar.get_by_role("heading", name="Filters:", exact=True)
    expect(subheading).to_be_visible()
    reset_box = filter_bar.get_by_role("button", name="Reset", exact=True).bounding_box()
    bar_box = filter_bar.bounding_box()
    assert abs(reset_box["x"] + reset_box["width"] - bar_box["x"] - bar_box["width"]) <= 1
    assert (
        subheading.bounding_box()["x"]
        < filter_bar.get_by_role("button", name="Filter artists", exact=True).bounding_box()["x"]
    )
    page.mouse.move(0, 0)
    expect(toggle).to_have_css("background-color", active_background)
    expect(toggle).to_have_css("color", active_colour)
    directory_search.fill("Artist 6")
    expect(page.get_by_role("option", name="Artist 61", exact=True)).to_have_count(0)
    page.get_by_role("option", name="Artist 6", exact=True).click()
    expect(cards).to_have_count(2)
    expect(directory_search).to_have_value("")
    page.get_by_role("button", name="Remove Artist 6 filter", exact=True).click()
    page.get_by_role("button", name="Remove Artist 61 filter", exact=True).click()
    expect(cards).to_have_count(12)
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    page.mouse.move(0, 0)
    expect(toggle).to_have_css("background-color", neutral_action_background)
    directory_search.fill("house")
    genre_suggestion = page.get_by_role("option", name="Deep House", exact=True)
    expect(genre_suggestion.locator('[data-slot="badge"]')).to_have_text("Deep House")
    directory_search.press("ArrowDown")
    directory_search.press("Enter")
    expect(directory_search).to_have_value("")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.get_by_role("button", name="Remove Deep House filter", exact=True)).to_be_visible()
    directory_search.fill("HOUSE")
    expect(page.get_by_role("option", name="Deep House", exact=True)).to_have_count(0)
    directory_search.fill("tech")
    with page.expect_response(
        lambda response: "/api/people?" in response.url and "genres=Techno" in response.url
    ):
        page.get_by_role("option", name="Techno", exact=True).click()
    expect(directory_search).to_have_value("")
    expect(page.get_by_role("button", name="Remove Techno filter", exact=True)).to_be_visible()
    assert set(reads[-1]["genres"]) == {"Deep House", "Techno"}
    page.get_by_role("button", name="Remove Deep House filter", exact=True).click()
    page.get_by_role("button", name="Remove Techno filter", exact=True).click()
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    page.get_by_role("button", name="Filter artists", exact=True).click()
    search = page.get_by_role("combobox", name="Search artist filters")
    expect(page.get_by_role("option")).to_have_count(0)
    expect(page.get_by_text("Loading artists…", exact=True)).not_to_be_visible()
    search.fill("   ")
    expect(page.get_by_role("option")).to_have_count(0)
    search.fill("Artist 61")
    artist_option = page.get_by_role("option", name="Artist 61", exact=True)
    expect(artist_option.locator(".portrait")).to_be_visible()
    expect(page.get_by_role("option", name="Artist 1", exact=True)).to_have_count(0)
    assert artist_option.bounding_box()["height"] >= 50
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    search.fill("")
    expect(page.get_by_role("option")).to_have_count(0)
    search.fill("  ARTIST 61  ")
    # Draft text only searches options; it does not filter the directory.
    expect(page.get_by_role("button", name="Artist 1", exact=True)).to_be_visible()
    expect(page.get_by_role("option", name="Contains “ARTIST 61”", exact=True)).to_be_visible()
    page.get_by_role("option", name="Artist 61", exact=True).click()
    expect(cards).to_have_count(1)
    expect(cards.first).to_contain_text("Artist 61")
    expect(page.get_by_role("button", name="Remove Artist 61 filter", exact=True)).to_be_visible()
    page.get_by_role("button", name="Filter artists", exact=True).click()
    page.get_by_role("combobox", name="Search artist filters").fill("Artist 2")
    page.get_by_role("option", name="Artist 2", exact=True).click()
    expect(cards).to_have_count(2)
    artist_badge = page.get_by_role("button", name="Remove Artist 2 filter", exact=True)
    expect(artist_badge).to_have_attribute("data-slot", "badge")
    expect(artist_badge.locator(":scope > span").last).to_have_text("Artist 2")
    expect(artist_badge.locator(".portrait")).to_be_visible()
    assert artist_badge.locator(".portrait").bounding_box()["width"] == 16
    page.get_by_role("button", name="Filter genres", exact=True).click()
    genre_option = page.get_by_role("option", name="Deep House", exact=True)
    expect(genre_option.locator('[data-slot="badge"]')).to_have_text("Deep House")
    genre_option.click()
    genre_badge = page.get_by_role("button", name="Remove Deep House filter", exact=True)
    expect(genre_badge).to_have_attribute("data-slot", "badge")
    expect(genre_badge).to_have_text("Deep House")
    expect(genre_badge.locator(".portrait")).to_have_count(0)
    expect(cards).to_have_count(1)
    directory_search.fill("unmatched artist")
    expect(
        page.get_by_role("option", name="Contains “unmatched artist”", exact=True)
    ).to_be_visible()
    expect(cards).to_have_count(1)
    directory_search.press("Escape")
    expect(
        page.get_by_role("listbox", name="Matching artists and genres", exact=True)
    ).not_to_be_visible()
    directory_search.fill("")
    expect(cards).to_have_count(1)
    expect(cards.first).to_contain_text("Artist 61")
    toggle.click()
    expect(page.get_by_role("group", name="Artist filters", exact=True)).to_have_count(0)
    expect(cards).to_have_count(12)
    toggle.focus()
    toggle.press("Enter")
    expect(page.get_by_role("button", name="Remove Deep House filter")).to_be_visible()
    expect(cards).to_have_count(1)
    page.get_by_role("button", name="Artist 61", exact=True).click()
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page.get_by_role("button", name="Remove Deep House filter")).to_be_visible()
    expect(cards).to_have_count(1)
    page.get_by_role("button", name="Remove Deep House filter").click()
    page.get_by_role("button", name="Filter genres", exact=True).click()
    page.get_by_role("combobox", name="Search genre filters").fill("missing")
    page.get_by_role("option", name="Contains “missing”", exact=True).click()
    expect(page.get_by_text("No artists match your filters.", exact=True)).to_be_visible()
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.get_by_role("button", name="Artist 1", exact=True)).to_be_visible()
    page.get_by_role("button", name="Filter genres", exact=True).click()
    page.get_by_role("combobox", name="Search genre filters").fill("HOUSE")
    with page.expect_response(
        lambda response: "/api/people?" in response.url and "contains=HOUSE" in response.url
    ):
        page.get_by_role("option", name="Contains “HOUSE”", exact=True).click()
    expect(page.get_by_text("31 artists", exact=True)).to_have_count(0)
    expect(cards.first).to_contain_text("Artist 1")
    assert reads[-1]["contains"] == ["HOUSE"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    page.reload()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.get_by_role("button", name="Remove Contains: HOUSE filter")).to_be_visible()


@pytest.mark.parametrize("width", [390, 1440])
def test_directory_contains_filter_matches_artist_names_or_genres(app_page, width):
    page = app_page
    page.set_viewport_size({"width": width, "height": 900})
    mock_app(page)
    rows = [
        {"person_id": 10, "name": "House Producer", "genre_tags": ["Techno"]},
        {"person_id": 20, "name": "Deep Selector", "genre_tags": ["Deep House"]},
        {"person_id": 30, "name": "Bass Selector", "genre_tags": ["Bass House"]},
        {"person_id": 40, "name": "Other Selector", "genre_tags": ["Techno"]},
    ]

    def people(route):
        params = parse_qs(urlparse(route.request.url).query)
        if params.get("filter_options"):
            route.fulfill(
                json={
                    "filter_options": {
                        "artists": [{"id": row["person_id"], "name": row["name"]} for row in rows],
                        "genres": ["Bass House", "Deep House", "Techno"],
                    }
                }
            )
            return
        terms = params.get("contains", [])
        selected = [
            row
            for row in rows
            if not terms
            or any(
                term.casefold() in value.casefold()
                for term in terms
                for value in [row["name"], *row["genre_tags"]]
            )
        ]
        route.fulfill(json={"items": selected, "total": len(selected)})

    page.route("**/api/people?*", people)
    page.route(
        re.compile(r"/api/people/\d+(?:\?.*)?$"),
        lambda route: route.fulfill(
            json={
                **next(
                    row
                    for row in rows
                    if str(row["person_id"]) == urlparse(route.request.url).path.rsplit("/", 1)[1]
                ),
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    page.get_by_role("button", name="Artists", exact=True).click()
    cards = page.locator(".people-grid [role=article]")
    expect(cards).to_have_count(4)
    field = page.get_by_role("combobox", name="Search artists", exact=True)
    field.fill(" HOUSE ")
    expect(page.get_by_role("option", name="House Producer", exact=True)).to_be_visible()
    expect(page.get_by_role("option", name="Deep House", exact=True)).to_be_visible()
    suggestions = page.get_by_role("listbox", name="Matching artists and genres", exact=True)
    expect(suggestions.get_by_role("option").first).to_have_text("Contains “HOUSE”")
    expect(suggestions.locator("[cmdk-group-heading]")).to_have_text(["Artists", "Genres"])
    field.press("Enter")
    expect(field).to_have_value("")
    expect(cards).to_have_count(3)
    for name in ["House Producer", "Deep Selector", "Bass Selector"]:
        expect(page.get_by_role("button", name=name, exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Other Selector", exact=True)).to_have_count(0)
    chip = page.get_by_role("button", name="Remove Contains: HOUSE filter", exact=True)
    expect(chip).to_be_visible()
    field.fill("house")
    expect(page.get_by_role("option", name="Contains “house”", exact=True)).to_have_attribute(
        "aria-disabled", "true"
    )
    field.fill("")
    toggle = page.get_by_role("button", name="Toggle artist filters", exact=True)
    toggle.click()
    expect(cards).to_have_count(4)
    toggle.click()
    expect(cards).to_have_count(3)
    expect(chip).to_be_visible()
    toggle.click()
    expect(cards).to_have_count(4)
    page.reload()
    expect(chip).to_be_visible()
    expect(cards).to_have_count(3)
    chip.click()
    expect(cards).to_have_count(4)
    page.evaluate(
        """filters => localStorage.setItem('artist-directory-filters', JSON.stringify(filters))""",
        [
            {"kind": "name_contains", "value": "HOUSE", "label": "Name contains: HOUSE"},
            {"kind": "genre_contains", "value": "house", "label": "Genre contains: house"},
        ],
    )
    page.reload()
    expect(chip).to_have_count(1)
    expect(chip).to_be_visible()
    expect(cards).to_have_count(3)


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("reduced", [False, True])
def test_artist_filter_bar_motion(app_page, width, reduced):
    page = app_page

    def settle_navigation():
        # React can briefly hide the live header while capturing the route transition.
        # Measure filter geometry only after that separate transition has finished.
        page.evaluate(
            "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
        )
        page.wait_for_function("!document.activeViewTransition")

    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    mock_app(page)
    page.get_by_role("button", name="Artists", exact=True).click()
    page.evaluate("document.documentElement.style.setProperty('--motion-panel', '400ms')")
    header = page.locator(".artist-directory-header")
    expect(header).to_be_visible()
    settle_navigation()
    collapsed_height = header.bounding_box()["height"]
    toggle = page.get_by_role("button", name="Toggle artist filters", exact=True)
    panel = page.locator("#artist-filter-bar")
    filters = page.get_by_role("group", name="Artist filters", exact=True)
    toggle.click()
    expect(panel).to_have_attribute("data-state", "open")
    expect(filters).to_be_visible()
    duration = panel.evaluate("el => parseFloat(getComputedStyle(el).animationDuration)")
    assert duration <= 0.00001 if reduced else duration == 0.4
    page.wait_for_function("""() => !document.querySelector('#artist-filter-bar')
        .getAnimations().some(animation => animation.playState === 'running')""")
    assert header.bounding_box()["height"] > collapsed_height
    # Reverse both directions before the shared panel duration has elapsed.
    toggle.click()
    toggle.click()
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(filters).to_have_count(0)
    expect(panel).to_be_hidden()
    assert header.bounding_box()["height"] == collapsed_height
    toggle.click()
    toggle.click()
    page.get_by_role("button", name="Listen", exact=True).click()
    page.get_by_role("button", name="Artists", exact=True).click()
    settle_navigation()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(filters).to_have_count(0)
    assert header.bounding_box()["height"] == collapsed_height
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("alternate", [False, True])
def test_pickaxe_membership_stays_in_sync_across_all_views(app_page, width, alternate):
    page = app_page
    page.set_viewport_size({"width": width, "height": 1000})
    data = mock_app(page)
    primary = data["dig"]
    sources = [{"name": "test", "label": "Test source"}]
    if alternate:
        sources.append({"name": "alternate", "label": "Alternate source"})
        other = PreparedDigDouble(page)
        other.rows.clear()
        primary_snapshot, other_snapshot = primary.snapshot, other.snapshot
        primary.snapshot = lambda: primary_snapshot() | {"sources": sources}
        other.snapshot = lambda: other_snapshot() | {"source": "alternate", "sources": sources}

        def route(request):
            source = parse_qs(urlparse(request.request.url).query).get("source", [""])[0]
            if request.request.method == "POST":
                source = (request.request.post_data_json or {}).get("source", source)
            (other if source == "alternate" else primary).route(request)

        page.route("**/api/digs**", route)
        page.get_by_role("button", name="New Dig", exact=True).click()
        choose(page.get_by_role("combobox", name="Search source", exact=True), "Alternate source")
        expect(page.locator(".dig-selector")).to_have_count(0)
    page.route(
        "**/api/people/history?*",
        lambda r: r.fulfill(
            json={
                "items": [{"person_id": 1, "name": "Both", "checked_at": "2026-10-26"}],
                "total": 1,
            }
        ),
    )
    page.route(
        "**/api/people/1?*",
        lambda r: r.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "recommendations": {"items": [], "total": 0},
                "collection": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    page.get_by_role("button", name="Artists", exact=True).click()
    artist = page.locator("button.person-add")
    expect(artist).to_have_attribute("aria-pressed", "false" if alternate else "true")
    if alternate:
        artist.click()
        expect(artist).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Both", exact=True).click()
    profile = page.locator(".profile-dig-toggle")
    expect(profile).to_have_attribute("aria-pressed", "true")
    profile.click()
    expect(profile).to_have_attribute("aria-pressed", "false")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(artist).to_have_attribute("aria-pressed", "false")
    artist.click()
    expect(artist).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="New Dig", exact=True).click()
    deck = page.locator(".dig-selector .dig-membership-toggle")
    expect(deck).to_have_attribute("aria-pressed", "true")
    page.get_by_role("tab", name="History", exact=True).click()
    history = page.locator(".dig-history-add")
    expect(history).to_have_attribute("aria-pressed", "true")
    history.click()
    expect(history).to_have_attribute("aria-pressed", "false")
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(deck).to_have_count(0)
    page.get_by_role("button", name="Artists", exact=True).click()
    expect(artist).to_have_attribute("aria-pressed", "false")
    page.get_by_role("button", name="Both", exact=True).click()
    expect(profile).to_have_attribute("aria-pressed", "false")
    profile.click()
    expect(profile).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(deck).to_have_attribute("aria-pressed", "true")
    deck.click()
    expect(deck).to_have_count(0)
    page.get_by_role("tab", name="History", exact=True).click()
    expect(history).to_have_attribute("aria-pressed", "false")
    page.reload()
    expect(history).to_have_attribute("aria-pressed", "false")
    page.get_by_role("button", name="Artists", exact=True).click()
    expect(artist).to_have_attribute("aria-pressed", "false")
    artist.click()
    expect(artist).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(deck).to_have_attribute("aria-pressed", "true")
    page.get_by_role("tab", name="History", exact=True).click()
    expect(history).to_have_attribute("aria-pressed", "true")
    if alternate:
        assert primary.rows[0]["included"] and not primary.rows[0]["removed"]


def test_on_deck_removal_updates_cached_history_before_refetch_finishes(app_page):
    page = app_page
    mock_app(page)
    page.route(
        "**/api/people/history?*",
        lambda r: r.fulfill(
            json={
                "items": [{"person_id": 1, "name": "Both"}],
                "total": 1,
            }
        ),
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    toggle = page.locator(".dig-history-add")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.get_by_role("tab", name="On Deck", exact=True).click()
    page.get_by_role("button", name="Remove Both", exact=True).click()
    expect(page.locator(".dig-selector")).to_have_count(0)
    held = []
    page.route("**/api/digs?*", lambda route: held.append(route))
    page.get_by_role("tab", name="History", exact=True).click()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    expect(toggle).to_be_enabled()
    page.unroute("**/api/digs?*")
    for request in held:
        request.fallback()


def test_rejected_on_deck_removal_restores_all_pickaxe_views(app_page):
    page = app_page
    mock_app(page)
    page.route(
        "**/api/people/history?*",
        lambda r: r.fulfill(
            json={
                "items": [{"person_id": 1, "name": "Both"}],
                "total": 1,
            }
        ),
    )
    page.route(
        "**/api/people/1?*",
        lambda r: r.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "recommendations": {"items": [], "total": 0},
                "collection": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.locator(".dig-history-add")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("tab", name="On Deck", exact=True).click()
    page.route(
        "**/api/digs/selectors/1/review?*",
        lambda route: route.fulfill(
            status=500,
            json={"detail": "Could not save"},
        ),
    )
    with page.expect_response(lambda response: "/api/digs/selectors/1/review?" in response.url):
        page.get_by_role("button", name="Remove Both", exact=True).click()
    toggle = page.locator(".dig-selector .dig-membership-toggle")
    expect(toggle).to_have_attribute("aria-disabled", "false")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.locator(".dig-history-add")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Artists", exact=True).click()
    expect(page.locator("button.person-add")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Both", exact=True).click()
    expect(page.locator(".profile-dig-toggle")).to_have_attribute("aria-pressed", "true")


def test_people_pagination_keeps_loaded_cards_when_next_page_fails(app_page):
    mock_app(app_page)
    reads = []
    state = {"fail": True}

    def people(route):
        query = parse_qs(urlparse(route.request.url).query)
        if query.get("filter_options"):
            route.fulfill(json={"filter_options": {"artists": [], "genres": []}})
            return
        offset = int(query["offset"][0])
        limit = int(query["limit"][0])
        reads.append((offset, limit))
        if offset and state["fail"]:
            route.fulfill(status=503, json={"detail": "Could not load more people"})
            return
        route.fulfill(
            json={
                "items": [
                    {"person_id": pid, "name": f"Person {pid}"}
                    for pid in range(1, 32)[offset : offset + limit]
                ],
                "total": 31,
            }
        )

    app_page.route(
        "**/api/people/31**",
        lambda route: route.fulfill(json={"person_id": 31, "name": "Person 31"}),
    )
    app_page.route("**/api/people?*", people)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    cards = app_page.locator(".person-row")
    expect(cards).to_have_count(12)
    app_page.locator("main").evaluate("el => el.scrollTop = el.scrollHeight")
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Request failed."
    )
    expect(cards).to_have_count(12)
    assert reads == [(0, 12), (12, 30)]
    state["fail"] = False
    app_page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-action"]').click()
    expect(cards).to_have_count(31)
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    assert reads == [(0, 12), (12, 30), (12, 30)]
    expect(cards.last.get_by_role("button", name="Person 31", exact=True)).to_be_visible()


def test_track_detail_cache_survives_navigation_without_duplicate_requests(app_page):
    data = mock_app(app_page)
    expect(app_page.locator("#detail-content")).not_to_have_attribute("aria-busy", "true")
    before = sum(path == "/api/tracks/1" for _, path, _ in data["calls"])
    for _ in range(2):
        app_page.get_by_role("button", name="Artists", exact=True).click()
        app_page.get_by_role("button", name="Listen", exact=True).click()
        expect(app_page.locator("#detail h2")).to_have_text("Discovery")
    assert sum(path == "/api/tracks/1" for _, path, _ in data["calls"]) == before


@pytest.mark.parametrize("width", [1136, 390])
def test_secondary_navigation_and_layout(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 844})
    data = mock_app(app_page)
    if width == 390:
        expect(app_page.get_by_role("button", name="Settings", exact=True)).to_be_visible()
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="New Dig").click()
    app_page.get_by_role("button", name="Artists", exact=True).click()
    expect(app_page.get_by_role("button", name="Both", exact=True)).to_be_visible()
    expect(app_page.get_by_role("button", name="Saved history", exact=True)).to_have_count(0)
    app_page.get_by_role("button", name="Settings", exact=True).click()
    expect(app_page.get_by_role("tab", name="General", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(app_page.locator("#workspace")).to_be_visible()
    app_page.get_by_role("tab", name="Activity", exact=True).click()
    expect(app_page.get_by_role("heading", name="Activity", exact=True)).to_be_visible()
    app_page.get_by_role("tab", name="Connections", exact=True).click()
    expect(app_page.get_by_role("tabpanel", name="Connections", exact=True)).to_be_visible()
    expect(app_page.get_by_role("heading", name="Connections", exact=True, level=2)).to_have_count(
        0
    )

    expect(app_page.get_by_role("button", name="Sign in to Tidal")).to_be_visible()
    assert app_page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not any(method != "GET" for method, _, _ in data["calls"])


@pytest.mark.parametrize("width", [1440, 390])
def test_dig_landing_selection_search_and_navigation(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(app_page)
    app_page.goto("http://crate.test/")
    if width == 390:
        expect(app_page.locator("#heading")).to_have_text("Listen")
        app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator("#heading")).to_have_text("On Deck")
    expect(app_page.locator(".sidebar nav button").first).to_have_text("New Dig")
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both"])
    expect(app_page.get_by_role("button", name="Suggest people")).to_have_count(0)
    expect(app_page.get_by_role("button", name="Move Both up")).to_have_count(0)
    assert not any(path == "/api/runs" and method == "POST" for method, path, _ in data["calls"])
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    field.fill("New Person")
    app_page.get_by_role("option", name="Add “New Person”").click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "New Person"])
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "New Person"])
    app_page.get_by_role("button", name="Remove Both").click()
    field.fill("Both")
    expect(app_page.get_by_role("option", name="Add Both to this dig")).to_be_visible()
    field.press("ArrowDown")
    expect(app_page.get_by_role("option", name="Add Both to this dig")).to_have_attribute(
        "data-selected", "true"
    )
    app_page.keyboard.press("Enter")
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "New Person"])
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    app_page.get_by_role("button", name="Start dig", exact=True).click()
    expect(app_page.get_by_role("button", name="Next Dig", exact=True)).to_be_enabled()
    expect(app_page.get_by_text("Dig complete.", exact=True)).to_have_count(0)
    expect(app_page.get_by_role("button", name="View activity", exact=True)).to_have_count(0)
    writes = [
        (path, json.loads(body))
        for method, path, body in data["calls"]
        if method == "POST" and path == "/api/runs"
    ]
    assert writes == [
        (
            "/api/runs",
            {"kind": "digs-start", "params": {"source": "test"}},
        )
    ]
    assert data["prefs"] == {"dj": None, "producer": "less"}


def test_empty_dig_cannot_start_an_automatic_search(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    app_page.get_by_role("button", name="Remove Both", exact=True).click()
    expect(app_page.get_by_text("No sets available", exact=True)).to_be_visible()
    expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_have_count(0)
    assert not any(path == "/api/runs" and method == "POST" for method, path, _ in data["calls"])


def test_exact_library_search_result_does_not_offer_duplicate_manual_add(app_page):
    mock_app(app_page)
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    app_page.get_by_role("button", name="Remove Both", exact=True).click()
    app_page.get_by_role("combobox", name="Add an artist or DJ").fill("Both")
    expect(app_page.get_by_role("option", name="Add Both to this dig", exact=True)).to_be_visible()
    expect(app_page.get_by_role("option", name="Add “Both”")).to_have_count(0)
    app_page.get_by_role("option", name="Add Both to this dig", exact=True).click()
    expect(app_page.locator(".dig-footer > [role=status]")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_adding_fisher_confirms_save_and_reveals_its_card_on_deck(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(app_page)
    for pid in range(2, 26):
        data["dig"].add({"person_id": pid, "name": f"Selector {pid}"})
    fisher = data["dig"].add({"person_id": 200, "name": "Fisher"})
    fisher.update(included=False, removed=True, in_batch=False, status="deferred", sets=[])
    data["dig"].pending_names.add("Fisher")
    app_page.route(
        "**/api/people/search?*",
        lambda route: route.fulfill(json={"items": [{"person_id": 200, "name": "Fisher"}]}),
    )
    held = []
    app_page.route("**/api/digs/selectors", lambda route: held.append(route))
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    field.fill("Fisher")
    app_page.get_by_role("option", name="Add Fisher to this dig", exact=True).click()
    expect(field).to_have_value("Fisher")
    expect(field).to_have_js_property("readOnly", True)
    expect(app_page.locator(".dig-search-status")).to_have_text("Adding artist…")
    expect(app_page.get_by_role("tab", name="On Deck", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    data["dig"].route(held.pop())
    expect(app_page.get_by_role("tab", name="On Deck", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    card = app_page.locator('.dig-selector[data-person-id="200"]')
    expect(card).to_be_in_viewport()
    expect(card.locator(".dig-set-spinner")).to_be_visible()
    expect(card.locator(".dig-person-name")).to_have_text("Fisher")
    expect(field).to_have_value("")
    expect(app_page.locator(".dig-matches")).to_be_hidden()
    assert fisher["manual"] and fisher["included"] and not fisher["removed"]
    app_page.reload()
    expect(card).to_be_visible()
    expect(card.locator(".dig-set-spinner")).to_be_visible()


@pytest.mark.parametrize("status", [200, 500])
def test_unsaved_artist_keeps_picker_open_for_retry(app_page, status):
    data = mock_app(app_page)
    app_page.route(
        "**/api/people/search?*",
        lambda route: route.fulfill(json={"items": [{"name": "Fisher", "person_id": 200}]}),
    )
    failing = [True]

    def add(route):
        if failing[0]:
            route.fulfill(status=status, json=data["dig"].snapshot())
        else:
            route.fallback()

    app_page.route("**/api/digs/selectors", add)
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    field.fill("Fisher")
    app_page.get_by_role("option", name="Add Fisher to this dig", exact=True).click()
    expect(app_page.locator(".dig-editor [role=alert]")).to_have_count(0)
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Couldn’t add Fisher to On Deck"
    )
    expect(field).to_have_value("Fisher")
    expect(field).to_be_enabled()
    expect(
        app_page.get_by_role("option", name="Add Fisher to this dig", exact=True)
    ).to_be_enabled()
    expect(app_page.locator(".dig-matches")).to_be_visible()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both"])
    failing[0] = False
    app_page.get_by_role("option", name="Add Fisher to this dig", exact=True).click()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both", "Fisher"])
    expect(field).to_have_value("")


@pytest.mark.parametrize("width", [1440, 390])
def test_dig_shows_local_matches_while_catalogues_load_and_keeps_dropdown_compact(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(app_page)
    held = []
    local = [
        {"name": "Dom Trusted", "person_id": 2, "selector_trust": 0.8},
        {
            "name": "Dom",
            "person_id": 3,
            "selector_trust": 0.2,
            "search_waits": [{"source": "test", "until": "2099-01-01"}],
        },
    ]

    def search(route):
        query = parse_qs(urlparse(route.request.url).query)
        if query.get("catalogue") == ["false"]:
            route.fulfill(json={"items": local})
        else:
            held.append(route)

    app_page.route("**/api/people/search?*", search)
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    card = app_page.locator(".dig-selector").first
    expect(card.locator(".dig-person-name")).to_have_text("Both")
    card_top = card.bounding_box()["y"]
    tabs = app_page.get_by_role("tablist", name="Dig views")
    tabs_top = tabs.bounding_box()["y"]
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    with app_page.expect_request(
        lambda request: (
            "/api/people/search?" in request.url and "catalogue=false" not in request.url
        )
    ):
        field.fill("dom")
    options = app_page.locator(".dig-matches [role=option] .truncate")
    expect(options).to_have_text(["Dom Trusted", "Dom"])
    expect(app_page.locator(".dig-search-status")).to_have_text("Searching…")
    expect(app_page.get_by_role("option", name="Add Dom to this dig", exact=True)).to_be_enabled()
    bounds = field.bounding_box()
    assert bounds["width"] <= 512
    assert bounds["x"] + bounds["width"] <= width
    assert abs(card.bounding_box()["y"] - card_top) < 1
    assert abs(tabs.bounding_box()["y"] - tabs_top) < 1
    held[0].fulfill(
        json={
            "items": local
            + [
                {"name": "Dóm", "profile_url": "https://tidal.com/browse/artist/7"},
                {
                    "name": "Dom Dolla",
                    "provider_label": "Tidal",
                    "profile_url": "https://tidal.com/browse/artist/8",
                },
                {"name": "Dom Two", "provider_label": "Beatport"},
                {"name": "Dom Three", "provider_label": "Tidal"},
                {"name": "Dom Four", "provider_label": "Tidal"},
                {"name": "Dom Five", "provider_label": "Beatport"},
            ],
            "errors": [{"provider": "beatport", "message": "Beatport search is unavailable."}],
        }
    )
    expect(options).to_have_text(["Dom Trusted", "Dom", "Dom Dolla", "Dom Two", "Dom Three"])
    assert abs(card.bounding_box()["y"] - card_top) < 1
    menu = app_page.locator(".dig-matches").bounding_box()
    assert menu["y"] >= bounds["y"] + bounds["height"]
    assert menu["y"] + menu["height"] > card_top
    assert app_page.evaluate(
        "([x, y]) => !!document.elementFromPoint(x, y)?.closest('.dig-matches')",
        [menu["x"] + 24, card_top + 8],
    )
    expect(app_page.locator(".dig-search-status")).to_have_count(0)
    expect(app_page.locator(".dig-matches a, .dig-matches .lucide-plus")).to_have_count(0)
    expect(app_page.locator(".dig-matches")).not_to_contain_text("search is unavailable")
    expect(app_page.locator(".dig-matches")).not_to_contain_text("Use profile")
    field.press("Escape")
    expect(app_page.locator(".dig-matches")).to_be_hidden()
    assert abs(card.bounding_box()["y"] - card_top) < 1
    field.press("ArrowDown")
    expect(app_page.locator(".dig-matches")).to_be_visible()
    field.press("ArrowUp")
    field.press("Enter")
    expect(field).to_have_value("")
    expect(app_page.locator(".dig-matches")).to_be_hidden()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both", "Dom Trusted"])
    assert data["dig"].rows[-1]["name"] == "Dom Trusted"
    field.fill("dom")
    app_page.get_by_role("option", name="Add Dom to this dig", exact=True).click()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both", "Dom Trusted", "Dom"])
    assert data["dig"].rows[-1]["name"] == "Dom"


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("combined_local", [False, True])
def test_dig_can_readd_fisher_and_hides_external_duplicates(app_page, width, combined_local):
    app_page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(app_page)
    data["dig"].rows[0]["name"] = "Fisher"
    database = {"name": "Fisher", "person_id": 1}
    candidates = [
        {
            "name": "FISHER" if i == 7 else "Fisher",
            "provider": "tidal",
            "provider_label": "Tidal",
            "external_id": str(i),
            "profile_url": f"https://tidal.com/browse/artist/{i}",
        }
        for i in (7, 8)
    ]

    def search(route):
        local = parse_qs(urlparse(route.request.url).query).get("catalogue") == ["false"]
        items = [database] + ([] if local and not combined_local else candidates)
        route.fulfill(json={"items": items})

    app_page.route("**/api/people/search?*", search)
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    with app_page.expect_response(
        lambda response: (
            "/api/people/search?" in response.url and "catalogue=false" not in response.url
        )
    ):
        field.fill("fisher")
    choices = app_page.locator(".dig-matches [role=option]")
    expect(choices).to_have_count(1)
    expect(choices).to_have_attribute("aria-label", "Add Fisher to this dig")
    expect(choices).to_be_enabled()
    expect(choices).to_have_attribute("aria-selected", "true")
    expect(app_page.locator(".dig-matches")).not_to_contain_text("Use profile")
    with app_page.expect_response(
        lambda response: (
            response.url.endswith("/api/digs/selectors") and response.request.method == "POST"
        )
    ):
        field.press("Enter")
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_attribute(
        "href", "?view=people&person=1"
    )
    expect(app_page.locator(".dig-footer > [role=status]")).to_have_count(0)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_attribute(
        "href", "?view=people&person=1"
    )
    assert len(data["dig"].rows) == 1
    writes = [
        json.loads(body)
        for method, path, body in data["calls"]
        if method == "POST" and path == "/api/digs/selectors"
    ]
    assert len(writes) == 1
    assert writes[0]["name"] == "Fisher" and writes[0]["refresh"] is True
    assert "profile_url" not in writes[0]


def test_dig_explains_old_server_instead_of_showing_path_validation(app_page):
    mock_app(app_page)
    failure = {
        "detail": [
            {
                "type": "int_parsing",
                "loc": ["path", "person_id"],
                "msg": "Input should be a valid integer",
            }
        ]
    }
    app_page.route("**/api/people/history?*", lambda r: r.fulfill(status=422, json=failure))
    app_page.route("**/api/people/search?*", lambda r: r.fulfill(status=422, json=failure))
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    app_page.get_by_role("tab", name="History", exact=True).click()
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Restart Crate Digger"
    )
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).not_to_contain_text(
        "integer"
    )
    app_page.get_by_role("tab", name="On Deck", exact=True).click()
    app_page.get_by_role("combobox", name="Add an artist or DJ").fill("New DJ")
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Restart Crate Digger"
    )
    app_page.get_by_role("option", name="Add “New DJ”").click()
    app_page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "New DJ"])


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("reduced", [False, True])
def test_dig_history_sidebar_and_icon_feedback(app_page, width, reduced):
    app_page.set_viewport_size({"width": width, "height": 1000})
    app_page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    data = mock_app(app_page)
    # Hold each bar at its first frame until the assertions seek its actual CSS animation.
    app_page.add_style_tag(
        content="""
        :root { --motion-progress: 1000ms; --ease-standard: linear; }
        .dig-model-fit [data-slot="progress-indicator"] { animation-play-state: paused; }
    """
    )
    history = {
        "total": 1,
        "items": [
            {
                "name": "Both",
                "person_id": 1,
                "checked_at": "2026-10-18T00:00:00Z",
                "waiting_until": "2099-10-25T00:00:00Z",
                "sets": [
                    {
                        "title": "Harbour Sessions",
                        "url": "https://example.test/set",
                        "recorded_at": "2026-10-12",
                    }
                ],
                "recommendations": [
                    {
                        "track_id": i,
                        "title": title,
                        "artist": "Producer",
                        "verdict": verdict,
                        "links": [],
                        "model_fit": model_fit,
                    }
                    for i, title, verdict, model_fit in [
                        (1, "Liked track", "up", 1.0),
                        (2, "Disliked track", "down", 0.876),
                        (3, "Skipped track", "dismiss", 0.0),
                        (
                            4,
                            "Unreviewed track with a long remix title that should stay on one line",
                            None,
                            None,
                        ),
                    ]
                ],
            }
        ],
    }
    app_page.route("**/api/people/history?*", lambda r: r.fulfill(json=history))
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    app_page.get_by_role("tab", name="History", exact=True).click()
    expect(app_page.locator(".dig-history-person")).to_have_count(1)
    expect(app_page.locator(".dig-history-add")).to_be_visible()
    first = app_page.locator(".dig-history-person .dig-history-select")
    expect(first).to_have_attribute("aria-pressed", "true")
    expect(first).to_be_focused()
    expect(app_page.get_by_role("button", name="Refresh sets", exact=True)).to_have_count(0)
    first.click()
    artist = app_page.locator(".dig-history-detail h2 a")
    assert artist.evaluate(
        "e => getComputedStyle(e).color === getComputedStyle(e.parentElement).color"
    )

    expect(app_page.get_by_role("link", name="Harbour Sessions")).to_be_visible()
    expect(app_page.locator(".dig-track")).to_have_count(4)
    expect(app_page.get_by_role("heading", name="Sets checked", level=3)).to_be_visible()
    expect(app_page.get_by_role("heading", name="Recommended tracks", level=3)).to_be_visible()
    sets_toggle = app_page.get_by_role("button", name="Sets checked", exact=True)
    songs_toggle = app_page.get_by_role("button", name="Recommended tracks", exact=True)
    sets_toggle.click()
    expect(sets_toggle).to_have_attribute("aria-expanded", "false")
    expect(app_page.get_by_role("link", name="Harbour Sessions")).to_be_hidden()
    expect(songs_toggle).to_have_attribute("aria-expanded", "true")
    sets_toggle.click()
    songs_toggle.click()
    expect(app_page.locator(".dig-track")).to_have_count(0)
    expect(app_page.get_by_role("link", name="Harbour Sessions")).to_be_visible()
    songs_toggle.click()
    card = app_page.locator(".dig-history-content")
    expect(app_page.locator(".dig-history-person .dig-history-content")).to_have_count(0)
    inset = card.evaluate("e => parseFloat(getComputedStyle(e).paddingLeft)")
    title = songs_toggle.locator("span").first
    assert abs(title.bounding_box()["x"] - card.bounding_box()["x"] - inset) < 1
    assert (
        abs(app_page.locator(".dig-track").first.bounding_box()["x"] - title.bounding_box()["x"])
        < 1
    )
    expect(app_page.locator(".dig-track .track-title strong")).to_have_text(
        [
            "Liked track",
            "Disliked track",
            "Skipped track",
            "Unreviewed track with a long remix title that should stay on one line",
        ]
    )
    expect(app_page.get_by_role("button", name="Play Liked track", exact=True)).to_have_count(0)
    assert all(row.bounding_box()["height"] <= 60 for row in app_page.locator(".dig-track").all())
    expect(app_page.locator(".dig-review")).to_have_count(3)
    bars = app_page.get_by_role("progressbar")
    expect(bars).to_have_count(3)
    for bar, value in zip(bars.all(), [100, 87.6, 0], strict=True):
        expect(bar).to_have_attribute("aria-valuenow", str(value))
        expect(bar).to_have_accessible_name(re.compile("Assessment for"))
        indicator = bar.locator('[data-slot="progress-indicator"]')
        timing = indicator.evaluate("""e => {
            const animation = e.getAnimations().find(a => a.animationName === 'dig-fit-fill');
            if (!animation) return null;
            animation.currentTime = 500;
            return animation.effect.getTiming();
        }""")
        if reduced:
            assert timing is None
        else:
            assert timing["duration"] == 1000
            assert timing["easing"] == "linear"
            offset = indicator.evaluate("e => new DOMMatrix(getComputedStyle(e).transform).m41")
            assert offset == pytest.approx(-bar.bounding_box()["width"] * (1 - value / 200), abs=1)
            indicator.evaluate("e => e.getAnimations().forEach(a => a.finish())")
        offset = indicator.evaluate("e => new DOMMatrix(getComputedStyle(e).transform).m41")
        assert offset == pytest.approx(-bar.bounding_box()["width"] * (1 - value / 100), abs=1)
    expect(app_page.locator(".dig-recommendations")).not_to_contain_text("%")
    expect(app_page.locator(".dig-track").last.locator(".dig-model-fit")).to_have_count(0)
    for row in app_page.locator(".dig-track").all():
        assert row.evaluate("e => e.scrollWidth <= e.clientWidth")
        bar = row.locator(".dig-model-fit")
        if bar.count():
            assert bar.evaluate(
                "e => getComputedStyle(e).backgroundColor === "
                "getComputedStyle(e.parentElement).backgroundColor"
            )
            bounds, track_bounds = bar.bounding_box(), row.bounding_box()
            assert bounds["height"] == 2
            assert bounds["width"] == track_bounds["width"]
            assert bounds["y"] + bounds["height"] == pytest.approx(
                track_bounds["y"] + track_bounds["height"], abs=1
            )
    expect(app_page.get_by_role("img", name="Liked", exact=True)).to_be_visible()
    expect(app_page.get_by_role("img", name="Disliked", exact=True)).to_be_visible()
    expect(app_page.get_by_role("img", name="Skipped", exact=True)).to_be_visible()
    assert all(not s for s in app_page.locator(".dig-review").all_text_contents())
    expect(app_page.locator(".dig-history")).not_to_contain_text("Added")
    expect(app_page.locator(".dig-history-person .dig-history-select a")).to_have_count(0)
    app_page.locator("main").evaluate("e => e.scrollTop = 0")
    if width < 850:
        app_page.get_by_role("button", name="Back to history").click()
    app_page.get_by_role("tab", name="On Deck", exact=True).click()
    app_page.get_by_role("button", name="Remove Both").click()
    app_page.get_by_role("tab", name="History", exact=True).click()
    app_page.locator(".dig-history-person .dig-history-select").click()
    expect(app_page.get_by_role("button", name="Add Both to this dig")).to_have_count(0)
    if not reduced:
        app_page.locator('.dig-model-fit [data-slot="progress-indicator"]').evaluate_all(
            """elements => elements.forEach(e => e.getAnimations().forEach(a => {
                a.pause(); a.currentTime = 1;
            }))"""
        )
    if width < 850:
        app_page.get_by_role("button", name="Back to history").click()
    expect(app_page.get_by_role("combobox", name="Search history")).to_be_visible()
    app_page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(app_page.get_by_role("progressbar")).to_have_count(0)
    assert not app_page.evaluate(
        "document.getAnimations().some(a => a.animationName === 'dig-fit-fill')"
    )
    assert not any(path == "/api/runs" and method == "POST" for method, path, _ in data["calls"])
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# The paged history regression covers both return paths. Keep a single-result
# card and phone dialog here, plus both back controls for On Deck.
@pytest.mark.parametrize(
    ("width", "origin", "browser_back"),
    [
        (390, "next", True),
        (390, "next", False),
        (1440, "next", True),
        (1440, "next", False),
        (390, "history-sidebar", True),
        (1440, "history-card", False),
    ],
)
def test_dig_artist_links_return_to_the_originating_tab(app_page, width, origin, browser_back):
    page = app_page
    page.set_viewport_size({"width": width, "height": 1000})
    mock_app(page)
    page.route(
        "**/api/people/1?*",
        lambda r: r.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    page.route(
        "**/api/people/history?*",
        lambda r: r.fulfill(
            json={
                "items": [
                    {
                        "person_id": 1,
                        "name": "Both",
                        "sets": [],
                        "recommendations": [],
                        "checked_at": "2026-10-26",
                    }
                ],
                "total": 1,
            }
        ),
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    if origin.startswith("history"):
        page.get_by_role("tab", name="History", exact=True).click()
        card = page.locator(".dig-history-person")
        expect(card.locator("dt")).to_have_text(["Last dig:", "Sets checked:", "Recommended:"])
        expect(card.locator("dd").nth(1)).to_have_text("0")
        expect(card.locator("dd").nth(2)).to_have_text("0")
        if origin == "history-sidebar":
            card.get_by_role("button", name="View last dig for Both").click()
            link = page.locator(".dig-history-detail h2").get_by_role(
                "link", name="Both", exact=True
            )
        else:
            link = card.get_by_role("link", name="Both", exact=True)
    else:
        link = page.locator(".dig-selector").get_by_role("link", name="Both", exact=True)
    expect(link).to_have_attribute("href", "?view=people&person=1")
    page.evaluate("window.digNavigationSentinel = true")
    link.click()
    expect(page.locator("#person-heading")).to_have_text("Both")
    assert page.evaluate("window.digNavigationSentinel")
    if browser_back:
        page.go_back()
    else:
        page.get_by_role("button", name="Back", exact=True).click()
    expect(page.locator("#heading")).to_have_text(
        "History" if origin.startswith("history") else "On Deck"
    )
    if width < 850 and origin == "history-sidebar":
        expect(page.get_by_role("dialog", name="Last dig")).to_be_visible()
        page.get_by_role("button", name="Back to history").click()
    expect(
        page.get_by_role(
            "tab", name="History" if origin.startswith("history") else "On Deck", exact=True
        )
    ).to_have_attribute("aria-selected", "true")
    assert page.evaluate("window.digNavigationSentinel")
    if origin.startswith("history"):
        expect(page.locator(".dig-history-person")).to_have_count(1)
        assert "tab=history" in page.url
        page.reload()
        expect(page.get_by_role("tab", name="History", exact=True)).to_have_attribute(
            "aria-selected", "true"
        )
    else:
        expect(page.locator(".dig-selector")).to_have_count(1)


def paged_history(page, *, checked):
    rows = [
        {
            "person_id": i,
            "name": f"DJ {i:03}",
            "sets": [],
            "recommendations": [],
            **({"checked_at": "2026-10-26"} if checked else {}),
            "completed_at": "2026-10-26",
        }
        for i in range(1, 81)
    ]
    offsets = []

    def history(route):
        query = parse_qs(urlparse(route.request.url).query)
        search = query.get("contains", [""])[0]
        offset, limit = int(query["offset"][0]), int(query["limit"][0])
        offsets.append(offset)
        matches = [row for row in rows if search.casefold() in row["name"].casefold()]
        route.fulfill(json={"items": matches[offset : offset + limit], "total": len(matches)})

    page.route("**/api/people/history?*", history)
    page.route(
        "**/api/people/44?*",
        lambda r: r.fulfill(
            json={
                "person_id": 44,
                "name": "DJ 044",
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    return offsets


def select_second_history_page_artist(page):
    with page.expect_response(
        lambda response: (
            "/api/people/history?" in response.url
            and parse_qs(urlparse(response.url).query).get("contains") == ["DJ"]
        )
    ):
        page.get_by_role("combobox", name="Search history").fill("DJ")
        page.get_by_role("option", name="Contains “DJ”", exact=True).click()
    cards = page.locator(".dig-history-person")
    expect(cards).to_have_count(30)
    page.wait_for_function("!document.activeViewTransition")
    cards.last.scroll_into_view_if_needed()
    expect(cards).to_have_count(60)
    card = cards.filter(
        has=page.get_by_role("link", name="DJ 044", exact=True, include_hidden=True)
    )
    select = card.get_by_role(
        "button", name="View last dig for DJ 044", exact=True, include_hidden=True
    )
    select.click()
    expect(select).to_have_attribute("aria-pressed", "true")
    return card, select


# Both desktop widths use the same inspector. Exercise every entry/cache/back
# combination on desktop and on the phone, where returning can reopen a dialog.
@pytest.mark.parametrize("entrypoint", ["card", "sidebar"])
@pytest.mark.parametrize(
    ("width", "cold", "browser_back"),
    [
        (390, False, False),
        (390, False, True),
        (390, True, False),
        (390, True, True),
        (1440, False, False),
        (1440, True, True),
        (2135, False, True),
        (2135, True, False),
    ],
)
def test_history_artist_back_restores_selection_filter_and_scroll(
    app_page, width, entrypoint, cold, browser_back
):
    page = app_page
    page.set_viewport_size({"width": width, "height": 900})
    if cold:
        page.emulate_media(reduced_motion="no-preference")
    mock_app(page)
    offsets = paged_history(page, checked=True)
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    card, select = select_second_history_page_artist(page)
    if entrypoint == "card":
        if width < 850:
            page.get_by_role("button", name="Back to history").click()
            expect(select).to_be_focused()
        link = card.get_by_role("link", name="DJ 044", exact=True)
    else:
        link = page.locator(".dig-history-detail h2").get_by_role("link", name="DJ 044", exact=True)
    link.scroll_into_view_if_needed()
    scroll_top = page.locator("main").evaluate("e => e.scrollTop")
    assert scroll_top > 1000
    link.click()
    expect(page.locator("#person-heading")).to_have_text("DJ 044")
    if cold:
        # A reload drops the query cache, so Back must fetch the saved pages again.
        page.reload()
        expect(page.locator("#person-heading")).to_have_text("DJ 044")
    if browser_back:
        page.go_back()
    else:
        page.get_by_role("button", name="Back", exact=True).click()
    expect(
        page.get_by_role("tab", name="History", exact=True, include_hidden=True)
    ).to_have_attribute("aria-selected", "true")
    expect(page.get_by_role("combobox", name="Search history", include_hidden=True)).to_have_value(
        ""
    )
    expect(select).to_have_attribute("aria-pressed", "true")
    page.wait_for_function("!document.activeViewTransition")
    page.wait_for_function(
        "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
        arg=scroll_top,
    )
    assert abs(page.locator("main").evaluate("e => e.scrollTop") - scroll_top) < 1
    if width < 850 and entrypoint == "sidebar":
        expect(page.get_by_role("dialog", name="Last dig")).to_be_visible()
        page.get_by_role("button", name="Back to history").click()
    expect(select).to_be_focused()
    expect(page.locator('.dig-history-select[aria-pressed="true"]')).to_have_count(1)
    if width > 850:
        expect(page.locator("#inspector h2")).to_have_text("DJ 044")
    assert 30 in offsets


@pytest.mark.parametrize("width", [2135, 1440, 390])
@pytest.mark.parametrize("reduced", [False, True])
def test_dig_tabs_restore_independent_scroll_search_selection_and_sections(
    app_page, width, reduced
):
    page = app_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    data = mock_app(page)
    for i in range(2, 31):
        data["dig"].add({"person_id": i, "name": f"Selector {i}"})
    paged_history(page, checked=False)
    page.get_by_role("button", name="New Dig", exact=True).click()
    field = page.get_by_role("combobox", name="Add an artist or DJ")
    field.fill("Unfinished artist query")
    field.press("Escape")
    expect(page.locator(".dig-selector")).to_have_count(30)
    page.wait_for_function("!document.activeViewTransition")
    page.locator(".dig-selector").nth(20).scroll_into_view_if_needed()
    deck_scroll = page.locator("main").evaluate("e => e.scrollTop")
    assert deck_scroll > 500
    # Activate without Playwright first scrolling the tab bar into view.
    page.get_by_role("tab", name="History", exact=True).dispatch_event("keydown", {"key": "Enter"})
    _, select = select_second_history_page_artist(page)
    page.get_by_role("button", name="Sets checked", exact=True).click()
    expect(page.get_by_role("button", name="Sets checked", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
        expect(select).to_be_focused()
    history_scroll = page.locator("main").evaluate("e => e.scrollTop")
    assert history_scroll > 1000
    for _ in range(2):
        page.get_by_role("tab", name="On Deck", exact=True).dispatch_event(
            "keydown", {"key": "Enter"}
        )
        expect(field).to_have_value("Unfinished artist query")
        page.wait_for_function("!document.activeViewTransition")
        page.wait_for_function(
            "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
            arg=deck_scroll,
        )
        page.get_by_role("tab", name="History", exact=True).dispatch_event(
            "keydown", {"key": "Enter"}
        )
        expect(page.get_by_role("combobox", name="Search history")).to_have_value("")
        expect(select).to_have_attribute("aria-pressed", "true")
        expect(select).to_be_focused()
        # Finish the snapshot animation before Playwright scrolls the card for its next click.
        page.wait_for_function("!document.activeViewTransition")
        page.wait_for_function(
            "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
            arg=history_scroll,
        )
        if width < 850:
            select.click()
        expect(page.get_by_role("button", name="Sets checked", exact=True)).to_have_attribute(
            "aria-expanded", "false"
        )
        if width < 850:
            page.get_by_role("button", name="Back to history").click()
            expect(select).to_be_focused()

    # The tab memories also survive the artist-page round trip.
    if width < 850:
        select.click()
    page.locator(".dig-history-detail h2").get_by_role("link", name="DJ 044", exact=True).click()
    expect(page.locator("#person-heading")).to_have_text("DJ 044")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(select).to_have_attribute("aria-pressed", "true")
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
    page.get_by_role("tab", name="On Deck", exact=True).dispatch_event("keydown", {"key": "Enter"})
    expect(field).to_have_value("Unfinished artist query")
    page.wait_for_function("!document.activeViewTransition")
    page.wait_for_function(
        "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
        arg=deck_scroll,
    )


def test_prepared_sets_are_ready_without_an_assessment_run(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both"])
    expect(app_page.get_by_role("link", name="Both @ Test Venue")).to_be_visible()
    expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    assert not any(method == "POST" and path == "/api/runs" for method, path, _ in data["calls"])
    assert not any(
        method == "POST" and path == "/api/digs/prepare" for method, path, _ in data["calls"]
    )


def test_late_search_response_cannot_replace_new_query_or_navigation(app_page):
    mock_app(app_page)
    held = []
    app_page.route("**/api/people/search?*", lambda r: held.append(r))
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    field.fill("First")
    expect(app_page.get_by_role("option", name="Add “First”")).to_be_visible()
    expect(app_page.locator(".dig-search-status")).to_have_text("Searching…")
    expect(app_page.locator(".dig-matches")).to_have_attribute("aria-busy", "true")
    field.fill("Second")
    expect(app_page.get_by_role("option", name="Add “Second”")).to_be_visible()
    old = [r for r in held if parse_qs(urlparse(r.request.url).query)["query"] == ["First"]]
    for route in old:
        route.fulfill(json={"items": [{"name": "Wrong old result"}]})
    expect(app_page.locator(".dig-matches")).not_to_contain_text("Wrong old result")
    expect(app_page.locator(".dig-matches")).to_have_attribute("aria-busy", "true")
    app_page.get_by_role("button", name="Artists", exact=True).click()
    for route in held:
        if parse_qs(urlparse(route.request.url).query)["query"] == ["Second"]:
            route.fulfill(json={"items": [{"name": "Late second result"}]})
    expect(app_page.locator("#workspace")).not_to_contain_text("Late second result")


def test_dig_controls_recover_if_run_finishes_after_navigation(app_page):
    mock_app(app_page)
    held = []

    def submit(route):
        if (
            route.request.method == "POST"
            and route.request.post_data_json["kind"] != "artwork-enrich"
        ):
            held.append(route)
        else:
            route.fallback()

    app_page.route("**/api/runs", submit)
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    app_page.get_by_role("button", name="Start dig", exact=True).click()
    expect(app_page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.get_by_role("combobox", name="Add an artist or DJ")).to_be_disabled()
    held[0].fulfill(json={"id": 5, "kind": "sync", "status": "done", "events": [], "result": {}})
    expect(app_page.get_by_role("combobox", name="Add an artist or DJ")).to_be_enabled()
    expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()


def test_history_playback_stays_on_dig_and_reuses_player(app_page):
    from test_web_playback import local_audio

    mock_app(app_page)
    songs = [
        {
            "track_id": i,
            "title": f"Song {i}",
            "artist": "Producer",
            "links": [{"provider": "tidal", "url": f"https://tidal.com/browse/track/{i}"}],
        }
        for i in (1, 2)
    ]
    app_page.route(
        "**/api/people/history?*",
        lambda r: r.fulfill(
            json={
                "total": 1,
                "items": [
                    {
                        "name": "Both",
                        "checked_at": "2026-10-18",
                        "waiting_until": "2026-10-25",
                        "sets": [],
                        "recommendations": songs,
                    }
                ],
            }
        ),
    )
    local_audio(app_page)
    app_page.route("**/api/tracks/2", lambda r: r.fulfill(json=songs[1]))
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    app_page.get_by_role("tab", name="History", exact=True).click()
    app_page.locator(".dig-history-person .dig-history-select").click()
    song = app_page.get_by_role("button", name="Play Song 1", exact=True)
    song.click()
    expect(app_page.locator("#playing strong")).to_have_text("Song 1")
    expect(app_page.locator("audio")).to_have_attribute("src", "/api/tracks/1/playback")
    expect(app_page.get_by_role("button", name="Pause Song 1", exact=True)).to_be_visible()
    app_page.get_by_role("button", name="Pause Song 1", exact=True).click()
    expect(song).to_be_visible()
    song.click()
    expect(app_page.get_by_role("button", name="Pause Song 1", exact=True)).to_be_visible()
    app_page.get_by_role("button", name="Next track", exact=True).click()
    expect(app_page.locator("#playing strong")).to_have_text("Song 2")
    expect(app_page.locator("audio")).to_have_count(1)
    expect(app_page.locator("#heading")).to_have_text("History")
    if app_page.viewport_size["width"] < 850:
        app_page.get_by_role("button", name="Back to history").click()
    app_page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both"])
    if app_page.viewport_size["width"] > 850:
        expect(app_page.locator("#inspector .dig-run-panel")).to_be_visible()
    else:
        expect(app_page.locator("#inspector")).to_be_hidden()


@pytest.mark.parametrize("width", [1440, 390])
def test_dig_history_empty_rows_show_search_outcomes_in_the_sidebar(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 1000})
    mock_app(app_page)
    rows = [
        {"name": "No new sets", "sets": [], "recommendations": None, "set_count": 0},
        {"name": "Older search", "sets": None, "recommendations": None, "set_count": 2},
    ]
    for row in rows:
        row.update(checked_at="2026-10-18T00:00:00Z", waiting_until="2099-10-25T00:00:00Z")
    rows[0]["waiting_until"] = "2020-10-25T00:00:00Z"
    app_page.route("**/api/people/history?*", lambda r: r.fulfill(json={"items": rows, "total": 2}))
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    app_page.get_by_role("tab", name="History", exact=True).click()
    expect(app_page.locator(".dig-history-person")).to_have_count(2)
    expect(app_page.locator(".dig-history-person [data-slot=accordion-trigger]")).to_have_count(0)
    expect(app_page.locator(".dig-history-person").first.locator("dt")).to_have_text(
        ["Last dig:", "Sets checked:", "Recommended:"]
    )
    expect(app_page.locator(".dig-history-person").nth(1).locator("dt")).to_have_text(
        ["Last dig:", "Sets checked:", "Recommended:", "Cooldown until:"]
    )
    expect(app_page.locator(".dig-history")).not_to_contain_text("Ready now")
    app_page.locator(".dig-history-select").first.click()
    expect(app_page.get_by_text("No new sets checked.", exact=True)).to_be_visible()
    expect(app_page.get_by_text("No recommendations from this dig.", exact=True)).to_be_visible()
    expect(app_page.locator(".dig-history-detail .empty-state-mark:visible")).to_have_count(2)
    if width < 850:
        app_page.get_by_role("button", name="Back to history").click()
    app_page.locator(".dig-history-select").nth(1).click()
    expect(app_page.get_by_text("Set titles weren't saved for this older dig.")).to_be_visible()
    expect(
        app_page.get_by_text("Recommendations weren't recorded for this older dig.")
    ).to_be_visible()
    if width < 850:
        app_page.get_by_role("button", name="Back to history").click()
    expect(app_page.locator(".dig-history-metadata").nth(1).locator("dd").nth(1)).to_have_text("2")
    expect(app_page.locator(".dig-history")).not_to_contain_text("Older dig details unavailable")
    expect(app_page.locator(".dig-history-metadata").nth(1).locator("dd").nth(2)).to_have_text("0")
    expect(app_page.locator(".dig-history")).not_to_contain_text("No saved details")
    for due in app_page.locator(".dig-due").all():
        assert due.evaluate(
            "e => e.getBoundingClientRect().height <= parseFloat(getComputedStyle(e).lineHeight) + 1"
        )
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_settings_activity_keeps_saved_history_when_connections_fail(app_page):
    data = mock_app(app_page)
    data["runs"].append(
        {
            "id": 1,
            "kind": "sync",
            "status": "done",
            "started_at": "2026-10-20T09:00:00Z",
            "result": {"queue": {"total": 42}},
            "events": [{"line": "Found 12 tracklists."}],
        }
    )
    app_page.route(
        "**/api/integrations", lambda r: r.fulfill(status=503, json={"detail": "Unavailable"})
    )
    app_page.get_by_role("button", name="Settings", exact=True).click()
    app_page.get_by_role("tab", name="Activity", exact=True).click()
    expect(app_page.locator("#workspace")).to_contain_text("42 current recommendations updated.")
    app_page.get_by_role("button", name="Details for Dig", exact=True).click()
    expect(app_page.locator(".saved-progress")).to_contain_text("Found 12 tracklists.")
    assert not [call for call in data["calls"] if call[0] in {"PATCH", "POST", "DELETE"}]


def test_discovery_choices_preserve_values_and_reconcile_failed_changes(app_page):
    data = mock_app(app_page)
    data["settings"]["search_target_exploration_share"] = 0.13333333333333333
    data["settings"]["freshness_half_life_days"] = 137
    before = data["settings"].copy()
    app_page.get_by_role("button", name="Settings", exact=True).click()
    app_page.get_by_role("tab", name="General", exact=True).click()
    expect(app_page.locator('[data-slot="button-group"]')).to_have_count(4)
    expect(app_page.get_by_role("slider")).to_have_count(0)
    expect(app_page.get_by_label("Fade over", exact=True)).to_have_count(0)
    app_page.get_by_role("tab", name="Connections", exact=True).click()
    app_page.get_by_role("tab", name="General", exact=True).click()
    expect(app_page.get_by_role("radiogroup", name="Track age")).to_have_count(0)
    expect(app_page.get_by_role("heading", name="Discovery", exact=True)).to_be_visible()
    assert data["settings"] == before
    assert not [call for call in data["calls"] if call[0] == "PATCH"]
    exploration = app_page.get_by_role("radiogroup", name="Explore")
    choose_setting(app_page, "Explore", "40%")
    expect(app_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Choose a larger value for this fixture"
    )
    expect(exploration.get_by_role("radio", name="40%", exact=True)).to_be_checked()
    choose_setting(app_page, "Explore", "30%")
    app_page.get_by_role("tab", name="Connections", exact=True).click()
    app_page.get_by_role("tab", name="General", exact=True).click()
    expect(exploration.get_by_role("radio", name="30%", exact=True)).to_be_checked()
    assert data["settings"] == {**before, "search_target_exploration_share": 0.3}
    app_page.reload()
    expect(app_page.get_by_role("tab", name="General", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(exploration.get_by_role("radio", name="30%", exact=True)).to_be_checked()
    app_page.set_viewport_size({"width": 390, "height": 844})
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
def test_artist_collection_lookup_updates_covers_and_plays_in_shared_player(app_page, width):
    from test_web_playback import local_audio

    app_page.set_viewport_size({"width": width, "height": 1000})
    mock_app(app_page)
    app_page.route(
        "https://resources.tidal.com/**",
        lambda route: route.fulfill(
            body='<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
            '<rect width="100" height="100" fill="#385d70"/></svg>',
            content_type="image/svg+xml",
        ),
    )
    songs = [
        {
            "track_id": tid,
            "title": f"Collection song {tid}",
            "artist": "Both",
            "genre": "House",
            "bpm": 128,
            "play_count": 3,
            "owned": True,
            "date_added": "2026-09-01" if tid == 501 else None,
            "links": [],
        }
        for tid in (501, 502, 503)
    ]
    state = {"ready": False}
    submitted = []
    app_page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "recommendations": {"items": [], "total": 0},
                "collection": {"items": songs, "total": 3},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )

    def start(route):
        body = route.request.post_data_json
        submitted.extend(body["params"]["track_ids"])
        route.fulfill(json={"id": 91, "status": "running", "kind": "artwork-enrich"})

    def snapshot(route):
        ids = parse_qs(urlparse(route.request.url).query).get("track_ids", [])
        route.fulfill(
            json={
                "items": [
                    {
                        "track_id": int(tid),
                        "links": [
                            {
                                "provider": "tidal",
                                "url": f"https://tidal.com/track/{tid}",
                                "artwork_url": f"https://resources.tidal.com/images/{tid}/320x320.jpg",
                            }
                        ]
                        if state["ready"] and int(tid) != 503
                        else [],
                    }
                    for tid in ids
                ],
                "people": [],
            }
        )

    app_page.route("**/api/runs", start)
    app_page.route("**/api/artwork?*", snapshot)
    app_page.route(
        "**/api/runs/91",
        lambda route: route.fulfill(
            json={"id": 91, "status": "done" if state["ready"] else "running"}
        ),
    )
    app_page.route(
        re.compile(r"/api/tracks/50[123]$"),
        lambda route: route.fulfill(
            json=next(song for song in songs if route.request.url.endswith(str(song["track_id"])))
        ),
    )
    calls = local_audio(app_page)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="Both", exact=True).click()
    collection = app_page.get_by_role("region", name="Collection", exact=True)
    cards = collection.locator(".profile-collection")
    expect(cards).to_have_count(3)
    expect(cards.first.locator(".row-cover")).to_have_attribute("data-artwork", "loading")
    expect(collection.get_by_role("button", name="Play Collection song 501")).to_have_count(0)
    state["ready"] = True
    play = collection.get_by_role("button", name="Play Collection song 501", exact=True)
    expect(play).to_be_visible()
    expect(cards.first.locator(".row-cover")).to_have_attribute("data-artwork", "ready")
    expect(cards.nth(2).locator(".row-cover")).to_have_attribute("data-artwork", "missing")
    expect(cards.nth(2).get_by_role("button")).to_have_count(0)
    expect(cards.first).to_contain_text("Plays:3")
    expect(cards.first).to_contain_text("House")
    assert not calls
    play.click()
    app_page.wait_for_function("!document.querySelector('audio').paused")
    expect(app_page.locator("#playing strong")).to_have_text("Collection song 501")
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    expect(app_page.locator(".player .review-actions")).to_have_count(0)
    if width == 390:
        app_page.locator(".mini-identity").click()
    indicator = app_page.locator("#detail-actions .collection-status")
    expect(indicator).to_have_attribute("aria-label", "Added to rekordbox: 1 Sept 2026")
    icon_box = indicator.bounding_box()
    provider_box = app_page.locator(".player-provider-link").bounding_box()
    assert icon_box["width"] == provider_box["width"] == 36
    assert icon_box["height"] == provider_box["height"] == 36
    if width > 850:
        assert abs(icon_box["y"] - provider_box["y"]) < 1
    indicator.hover()
    expect(app_page.locator('[role="tooltip"]:not([data-state="closed"])')).to_contain_text(
        "Added to rekordbox: 1 Sept 2026"
    )
    app_page.keyboard.press("Escape")
    if width == 390 and app_page.locator("#close-detail").is_visible():
        app_page.locator("#close-detail").click()
    app_page.evaluate("window.collectionAudio = document.querySelector('audio')")
    collection.get_by_role("button", name="Pause Collection song 501", exact=True).click()
    app_page.wait_for_function("document.querySelector('audio').paused")
    collection.get_by_role("button", name="Play Collection song 501", exact=True).click()
    app_page.wait_for_function("!document.querySelector('audio').paused")
    if width == 390:
        app_page.locator(".mini-identity").click()
    app_page.get_by_role("button", name="Next track", exact=True).click()
    expect(app_page.locator("#playing strong")).to_have_text("Collection song 502")
    expect(indicator).to_have_attribute("aria-label", "Added to rekordbox: Date unknown")
    expect(app_page.locator(".player .review-actions")).to_have_count(0)
    expect(app_page.get_by_role("button", name="Next track", exact=True)).to_be_disabled()
    assert app_page.evaluate("window.collectionAudio === document.querySelector('audio')")
    assert all(tid in submitted for tid in (501, 502, 503))
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [2135, 1440, 390])
@pytest.mark.parametrize(
    "genre", ["Tech House", "Drum & Bass", "Progressive House / Melodic House & Techno"]
)
def test_collection_song_genre_tags_keep_card_metadata_balanced(app_page, width, genre):
    app_page.set_viewport_size({"width": width, "height": 900})
    mock_app(app_page)
    app_page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "role": "dj",
                "collection": {
                    "items": [
                        {
                            "track_id": 1,
                            "artist": "Both",
                            "title": "Collected song",
                            "genre": genre,
                            "bpm": 128,
                            "musical_key": "4A",
                            "play_count": 12,
                            "date_added": "2026-09-01",
                            "links": [],
                        }
                    ],
                    "total": 1,
                },
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="Both", exact=True).click()
    card = app_page.locator(".profile-collection")
    tag = card.get_by_role("list", name="Genre", exact=True).get_by_role("listitem")
    expect(tag).to_have_text(genre)
    metadata = card.locator(".profile-collection-metadata")
    for row in metadata.locator(":scope > div").all():
        key, value = row.locator("dt").bounding_box(), row.locator("dd").bounding_box()
        assert abs(key["y"] + key["height"] / 2 - value["y"] - value["height"] / 2) < 1
    if genre in ("Tech House", "Drum & Bass"):
        genre_box = tag.bounding_box()
        assert genre_box["height"] < 28
        rows = metadata.locator("dt")
        assert abs(rows.nth(1).bounding_box()["y"] - rows.first.bounding_box()["y"] - 30) < 1
        assert abs(rows.nth(2).bounding_box()["y"] - rows.nth(1).bounding_box()["y"] - 30) < 1
    meta_box = metadata.bounding_box()
    details = card.locator(".profile-track-select").bounding_box()
    if width == 390:
        assert meta_box["y"] >= details["y"] + details["height"]
    else:
        assert meta_box["x"] >= details["x"] + details["width"]
    if width == 390 and len(genre) > 20:
        assert tag.bounding_box()["width"] >= 120
    assert card.evaluate("el => el.scrollWidth <= el.clientWidth")
    assert (
        tag.bounding_box()["x"] + tag.bounding_box()["width"]
        <= card.bounding_box()["x"] + card.bounding_box()["width"] - 15
    )
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [2600, 2135, 1800, 1440, 390])
def test_profile_sections_page_independently_and_use_shared_set_links(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    mock_app(app_page)
    tracks = [
        {
            "track_id": i,
            "title": f"Track {i}",
            "artist": "Both",
            "links": [{"provider": "tidal", "url": f"https://tidal.com/track/{i}"}],
        }
        for i in range(25)
    ]
    tracks[0]["verdict"] = "up"
    tracks[0].update(
        recommended_at="2026-10-01",
        reviewed_at="2026-10-02",
        genre="Tech House",
        bpm=128,
        musical_key="4A",
        play_count=0,
        last_played="2026-10-03",
        date_added="2026-09-01",
    )
    tracks[1].update(genre="House", bpm=132, musical_key="8A")
    long_title = "A very long track name with an extended original mix and remix credits " * 3
    long_artist = "Both, Another Producer, Featured Vocalist and a Special Guest " * 3
    tracks[2].update(title=long_title, artist=long_artist)
    sets = [
        {
            "title": f"Both @ Venue {i}",
            "url": f"https://example.test/set/{i}",
            "recorded_at": "2026-10-20",
        }
        for i in range(25)
    ]

    def profile(route):
        offset = int(parse_qs(urlparse(route.request.url).query).get("offset", [0])[0])
        route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "role": "dj",
                "artwork": [
                    {
                        "provider": "catalogue",
                        "provider_label": "Catalogue",
                        "profile_url": "https://example.test/artist/1",
                    }
                ],
                **{
                    key: {"items": rows[offset : offset + 20], "total": len(rows)}
                    for key, rows in [
                        ("recommendations", tracks),
                        ("collection", tracks),
                        ("tracklists", sets),
                    ]
                },
            }
        )

    app_page.route("**/api/people/1?*", profile)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="Both", exact=True).click()
    profile_view = app_page.locator(".person-profile")
    expect(profile_view.get_by_role("link", name="Catalogue")).to_have_attribute(
        "href", "https://example.test/artist/1"
    )
    expect(profile_view.get_by_role("button", name="Listen 25")).to_have_attribute(
        "aria-expanded", "true"
    )
    expect(app_page.locator("h1:visible")).to_have_text("Both")
    for section in ("recommendations", "collection"):
        card = profile_view.locator(f".profile-section-{section} .profile-item-card").nth(2)
        for text in card.locator(".track-title strong, .track-title > span").all():
            assert text.evaluate("""el => {
                const style = getComputedStyle(el);
                return style.whiteSpace === 'nowrap' && style.textOverflow === 'ellipsis'
                    && el.clientHeight <= parseFloat(style.lineHeight) + 1
                    && el.scrollWidth > el.clientWidth;
            }""")
        expect(card.locator(".track-title strong")).to_have_css("font-size", "16px")
    review_box = profile_view.locator(".profile-section-recommendations").bounding_box()
    collection_box = profile_view.locator(".profile-section-collection").bounding_box()
    if width > 1000:
        assert collection_box["x"] >= review_box["x"] + review_box["width"]
        recommendation_cards = profile_view.locator(".profile-recommendation")
        collection_cards = profile_view.locator(".profile-section-collection .profile-item-card")
        for index in range(3):
            recommendation = recommendation_cards.nth(index).bounding_box()
            collected = collection_cards.nth(index).bounding_box()
            assert recommendation["height"] >= 120
            assert abs(recommendation["height"] - collected["height"]) < 1
            if collected["width"] >= 512:
                assert collected["height"] <= 160
            recommendation_title = (
                recommendation_cards.nth(index).locator(".track-title").bounding_box()
            )
            collection_title = collection_cards.nth(index).locator(".track-title").bounding_box()
            for title, card in (
                (recommendation_title, recommendation),
                (collection_title, collected),
            ):
                assert abs(title["y"] + title["height"] - card["y"] - card["height"] + 16) < 1
        recommended_facts = recommendation_cards.first.locator(
            ".profile-dates dt"
        ).first.bounding_box()
        collected_facts = collection_cards.first.locator(".profile-dates dt").first.bounding_box()
        recommended_card = recommendation_cards.first.bounding_box()
        collected_card = collection_cards.first.bounding_box()
        for facts, card in (
            (recommended_facts, recommended_card),
            (collected_facts, collected_card),
        ):
            assert facts["x"] > card["x"] and facts["y"] >= card["y"] + 16
            assert facts["y"] + facts["height"] < card["y"] + card["height"]
        first_box = recommendation_cards.nth(0).bounding_box()
        second_box = recommendation_cards.nth(1).bounding_box()
        assert abs(second_box["y"] - first_box["y"] - first_box["height"] - 12) < 1
    else:
        assert collection_box["y"] >= review_box["y"] + review_box["height"]
    if width > 2000:
        sets_box = profile_view.locator(".profile-section-tracklists").bounding_box()
        assert sets_box["x"] >= collection_box["x"] + collection_box["width"]
        assert abs(sets_box["width"] - collection_box["width"]) < 1
        assert abs(review_box["width"] - collection_box["width"]) < 1
    expect(
        profile_view.locator(".profile-section-recommendations .profile-item-card")
    ).to_have_count(20)
    reviews = profile_view.get_by_role("region", name="Listen", exact=True)
    expect(reviews.locator(".profile-item-card").first).to_contain_text("Liked")
    if width > 1000:
        assert reviews.evaluate("""el => {
            const main = el.closest('main');
            const availableBottom = main.getBoundingClientRect().bottom
                - parseFloat(getComputedStyle(main).paddingBottom);
            return Math.abs(el.getBoundingClientRect().bottom - availableBottom) < 2;
        }""")
    app_page.route("**/api/tracks/0", lambda r: r.fulfill(json=tracks[0]))
    reviews.get_by_role("button", name="Play Track 0", exact=True).click()
    expect(app_page.locator(".player").get_by_text("Track 0", exact=True)).to_be_visible()
    reviews.locator(".profile-item-card").nth(19).scroll_into_view_if_needed()
    expect(reviews.get_by_text("Track 24", exact=True)).to_be_attached()
    expect(profile_view.get_by_role("button", name="Collection 25")).to_have_attribute(
        "aria-expanded", "true"
    )
    collection = profile_view.get_by_role("region", name="Collection", exact=True)
    expect(collection.get_by_text("Track 0", exact=True)).to_be_visible()
    expect(collection.locator(".row-cover")).to_have_count(20)
    first = collection.locator(".profile-item-card").first
    activity = first.locator(".profile-collection-activity")
    expect(activity.locator("dt")).to_have_text(["Plays:", "Last played:", "Added:"])
    expect(activity.locator("dd")).to_have_text(["0", "3 Oct 2026", "1 Sept 2026"])
    metadata = first.locator(".profile-collection-metadata")
    expect(metadata.locator("dt")).to_have_text(["Genre:", "BPM:", "Key:"])
    expect(metadata.get_by_role("list", name="Genre").get_by_role("listitem")).to_have_text(
        "Tech House"
    )
    details_box = first.locator(".profile-track-select").bounding_box()
    metadata_box = metadata.bounding_box()
    if width == 390:
        assert metadata_box["y"] > details_box["y"] + details_box["height"]
    else:
        assert metadata_box["x"] >= details_box["x"] + details_box["width"]
    label_boxes = [label.bounding_box() for label in metadata.locator("dt").all()]
    value_boxes = [value.bounding_box() for value in metadata.locator("dd").all()]
    card_box = first.bounding_box()
    play_box = first.locator(".profile-playback-overlay").bounding_box()
    assert abs(play_box["x"] - card_box["x"] - 16) < 1
    assert abs(play_box["y"] - card_box["y"] - 16) < 1
    second_metadata = (
        collection.locator(".profile-item-card").nth(1).locator(".profile-collection-metadata")
    )
    assert abs(second_metadata.locator("dt").first.bounding_box()["x"] - label_boxes[0]["x"]) < 1
    assert abs(second_metadata.locator("dd").first.bounding_box()["x"] - value_boxes[0]["x"]) < 1
    if card_box["width"] > 640:
        for facts in (activity, metadata):
            first_label = facts.locator("dt").first.bounding_box()
            assert abs(first_label["y"] - card_box["y"] - 16) < 4
        for index in range(3):
            activity_label = activity.locator("dt").nth(index).bounding_box()
            metadata_label = metadata.locator("dt").nth(index).bounding_box()
            assert abs(activity_label["y"] - metadata_label["y"]) < 1
    for facts in (activity, metadata):
        keys, values = facts.locator("dt"), facts.locator("dd")
        label_gap = facts.evaluate("""el => {
            const labels = [...el.querySelectorAll('dt')];
            const widest = Math.max(...labels.map(label => {
                const range = document.createRange();
                range.selectNodeContents(label);
                return range.getBoundingClientRect().width;
            }));
            return el.querySelector('dd').getBoundingClientRect().left
                - labels[0].getBoundingClientRect().left - widest;
        }""")
        assert 7 <= label_gap <= 9
        for index in range(keys.count()):
            key_box, value_box = keys.nth(index).bounding_box(), values.nth(index).bounding_box()
            assert abs(key_box["x"] - keys.first.bounding_box()["x"]) < 1
            assert abs(value_box["x"] - values.first.bounding_box()["x"]) < 1
            if index:
                previous = keys.nth(index - 1).bounding_box()
                assert key_box["y"] >= previous["y"] + previous["height"]
    assert first.evaluate("el => el.scrollWidth <= el.clientWidth")
    collection.locator(".profile-item-card").nth(19).scroll_into_view_if_needed()
    if width > 1000:
        collection.evaluate("el => { el.scrollTop = el.scrollHeight; }")
    expect(collection.get_by_text("Track 24", exact=True)).to_be_attached()
    expect(profile_view.get_by_role("button", name="Sets 25")).to_have_attribute(
        "aria-expanded", "true"
    )
    sets_region = profile_view.get_by_role("region", name="Sets", exact=True)
    expect(sets_region.locator(".appearance-event").first).to_have_text("Both @ Venue 0")
    expect(sets_region.locator(".appearance-event").first).to_have_attribute("target", "_blank")
    expect(sets_region.locator("img")).to_have_count(0)
    sets_region.locator(".profile-item-card").nth(19).scroll_into_view_if_needed()
    expect(sets_region.get_by_text("Both @ Venue 24", exact=True)).to_be_attached()
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for section in ("recommendations", "collection"):
        card = profile_view.locator(f".profile-section-{section} .profile-item-card").nth(2)
        button = card.get_by_role("button", name=f"Play {long_title}", exact=True)
        button.scroll_into_view_if_needed()
        button.focus()
        expect(button).not_to_have_attribute("data-slot", "tooltip-trigger")
        for selector, value in [("strong", long_title), ("span", long_artist)]:
            text = card.locator(f".track-title > {selector}")
            app_page.mouse.move(0, 0)
            expect(app_page.get_by_role("tooltip")).to_have_count(0)
            text.hover()
            expect(app_page.get_by_role("tooltip", name=value, exact=True)).to_be_visible()
            expect(text).not_to_have_attribute("title")
    profile_view.get_by_role("button", name="Back").click()
    expect(
        app_page.get_by_role("button", name="Increase Selector affinity for Both", exact=True)
    ).to_be_visible()
    app_page.go_forward()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("metadata", [True, False])
@pytest.mark.parametrize("has_biography", [True, False])
def test_profile_biography_uses_plain_text_and_shared_read_more_dialog(
    app_page, width, metadata, has_biography
):
    app_page.set_viewport_size({"width": width, "height": 1000})
    data = mock_app(app_page)
    data["affinity_values"] = {"producer": 0.25, "selector": -0.2}
    biography = (
        "A producer and DJ. " * 40 + "\n\nA second paragraph. <script>bad()</script>"
        if has_biography
        else None
    )
    app_page.route(
        "https://resources.tidal.com/images/profile-fixture.jpg",
        lambda route: route.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="180" height="180"><rect width="180" height="180" fill="white"/></svg>',
        ),
    )
    app_page.route(
        "**/api/people/1?*",
        lambda r: r.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "role": "dj",
                "affinities": {
                    "person_id": 1,
                    "name": "Both",
                    "roles": {
                        role: {"value": value, "automatic": value, "adjustment": 0}
                        for role, value in [("producer", 0.25), ("selector", -0.2)]
                    },
                    "collection_song_count": 6,
                    "average_plays_per_song": 2,
                    "applied": False,
                },
                "last_played": "2026-10-03" if metadata else None,
                "last_played_track": (
                    {"track_id": 12, "artist": "Both", "title": "Latest collected song"}
                    if metadata
                    else None
                ),
                "liked_tracks": 2,
                "skipped_tracks": 1,
                "disliked_tracks": 0,
                "search_waits": (
                    [{"source": "Catalogue", "until": "2026-10-28T12:00:00Z"}] if metadata else []
                ),
                "collection": {"items": [], "total": 6},
                "recommendations": {"items": [], "total": 3},
                "tracklists": {"items": [], "total": 4},
                "artwork": [
                    {
                        "provider": "tidal",
                        "provider_label": "Tidal",
                        "profile_url": "https://tidal.com/artist/1",
                        "url": "https://resources.tidal.com/images/profile-fixture.jpg",
                        "biography": biography,
                        "biography_source": "Editorial staff",
                    },
                    {
                        "provider": "beatport",
                        "provider_label": "Beatport",
                        "profile_url": "https://www.beatport.com/artist/both/2",
                    },
                ],
            }
        ),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.locator(".profile-hero-identity h1")).to_have_text("Both")
    card = app_page.locator(".profile-heading")
    expect(card.get_by_role("meter", name="Producer affinity for Both")).to_have_attribute(
        "aria-valuetext", "+0.25"
    )
    expect(card.get_by_role("meter", name="Selector affinity for Both")).to_have_attribute(
        "aria-valuetext", "-0.2"
    )
    expect(card.locator(".artist-affinity-track")).to_have_count(2)
    facts = card.locator(".profile-facts")
    expect(facts.get_by_role("heading", name="Reviews", exact=True)).to_be_visible()
    expect(
        card.locator(".profile-controls").get_by_role("heading", name="Trust Settings", exact=True)
    ).to_be_visible()
    links_parent = card.locator(".profile-hero-identity")
    for provider, label in [("tidal", "Tidal"), ("beatport", "Beatport")]:
        link = links_parent.get_by_role("link", name=f"Open Both in {label}", exact=True)
        expect(link).to_be_visible()
        expect(link.locator(f'svg[data-provider-icon="{provider}"]')).to_be_visible()
        expect(link).to_have_text("")
        link.hover()
        expect(app_page.get_by_role("tooltip")).to_have_text(f"{label} profile")
        app_page.keyboard.press("Escape")
        expect(app_page.get_by_role("tooltip")).not_to_be_visible()
    expect(facts.get_by_role("link")).to_have_count(0)
    expect(facts.locator(".profile-person-metadata dd").nth(0)).to_have_text("2")
    expect(facts.locator(".profile-person-metadata dd").nth(1)).to_have_text("1")
    expect(facts.locator(".profile-person-metadata dd").nth(2)).to_have_text("0")
    expect(facts.locator(".profile-person-metadata dt")).to_have_text(
        ["Liked:", "Skipped:", "Disliked:"] + (["Cooldown until:"] if metadata else [])
    )
    expect(card).not_to_contain_text("Last Played:")
    expect(card).not_to_contain_text("Latest collected song")
    expect(card).not_to_contain_text("Editorial staff")
    expect(card).not_to_contain_text("average lifetime plays")
    expect(card).not_to_contain_text("collected recordings")
    expect(card).not_to_contain_text("Collection:")
    expect(
        app_page.locator(".profile-section-collection").get_by_role("button").first
    ).to_have_text("Collection6")
    expect(
        app_page.locator(".profile-section-recommendations").get_by_role("button").first
    ).to_have_text("Listen3")
    expect(
        app_page.locator(".profile-section-tracklists").get_by_role("button").first
    ).to_have_text("Sets4")
    if metadata:
        expect(card.locator("time[datetime='2026-10-28T12:00:00Z']")).to_be_visible()
    else:
        expect(card.locator(".profile-controls dl")).to_have_count(0)
    label_colour = facts.locator("dt").first.evaluate("el => getComputedStyle(el).color")
    assert card.locator(".artist-affinity > span").evaluate_all(
        "els => els.map(el => getComputedStyle(el).color)"
    ) == [label_colour, label_colour]
    assert app_page.locator(".profile-biography script").count() == 0
    # The content and controls do not change at intermediate breakpoints.
    # Exercise every geometry on the same profile, ending at the original width.
    for viewport in (1440, 2135, 1280, 1440) if width == 1440 else (390, 1024, 390):
        resize_and_settle(app_page, viewport, 1000)
        check_profile_layout(app_page, card, facts, links_parent, metadata, has_biography)
    if not has_biography:
        expect(card.locator(".profile-details")).to_have_count(0)
        expect(card.get_by_role("button", name="Read more", exact=True)).to_have_count(0)
        expect(card).not_to_contain_text("No biography")
        return
    expect(card.get_by_role("heading", name="Bio", exact=True)).to_be_visible()
    app_page.get_by_role("button", name="Read more", exact=True).click()
    dialog = app_page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name="Bio of Both")).to_be_visible()
    expect(dialog).to_contain_text("A second paragraph. <script>bad()</script>")
    assert dialog.locator("script").count() == 0
    dialog.press("Escape")
    expect(dialog).to_be_hidden()


def check_profile_layout(app_page, card, facts, links_parent, metadata, has_biography):
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    links = links_parent.locator(".profile-links")
    expect(links).to_be_visible()
    links_box = links.bounding_box()
    name_box = links_parent.locator("h1").bounding_box()
    assert links_box["y"] + links_box["height"] <= name_box["y"]
    if metadata:
        next_search = facts.locator("dl > div").last
        expect(next_search.locator("dt")).to_have_text("Cooldown until:")
        cooldown_label = next_search.locator("dt")
        label_box = cooldown_label.bounding_box()
        assert (
            label_box["height"]
            <= cooldown_label.evaluate("el => parseFloat(getComputedStyle(el).lineHeight)") + 1
        )
        assert next_search.locator("dd").bounding_box()["x"] >= (
            label_box["x"] + label_box["width"]
        )
        expect(next_search.locator("time")).to_have_text(re.compile(r"^\d{1,2} [A-Z][a-z]{2}$"))
        reviews = facts.locator("dl > div").nth(2).bounding_box()
        assert next_search.bounding_box()["y"] >= reviews["y"] + reviews["height"]
    identity = card.locator(".profile-portrait").bounding_box()
    metadata_box = facts.bounding_box()
    controls = card.locator(".profile-controls").bounding_box()
    card_box = card.bounding_box()
    available_width = app_page.locator(".person-profile").bounding_box()["width"]
    assert abs(card_box["width"] - available_width) < 1
    if available_width > 1024:
        assert metadata_box["x"] >= identity["x"] + identity["width"]
        assert controls["x"] >= metadata_box["x"] + metadata_box["width"]
        assert abs(metadata_box["y"] - controls["y"]) < 1
        if has_biography:
            details = card.locator(".profile-details").bounding_box()
            assert details["x"] >= identity["x"] + identity["width"]
            assert metadata_box["x"] >= details["x"] + details["width"]
            assert abs(details["y"] - metadata_box["y"]) < 1
        else:
            assert abs(metadata_box["x"] - identity["x"] - identity["width"] - 24) < 1
    elif available_width > 832 and has_biography:
        assert metadata_box["y"] >= identity["y"] + identity["height"]
        assert controls["x"] >= metadata_box["x"] + metadata_box["width"]
    elif available_width > 832:
        assert abs(metadata_box["x"] - identity["x"] - identity["width"] - 24) < 1
        assert controls["x"] >= metadata_box["x"] + metadata_box["width"]
    else:
        previous = identity
        if has_biography:
            previous = card.locator(".profile-details").bounding_box()
            assert previous["y"] >= identity["y"] + identity["height"]
        assert metadata_box["y"] >= previous["y"] + previous["height"]
        assert controls["y"] >= metadata_box["y"] + metadata_box["height"]
    image_box = card.locator(".profile-hero-image").bounding_box()
    assert image_box["width"] <= card_box["width"]
    expect(card.locator(".profile-hero-image")).not_to_have_css("mask-image", "none")
    expect(card.get_by_role("button", name="Back", exact=True)).to_have_css(
        "background-color", "rgba(0, 0, 0, 0.5)"
    )
    assert card.locator(".artist-affinity-track").first.bounding_box()["width"] >= 100


@pytest.mark.parametrize("width", [1440, 390])
def test_profile_pickaxe_stays_in_sync_with_artists_and_on_deck(app_page, width):
    page = app_page
    page.set_viewport_size({"width": width, "height": 1000})
    data = mock_app(page)
    page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "recommendations": {"items": [], "total": 0},
                "collection": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    page.get_by_role("button", name="Artists", exact=True).click()
    page.get_by_role("button", name="Both", exact=True).click()
    toggle = page.locator(".profile-heading .profile-dig-toggle")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle.locator("svg")).to_have_class(re.compile("lucide-pickaxe"))
    card_box = page.locator(".profile-heading").bounding_box()
    toggle_box = toggle.bounding_box()
    assert abs(toggle_box["y"] - card_box["y"] - 16) < 1
    assert abs(toggle_box["x"] + toggle_box["width"] - card_box["x"] - card_box["width"] + 16) < 1
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    expect(page.locator(".person-profile h1")).to_have_text("Both")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page.locator("button.person-add")).to_have_attribute("aria-pressed", "false")
    page.get_by_role("button", name="Both", exact=True).click()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.reload()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with page.expect_response(
        lambda response: (
            response.request.method == "POST" and response.url.endswith("/api/digs/prepare")
        )
    ):
        page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator(".dig-grid .dig-person-name")).to_have_text(["Both"])
    assert all(
        method == "GET" or path.startswith("/api/digs/selectors") or path == "/api/digs/prepare"
        for method, path, _ in data["calls"]
    )
    assert [
        json.loads(body) for method, path, body in data["calls"] if path == "/api/digs/prepare"
    ] == [{"source": "test", "refresh": False}]


def test_direct_profile_back_falls_back_to_people(app_page):
    mock_app(app_page)
    app_page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(status=503, json={"detail": "Profile unavailable"}),
    )
    app_page.goto("http://crate.test/?view=people&person=1")
    app_page.get_by_role("button", name="Back", exact=True).click()
    expect(app_page).to_have_url("http://crate.test/?view=people")
    expect(app_page.locator(".person-row")).to_have_count(1)


@pytest.mark.parametrize("width", [1440, 390])
def test_profile_card_hover_playback_reviews_and_dates(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 1000})
    mock_app(app_page)
    errors = []
    app_page.on("pageerror", lambda error: errors.append(str(error)))
    songs = [
        {
            "track_id": 2,
            "title": "Profile song",
            "artist": "Both",
            "recommended_at": "2026-10-20",
            "reviewed_at": "2026-10-21",
            "verdict": "up",
            "links": [{"provider": "tidal", "url": "https://tidal.com/track/2"}],
        },
        {"track_id": 3, "title": "Unreviewed song", "artist": "Both"},
    ]
    verdicts = {2: "up", 3: None}
    saved = []
    detail_reads = []
    mode = {"response": "ok"}
    app_page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "recommendations": {"items": songs, "total": 2},
                "collection": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )

    def track_route(route):
        path = urlparse(route.request.url).path
        tid = int(path.split("/")[3])
        if path.endswith("/review"):
            verdict = json.loads(route.request.post_data)["verdict"]
            saved.append((tid, verdict))
            if mode["response"] != "rejected":
                verdicts[tid] = None if verdict == "clear" else verdict
            route.fulfill(status=500 if mode["response"] != "ok" else 200, json={})
        elif path.endswith("/playback"):
            route.fulfill(status=404, json={"detail": "Fixture has no audio"})
        else:
            detail_reads.append(tid)
            route.fulfill(
                json={
                    **next(song for song in songs if song["track_id"] == tid),
                    "review": verdicts[tid],
                }
            )

    app_page.route(re.compile(r"/api/tracks/[23](?:/|$)"), track_route)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    person_card = app_page.locator(".person-row").first
    expect(person_card.get_by_role("button", name="Both", exact=True)).to_be_visible()
    app_page.get_by_role("button", name="Both", exact=True).click()
    cards = app_page.locator(".profile-recommendation")
    card = cards.first
    expect(card.locator("time[datetime='2026-10-20']")).to_have_text("20 Oct 2026")
    expect(card.locator("time[datetime='2026-10-21']")).to_have_text("21 Oct 2026")
    expect(cards.nth(1)).not_to_contain_text("Reviewed:")
    assert card.locator(".review-actions button").evaluate_all(
        "els => els.map(el => el.getAttribute('aria-label'))"
    ) == ["Dislike Profile song", "Skip Profile song", "Like Profile song"]
    buttons = card.locator(".review-actions button")
    boxes = [buttons.nth(i).bounding_box() for i in range(3)]
    assert boxes[0]["x"] < boxes[1]["x"] < boxes[2]["x"]
    assert abs(boxes[0]["y"] - boxes[2]["y"]) < 1
    app_page.mouse.move(0, 0)
    background = card.evaluate("el => getComputedStyle(el).backgroundColor")
    expect(card.locator(".profile-playback-overlay")).to_have_css("opacity", "0")
    cards.nth(1).hover()
    expect(cards.nth(1).locator(".track-play")).to_have_count(0)
    expect(
        cards.nth(1).get_by_role("button", name="Play Unreviewed song", exact=True)
    ).to_have_count(0)
    card.hover()
    artwork_box = card.locator(".row-cover").bounding_box()
    overlay_box = card.locator(".profile-playback-overlay").bounding_box()
    card_box = card.bounding_box()
    assert abs(artwork_box["x"] - card_box["x"]) < 1
    assert abs(artwork_box["y"] - card_box["y"]) < 1
    assert abs(artwork_box["height"] - card_box["height"]) < 1
    assert artwork_box["width"] > overlay_box["width"]
    assert card.locator(".row-cover").evaluate(
        "el => getComputedStyle(el).maskImage.includes('linear-gradient')"
    )
    playback_padding = overlay_box["x"] - card_box["x"]
    assert abs(playback_padding - 16) < 1
    assert abs(overlay_box["y"] - card_box["y"] - 16) < 1
    assert overlay_box["width"] == overlay_box["height"] == 32
    icon_box = card.locator(".track-play").bounding_box()
    assert (
        abs(icon_box["x"] + icon_box["width"] / 2 - overlay_box["x"] - overlay_box["width"] / 2) < 1
    )
    assert (
        abs(icon_box["y"] + icon_box["height"] / 2 - overlay_box["y"] - overlay_box["height"] / 2)
        < 1
    )
    for row in cards.all():
        title_box = row.locator(".track-title").bounding_box()
        dates_box = row.locator(".profile-recommendation-dates").bounding_box()
        artwork_box = row.locator(".row-cover").bounding_box()
        actions_box = row.locator(".review-actions").bounding_box()
        row_box = row.bounding_box()
        assert abs(artwork_box["width"] - min(220, row_box["width"] * 0.75)) < 1
        assert abs(title_box["x"] - row_box["x"] - 16) < 1
        assert title_box["y"] >= row_box["y"] + 48
        if width == 390:
            assert dates_box["y"] >= title_box["y"] + title_box["height"]
        else:
            assert dates_box["x"] >= title_box["x"] + title_box["width"]
        assert row_box["height"] <= 220
        assert actions_box["y"] + actions_box["height"] <= title_box["y"]
        assert abs(actions_box["y"] - row_box["y"] - 16) < 1
        assert (
            abs(actions_box["x"] + actions_box["width"] - row_box["x"] - row_box["width"] + 16) < 1
        )
        date_keys = row.locator(".profile-recommendation-dates dt")
        date_values = row.locator(".profile-recommendation-dates dd")
        for index in range(date_keys.count()):
            key_box = date_keys.nth(index).bounding_box()
            value_box = date_values.nth(index).bounding_box()
            assert abs(key_box["x"] - date_keys.first.bounding_box()["x"]) < 1
            assert abs(value_box["x"] - date_values.first.bounding_box()["x"]) < 1
            if index:
                previous = date_keys.nth(index - 1).bounding_box()
                assert key_box["y"] >= previous["y"] + previous["height"]
        assert row.evaluate("el => el.scrollWidth <= el.clientWidth")
    expect(card.locator(".profile-playback-overlay")).to_have_css("opacity", "1")
    assert card.evaluate("el => getComputedStyle(el).backgroundColor") != background
    card.get_by_role("button", name="Like Profile song", exact=True).click()
    expect(card.get_by_role("button", name="Like Profile song", exact=True)).to_have_attribute(
        "aria-pressed", "false"
    )
    assert saved == [(2, "clear")]
    expect(card).not_to_contain_text("Reviewed:")
    expect(app_page.locator("#playing strong")).to_have_text("Discovery")
    assert 2 not in detail_reads
    mode["response"] = "saved-error"
    card.get_by_role("button", name="Skip Profile song", exact=True).click()
    expect(card.get_by_role("button", name="Skip Profile song", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(card).to_contain_text("Reviewed:")
    mode["response"] = "rejected"
    card.get_by_role("button", name="Dislike Profile song", exact=True).click()
    expect(card.get_by_role("button", name="Skip Profile song", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(card.get_by_role("button", name="Dislike Profile song", exact=True)).to_have_attribute(
        "aria-pressed", "false"
    )
    # Clicking the card's date area also activates playback, without a nested button.
    dates_box = card.locator(".profile-recommendation-dates").bounding_box()
    app_page.mouse.click(
        dates_box["x"] + dates_box["width"] / 2, dates_box["y"] + dates_box["height"] / 2
    )
    expect(app_page.locator("#playing strong")).to_have_text("Profile song")
    app_page.locator("audio").evaluate("""el => {
        Object.defineProperty(el, 'paused', {value: false, configurable: true});
        el.pause = () => {
            Object.defineProperty(el, 'paused', {value: true, configurable: true});
            el.dispatchEvent(new Event('pause'));
        };
        el.dispatchEvent(new Event('play'));
    }""")
    expect(card.get_by_role("button", name="Pause Profile song", exact=True)).to_be_visible()
    overlay_box = card.locator(".profile-playback-overlay").bounding_box()
    card_box = card.bounding_box()
    pause_box = card.locator(".track-play").bounding_box()
    assert abs(overlay_box["y"] - card_box["y"] - 16) < 1
    assert overlay_box["width"] == overlay_box["height"] == 32
    assert (
        abs(pause_box["y"] + pause_box["height"] / 2 - overlay_box["y"] - overlay_box["height"] / 2)
        < 1
    )
    card.get_by_role("button", name="Pause Profile song", exact=True).click()
    expect(card.get_by_role("button", name="Play Profile song", exact=True)).to_be_visible()
    assert len(saved) == 3
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert errors == []


@pytest.mark.parametrize("width", [1440, 390])
def test_artwork_tasks_never_show_notifications_across_screens(app_page, width):
    page = app_page
    page.set_viewport_size({"width": width, "height": 900})
    page.clock.install()
    data = mock_app(page)
    artwork = {"id": 1, "kind": "artwork-enrich", "status": "running", "events": []}
    data["runs"].append(artwork)
    page.route(
        "**/api/tracks/reviewed?*", lambda route: route.fulfill(json={"items": [], "total": 0})
    )
    page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "recommendations": {"items": [], "total": 0},
                "collection": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )

    def quiet():
        expect(page.locator("main")).to_be_visible()
        expect(page.locator("#run, [data-sonner-toaster], .run-banner")).to_have_count(0)
        expect(page.get_by_role("button", name="Dismiss", exact=True)).to_have_count(0)

    for status in ("running", "done", "failed", "blocked"):
        # Resume first so completion remains in shared state throughout navigation.
        artwork["status"] = "running"
        page.goto("http://crate.test/?view=activity")
        expect(
            page.get_by_role("button", name="Details for Load artwork", exact=True)
        ).to_be_visible()
        artwork["status"] = status
        page.clock.fast_forward(1300)
        quiet()
        for label in ("General", "Connections"):
            page.get_by_role("tab", name=label, exact=True).click()
            quiet()
        page.get_by_role("button", name="Listen", exact=True).click()
        quiet()
        page.get_by_role("tab", name="Reviewed", exact=True).click()
        quiet()
        page.get_by_role("button", name="Artists", exact=True).click()
        quiet()
        page.get_by_role("button", name="Both", exact=True).click()
        expect(page.locator(".person-profile h1")).to_have_text("Both")
        quiet()
        page.get_by_role("button", name="New Dig", exact=True).click()
        quiet()


@pytest.mark.parametrize("width", [1440, 390])
def test_artists_restore_directory_profile_and_sidebar_after_refresh(app_page, width):
    page = app_page
    page.set_viewport_size({"width": width, "height": 900})
    mock_app(page)
    artists = [{"person_id": i, "name": f"Artist {i}"} for i in range(1, 62)]
    songs = [
        {
            "track_id": i,
            "title": f"Artist song {i}",
            "artist": "Artist 61",
            "links": [{"provider": "tidal", "url": f"https://tidal.com/track/{i}"}],
        }
        for i in range(101, 146)
    ]

    def directory(route):
        query = parse_qs(urlparse(route.request.url).query)
        offset = int(query["offset"][0])
        limit = int(query["limit"][0])
        search = query.get("contains", [""])[0]
        matches = [artist for artist in artists if search.casefold() in artist["name"].casefold()]
        route.fulfill(json={"items": matches[offset : offset + limit], "total": len(matches)})

    def profile(route):
        query = parse_qs(urlparse(route.request.url).query)
        offset = int(query.get("offset", ["0"])[0])
        route.fulfill(
            json={
                "person_id": 61,
                "name": "Artist 61",
                "recommendations": {"items": songs[offset : offset + 20], "total": len(songs)},
                "collection": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        )

    page.route("**/api/people?*", directory)
    page.route(re.compile(r".*/api/people/\d+(?:\?.*)?$"), profile)
    page.route("**/api/tracks/145", lambda r: r.fulfill(json={**songs[-1], "appearances": []}))
    page.route(
        "**/api/tracks/145/playback*", lambda r: r.fulfill(status=404, json={"detail": "No audio"})
    )
    page.get_by_role("button", name="Artists", exact=True).click()
    cards = page.locator(".person-row")
    expect(cards).to_have_count(12)
    cards.last.scroll_into_view_if_needed()
    expect(cards).to_have_count(42)
    cards.last.scroll_into_view_if_needed()
    expect(cards).to_have_count(61)
    page.get_by_role("button", name="Artist 61", exact=True).scroll_into_view_if_needed()
    page.locator("main").evaluate("e => e.scrollTop = 5000")
    position = page.locator("main").evaluate("e => e.scrollTop")
    page.wait_for_function(
        "y => JSON.parse(sessionStorage.getItem('crate-digger-library-artists')).scrollTop === y",
        arg=position,
    )
    page.reload()
    expect(cards).to_have_count(61)
    page.wait_for_function(
        "y => { const e = document.querySelector('main'); return Math.abs(e.scrollTop - Math.min(y, e.scrollHeight - e.clientHeight)) < 2; }",
        arg=position,
    )
    artist = page.get_by_role("button", name="Artist 61", exact=True)
    artist.scroll_into_view_if_needed()
    departure = page.locator("main").evaluate("e => e.scrollTop")
    page.wait_for_function(
        "y => JSON.parse(sessionStorage.getItem('crate-digger-library-artists')).scrollTop === y",
        arg=departure,
    )
    artist.click()
    expect(page.locator(".person-profile h1")).to_have_text("Artist 61")
    region = page.get_by_role("region", name="Listen", exact=True)
    region.scroll_into_view_if_needed()
    region.locator(".profile-track").last.scroll_into_view_if_needed()
    expect(region.locator(".profile-track")).to_have_count(40)
    region.locator(".profile-track").last.scroll_into_view_if_needed()
    expect(region.locator(".profile-track")).to_have_count(45)
    region.get_by_role("button", name="Play Artist song 145", exact=True).click()
    page.locator(".person-profile").get_by_role("button", name=re.compile(r"^Collection")).click()
    page.evaluate(
        "() => Promise.all(document.getAnimations().map(a => a.finished.catch(() => {})))"
    )
    section_position = region.evaluate("e => e.scrollTop")
    profile_position = page.locator("main").evaluate("e => e.scrollTop")
    page.reload()
    expect(page.locator(".person-profile h1")).to_have_text("Artist 61")
    expect(region.locator(".profile-track")).to_have_count(45)
    page.wait_for_function(
        "y => Math.abs(document.querySelector('.profile-section-recommendations .profile-rows').scrollTop - y) < 2",
        arg=section_position,
    )
    expect(
        page.locator(".person-profile").get_by_role("button", name=re.compile(r"^Collection"))
    ).to_have_attribute("aria-expanded", "false")
    page.wait_for_function(
        "y => { const e = document.querySelector('main'); return Math.abs(e.scrollTop - Math.min(y, e.scrollHeight - e.clientHeight)) < 2; }",
        arg=profile_position,
    )
    expect(page.locator("#playing strong")).to_have_text("Artist song 145")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(cards).to_have_count(61)
    page.wait_for_function(
        "y => { const e = document.querySelector('main'); return Math.abs(e.scrollTop - Math.min(y, e.scrollHeight - e.clientHeight)) < 2; }",
        arg=departure,
    )
    page.get_by_role("button", name="Toggle artist filters", exact=True).click()
    page.get_by_role("button", name="Filter artists", exact=True).click()
    page.get_by_role("combobox", name="Search artist filters").fill("Artist 61")
    page.get_by_role("option", name="Contains “Artist 61”", exact=True).click()
    expect(cards).to_have_count(1)
    page.reload()
    expect(page.get_by_role("button", name="Toggle artist filters", exact=True)).to_have_attribute(
        "aria-expanded", "true"
    )
    expect(page.get_by_role("button", name="Remove Contains: Artist 61 filter")).to_be_visible()
    expect(cards).to_have_count(1)


def test_profile_card_columns_align_and_only_truncated_names_have_hover_text(app_page):
    app_page.set_viewport_size({"width": 1900, "height": 1000})
    mock_app(app_page)
    title = "A very long track title with an extended remix and additional recording details"
    artist = "A very long artist credit featuring several collaborators and remixers"
    song = {
        "track_id": 2,
        "title": title,
        "artist": artist,
        "recommended_at": "2026-10-20",
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/2"}],
    }
    owned = {
        **song,
        "track_id": 4,
        "play_count": 5,
        "last_played": "2026-10-20",
        "date_added": "2026-09-01",
        "genre": "A longer personal genre name that can wrap within its column",
        "bpm": 128,
        "musical_key": "4A",
    }
    app_page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                "person_id": 1,
                "name": "Both",
                "recommendations": {
                    "items": [song, {**song, "track_id": 3, "title": "Short"}],
                    "total": 2,
                },
                "collection": {
                    "items": [owned, {**owned, "track_id": 5, "genre": "House"}],
                    "total": 2,
                },
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="Both", exact=True).click()
    cards = app_page.locator(".profile-song-card")
    expect(cards).to_have_count(4)
    for width in [1900, 1440, 1700]:
        app_page.set_viewport_size({"width": width, "height": 1000})
        # ResizeObserver updates card heights after responsive columns change. Check the whole
        # layout in one frame rather than comparing measurements from separate browser calls.
        app_page.wait_for_function("""() => {
            const cards = [...document.querySelectorAll('.profile-song-card')];
            const recommendations = [...document.querySelectorAll('.profile-recommendation')];
            const collection = [...document.querySelectorAll('.profile-collection')];
            const heights = cards.map(card => card.getBoundingClientRect().height);
            const titles = cards.map(card => card.querySelector('.track-title').getBoundingClientRect().width);
            return cards.length === 4 && recommendations.length === 2 && collection.length === 2
                && Math.max(...heights) - Math.min(...heights) < 1
                && Math.max(...titles) - Math.min(...titles) < 1
                && cards.every(card => card.scrollHeight <= card.clientHeight)
                && recommendations.every((card, index) =>
                    Math.abs(card.getBoundingClientRect().y - collection[index].getBoundingClientRect().y) < 1
                    && [...card.querySelectorAll('.profile-recommendation-dates time')]
                        .every(date => date.getClientRects().length === 1));
        }""")
    first = app_page.locator(".profile-recommendation").first
    for selector, value in [("strong", title), ("span", artist)]:
        text = first.locator(f".track-title > {selector}")
        app_page.mouse.move(0, 0)
        expect(app_page.get_by_role("tooltip")).to_have_count(0)
        text.hover()
        expect(app_page.get_by_role("tooltip", name=value, exact=True)).to_be_visible()
        expect(text).not_to_have_attribute("title")
    short = app_page.locator(".profile-recommendation").nth(1).locator(".track-title strong")
    short.hover()
    expect(app_page.get_by_role("tooltip")).to_have_count(0)
    expect(first.locator(".profile-track-select")).not_to_have_attribute(
        "data-slot", "tooltip-trigger"
    )
    first.get_by_role("button", name=f"Like {title}", exact=True).hover()
    expect(app_page.get_by_role("tooltip", name="Like", exact=True)).to_be_visible()


@pytest.mark.parametrize("width", [390, 1440])
def test_general_appearance_follows_system_and_preserves_choice(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 1000})
    app_page.emulate_media(color_scheme="light")
    data = mock_app(app_page)
    app_page.get_by_role("button", name="Settings", exact=True).click()
    appearance = app_page.get_by_role("radiogroup", name="Appearance", exact=True)
    expect(appearance.get_by_role("radio", name="Dark", exact=True)).to_be_checked()
    highlights = app_page.get_by_role("radiogroup", name="Highlight colour", exact=True)
    expect(highlights.get_by_role("radio", name="Violet", exact=True)).to_be_checked()
    colours = {
        "Violet": ("rgb(163, 138, 239)", "rgb(108, 77, 199)"),
        "Lime": ("oklch(0.841 0.238 128.85)", "oklch(0.532 0.157 131.589)"),
        "Cyan": ("oklch(0.789 0.154 211.53)", "oklch(0.52 0.105 223.128)"),
        "Pink": ("oklch(0.718 0.202 349.761)", "oklch(0.525 0.223 3.958)"),
        "Amber": ("oklch(0.828 0.189 84.429)", "oklch(0.555 0.163 48.998)"),
    }
    solids = {
        "Lime": "oklch(0.768 0.233 130.85)",
        "Cyan": "oklch(0.715 0.143 215.221)",
        "Pink": "oklch(0.656 0.241 354.308)",
        "Amber": "oklch(0.769 0.188 70.08)",
    }
    for colour, (dark, light) in colours.items():
        option = highlights.get_by_role("radio", name=colour, exact=True)
        option.click()
        expect(option).to_be_checked()
        expect(app_page.locator("html")).to_have_attribute("data-highlight", colour.lower())
        expect(appearance.locator('[data-mode="dark"] .preview-brand').first).to_have_css(
            "background-color", solids.get(colour, dark)
        )
        expect(appearance.locator('[data-mode="light"] .preview-brand').first).to_have_css(
            "background-color", solids.get(colour, light)
        )
        expect(option.locator("svg")).to_have_css("color", dark)
    for colour, (dark, _light) in colours.items():
        expect(highlights.get_by_role("radio", name=colour, exact=True).locator("svg")).to_have_css(
            "color", dark
        )
    expect(app_page.get_by_text("Highlight colour", exact=True)).to_have_count(0)
    headings = app_page.locator("#workspace h2")
    expect(headings).to_have_text(["Appearance", "Discovery", "Keyboard shortcuts"])
    discovery = app_page.locator(".discovery-settings .setting-choices").first
    assert abs(appearance.bounding_box()["width"] - discovery.bounding_box()["width"]) < 1
    dark_preview = appearance.get_by_role("radio", name="Dark", exact=True).locator(
        ".appearance-preview-pane"
    )
    light_preview = appearance.get_by_role("radio", name="Light", exact=True).locator(
        ".appearance-preview-pane"
    )
    expect(dark_preview).to_have_css("background-color", "rgb(8, 10, 14)")
    expect(light_preview).to_have_css("background-color", "rgb(229, 232, 238)")
    system_preview = appearance.get_by_role("radio", name="System", exact=True)
    expect(system_preview.locator(".appearance-preview-pane")).to_have_count(2)
    expect(system_preview.locator('[data-mode="light"]')).to_have_css(
        "clip-path", "inset(0px 50% 0px 0px)"
    )
    expect(system_preview.locator('[data-mode="dark"]')).to_have_css(
        "clip-path", "inset(0px 0px 0px 50%)"
    )
    appearance.get_by_role("radio", name="Light", exact=True).click()
    expect(app_page.locator("html")).not_to_have_class("dark")
    for colour, (_dark, light) in colours.items():
        expect(highlights.get_by_role("radio", name=colour, exact=True).locator("svg")).to_have_css(
            "color", light
        )
    expect(dark_preview).to_have_css("background-color", "rgb(8, 10, 14)")
    expect(light_preview).to_have_css("background-color", "rgb(229, 232, 238)")
    appearance.get_by_role("radio", name="System", exact=True).click()
    expect(appearance.get_by_role("radio", name="System", exact=True)).to_be_checked()
    app_page.emulate_media(color_scheme="dark")
    expect(app_page.locator("html")).to_have_class("dark")
    app_page.reload()
    expect(highlights.get_by_role("radio", name="Amber", exact=True)).to_be_checked()
    amber = highlights.get_by_role("radio", name="Amber", exact=True)
    amber.focus()
    amber.press("ArrowRight")
    violet = highlights.get_by_role("radio", name="Violet", exact=True)
    expect(violet).to_be_focused()
    violet.press("Space")
    expect(violet).to_be_checked()
    expect(appearance.get_by_role("radio", name="System", exact=True)).to_be_checked()
    app_page.emulate_media(color_scheme="light")
    expect(app_page.locator("html")).not_to_have_class("dark")
    expect(app_page.locator("#theme")).to_have_count(0)
    appearance.get_by_role("radio", name="Dark", exact=True).click()
    expect(appearance.get_by_role("radio", name="Dark", exact=True)).to_be_checked()
    expect(app_page.locator("html")).to_have_class("dark")
    assert not [call for call in data["calls"] if call[0] == "PATCH"]
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
def test_artists_catalogue_selection_saves_profile_then_filters_directory(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(app_page)
    saved = []
    app_page.route("https://resources.tidal.com/**", lambda r: r.fulfill(status=404, body=""))
    artist = {
        "name": "New Artist",
        "provider": "tidal",
        "provider_label": "Tidal",
        "external_id": "42",
        "artwork": [
            {
                "provider": "tidal",
                "external_id": "42",
                "url": "https://resources.tidal.com/images/portrait/320x320.jpg",
            }
        ],
    }

    def search(route):
        local = "catalogue=false" in route.request.url
        route.fulfill(json={"items": [] if local else [artist], "errors": []})

    def people(route):
        if route.request.method == "POST":
            saved.append(route.request.post_data_json)
            route.fulfill(status=201, json={**artist, "person_id": 42})
        elif "filter_options=true" in route.request.url:
            route.fulfill(json={"filter_options": {"artists": [], "genres": []}})
        else:
            filtered = "artists=42" in route.request.url
            route.fulfill(
                json={
                    "items": [{**artist, "person_id": 42, "role": "dj"}]
                    if filtered
                    else [{"person_id": 1, "name": "Existing Artist", "role": "dj"}],
                    "total": 1,
                    "limit": 30,
                    "offset": 0,
                }
            )

    app_page.route("**/api/people/search?*", search)
    app_page.route(re.compile(r".*/api/people(?:\?.*)?$"), people)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    field = app_page.get_by_role("combobox", name="Search artists")
    field.fill("New Artist")
    app_page.get_by_role("option", name="Add New Artist", exact=True).click()
    expect(field).to_have_value("")
    expect(app_page.locator('.people-grid [role="article"]')).to_have_count(1)
    expect(app_page.locator('.people-grid [role="article"]')).to_contain_text("New Artist")
    assert saved == [
        {
            "name": "New Artist",
            "provider": "tidal",
            "external_id": "42",
            "artwork_url": artist["artwork"][0]["url"],
        }
    ]
    assert not any(
        method == "POST" and path in ("/api/digs/selectors", "/api/runs")
        for method, path, _ in data["calls"]
    )
    app_page.reload()
    expect(app_page.locator('.people-grid [role="article"]')).to_contain_text("New Artist")


def test_artists_catalogue_save_failure_keeps_search_and_filters(app_page):
    mock_app(app_page)
    app_page.route(
        "**/api/people/search?*",
        lambda r: r.fulfill(
            json={
                "items": []
                if "catalogue=false" in r.request.url
                else [
                    {
                        "name": "New Artist",
                        "provider": "tidal",
                        "external_id": "42",
                        "provider_label": "Tidal",
                    }
                ],
                "errors": [],
            }
        ),
    )
    app_page.route(
        re.compile(r".*/api/people$"),
        lambda r: r.fulfill(status=500, json={"detail": "Could not save artist"}),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    field = app_page.get_by_role("combobox", name="Search artists")
    field.fill("New Artist")
    app_page.get_by_role("option", name="Add New Artist", exact=True).click()
    expect(app_page.get_by_role("alert")).to_contain_text("The request could not be completed")
    expect(field).to_have_value("New Artist")
    expect(app_page.get_by_role("option", name="Add New Artist", exact=True)).to_be_enabled()


def test_artists_search_hides_catalogue_duplicate_of_stored_artist(app_page):
    mock_app(app_page)

    def search(route):
        items = [{"name": "Both", "person_id": 1}]
        if "catalogue=false" not in route.request.url:
            items.append(
                {
                    "name": "Both",
                    "provider": "tidal",
                    "provider_label": "Tidal",
                    "external_id": "42",
                }
            )
        route.fulfill(json={"items": items, "errors": []})

    app_page.route("**/api/people/search?*", search)
    app_page.get_by_role("button", name="Artists", exact=True).click()
    field = app_page.get_by_role("combobox", name="Search artists")
    with app_page.expect_response(
        lambda response: (
            "/api/people/search?" in response.url and "catalogue=false" not in response.url
        )
    ):
        field.fill("Both")
    expect(app_page.get_by_role("option", name="Add Both", exact=True)).to_have_count(0)
