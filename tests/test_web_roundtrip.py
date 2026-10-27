"""Browser controls backed by the real API and an isolated fixture database."""

from urllib.parse import urlsplit

import pytest
from conftest import add_set, cache_assessments, own
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from web_helpers import choose

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app


@pytest.mark.parametrize("width", [1280, 390])
def test_activity_opens_stored_progress_safely_without_starting_a_run(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 844})
    with services.db.connect() as conn:
        run_id = services.db.runs.start(conn, "tracklists-fetch", {})
        services.db.runs.record(
            conn,
            run_id,
            "set_loading",
            3.5,
            '<img src=x onerror="window.progressExecuted=true"> source page',
            {},
        )
        services.db.runs.finish(conn, run_id, "failed", error="Source unavailable")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Activity", exact=True).click()
    expect(page.locator("#workspace")).to_contain_text("Source unavailable")
    page.get_by_role("article").filter(has_text="Find tracklists").get_by_role(
        "button", name="Details for Find tracklists", exact=True
    ).click()
    expect(page.locator("#workspace")).to_contain_text("source page")
    assert page.evaluate("window.progressExecuted") is None
    assert page.locator("#workspace img[src=x]").count() == 0
    page.get_by_role("button", name="Details for Find tracklists", exact=True).click()
    with services.db.connect() as conn:
        assert (
            conn.execute("SELECT COUNT(*) FROM runs WHERE kind != 'artwork-enrich'").fetchone()[0]
            == 1
        )


@pytest.fixture
def library_page(tmp_path, browser_page):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(services.db, "https://test/alpha", ["Alpha"], ["Beta - First"])
    add_set(services.db, "https://test/beta", ["Beta"], ["Other - Second"])
    services.settings_set("exploration_share", 0.133)
    cache_assessments(services)
    page = browser_page
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(request):
            url = urlsplit(request.request.url)
            assert url.netloc == "crate.test", "Browser tests must stay local"
            response = client.request(
                request.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                headers=request.request.headers,
                content=request.request.post_data,
            )
            request.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type", "text/plain"),
            )

        page.route("**/*", route)
        page.goto("http://crate.test/?view=queue#token=fixture")
        expect(page.locator(".track-row")).to_have_count(2)
        yield page, services
        page.context.close()


def test_people_preferences_round_trip_and_reorder_search_plan(library_page):
    page, services = library_page
    own(services.db, "Alpha - Collected", "Beta - Collected")

    def plan():
        return services.tracklists_fetch(dry_run=True)["sources"]["1001tracklists"]["plan"]

    assert plan()[0]["name"] == "Alpha"
    services.prefs_set("Beta", "producer", "less")
    page.get_by_role("button", name="Artists", exact=True).click()
    preference = page.locator("#workspace").get_by_label("Beta: DJ priority", exact=True)
    choose(preference, "favourite")
    expect(preference).to_have_text("Favourite")
    expect(preference).to_be_enabled()
    expect(page.locator("[data-sonner-toaster]")).to_have_count(0)
    assert plan()[0]["name"] == "Beta"
    choose(preference, "")
    expect(preference).to_have_text("Neutral")
    expect(preference).to_be_enabled()
    expect(page.locator("[data-sonner-toaster]")).to_have_count(0)
    # Wait for the server-backed refresh, not merely the select's immediate value.
    expect(preference).to_be_enabled()
    assert plan()[0]["name"] == "Alpha"
    assert services.prefs_list("producer")[0]["preference"] == "less"
    assert services.prefs_list("dj") == []


def test_tuning_fields_round_trip_without_overwriting_custom(library_page):
    page, services = library_page
    page.goto("http://crate.test/?view=tuning")
    expect(page).to_have_url("http://crate.test/?view=discovery")
    expect(page.get_by_role("tab", name="Taste", exact=True)).to_have_count(0)
    expect(page.get_by_role("heading", name="Taste", exact=True)).to_be_visible()
    expect(page.get_by_role("combobox", name="Wildcards", exact=True)).to_have_count(0)
    expect(page.get_by_role("combobox", name="Tracks per queue", exact=True)).to_have_count(0)
    assert services.settings_list()["exploration_share"] == 0.133
    before = services.settings_list()
    expect(page.get_by_role("combobox")).to_have_count(0)
    original_notes = services.settings_list()["notes"]
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        page.get_by_label("More of", exact=True).fill("Space for warm basslines")
    assert services.settings_list()["more_of"] == "Space for warm basslines"
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        page.get_by_label("Less of", exact=True).fill("Familiar-hit reworks")
    page.reload()
    expect(page.get_by_label("More of", exact=True)).to_have_value("Space for warm basslines")
    expect(page.get_by_label("Less of", exact=True)).to_have_value("Familiar-hit reworks")
    expect(page.get_by_label("Your notes", exact=True)).to_have_count(0)
    assert services.settings_list()["notes"] == original_notes
    for key in ("freshness_half_life_days", "search_target_exploration_share", "freshness_weight"):
        assert services.settings_list()[key] == before[key]

    expect(page.get_by_role("button", name="Save", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Add trait", exact=True)).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_discovery_choices_apply_individually_and_survive_reload(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    services.settings_set("freshness_half_life_days", 137)
    services.settings_set("search_target_exploration_share", 0.13375)
    before = services.settings_list()
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Discovery", exact=True).click()
    expect(page.locator("#settings-tabs [role=tab]")).to_have_text(
        ["Discovery", "Connections", "Artists", "Activity", "Shortcuts"]
    )
    expect(page.get_by_role("tab", name="Taste", exact=True)).to_have_count(0)
    expect(
        page.locator("#workspace > section").last.get_by_role("heading", name="Taste", exact=True)
    ).to_be_visible()
    expect(
        page.get_by_role("link", name="Manage DJ, producer and remixer preferences →")
    ).to_have_count(0)
    expect(page.get_by_label("More of", exact=True)).to_have_value(before["more_of"])
    expect(page.get_by_label("Less of", exact=True)).to_have_value(before["less_of"])
    exploration = page.get_by_role("radiogroup", name="Explore", exact=True)
    expect(page.get_by_role("radiogroup")).to_have_count(3)
    for group in page.get_by_role("radiogroup").all():
        expect(group.get_by_role("radio")).to_have_count(5)
    expect(page.get_by_role("slider")).to_have_count(0)
    # Opening the page selects the nearest choice without rewriting existing preferences.
    expect(exploration.get_by_role("radio", name="10%", exact=True)).to_be_checked()
    assert services.settings_list() == before
    expect(
        page.locator('[data-setting="search_target_exploration_share"] .setting-effect')
    ).to_have_text("Use 10% of searches to explore less familiar artists from your collection.")
    expected = before.copy()
    for group, choice, key, value in (
        ("Explore", "10%", "search_target_exploration_share", 0.1),
        ("Explore", "35%", "search_target_exploration_share", 0.35),
        ("Track age", "Off", "freshness_half_life_days", 0),
        ("Track age", "Slowly", "freshness_half_life_days", 180),
        ("Track age", "Quickly", "freshness_half_life_days", 30),
        ("Track age", "Very quickly", "freshness_half_life_days", 14),
        ("Track age", "Steadily", "freshness_half_life_days", 90),
        ("Popularity", "Strongly avoid", "popularity_preference", -1),
        ("Popularity", "Avoid", "popularity_preference", -0.5),
        ("Popularity", "No preference", "popularity_preference", 0),
        ("Popularity", "Prefer", "popularity_preference", 0.5),
        ("Popularity", "Strongly prefer", "popularity_preference", 1),
    ):
        option = page.get_by_role("radiogroup", name=group, exact=True).get_by_role(
            "radio", name=choice, exact=True
        )
        with page.expect_response(lambda r: r.request.method == "PATCH"):
            option.click()
        expect(option).to_be_checked()
        expected[key] = value
        assert services.settings_list() == expected
    # Native radio keyboard navigation moves exactly one choice.
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        page.get_by_role("radio", name="Strongly prefer", exact=True).press("ArrowLeft", delay=100)
    expected["popularity_preference"] = 0.5
    expect(page.get_by_role("radio", name="Prefer", exact=True)).to_be_checked()
    expect(page.locator('[data-setting="popularity_preference"] .setting-effect')).to_have_text(
        "Prefer popular tracks."
    )
    # Repeated clicks cannot clear the selection.
    page.get_by_text("Prefer", exact=True).click()
    for group in page.get_by_role("radiogroup").all():
        expect(group.locator('[role="radio"][aria-checked="true"]')).to_have_count(1)
    expect(page.get_by_role("button", name="Undo", exact=True)).to_have_count(0)
    expect(page.get_by_role("link", name="View recommendations →")).to_have_count(0)
    page.reload()
    expect(page.get_by_role("radio", name="Prefer", exact=True)).to_be_checked()
    expect(page.get_by_role("radio", name="Steadily", exact=True)).to_be_checked()
    expect(page.locator('[data-setting="freshness_half_life_days"] .setting-effect')).to_have_text(
        "Tracks lose priority after about three months, unless DJs keep playing them."
    )
    expect(page.get_by_label("Fade over", exact=True)).to_have_count(0)
    assert services.settings_list() == expected
    text = page.locator(".discovery-settings").inner_text().lower()
    assert all(word not in text for word in ("sav", "current:", "next dig", "recommendations"))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for choice in page.locator(".setting-choice").all():
        box = choice.bounding_box()
        assert box["height"] >= 44
        assert box["width"] >= 44
    # Keep render evidence from the real app, served with an isolated database.
    from pathlib import Path

    evidence = Path(__file__).parents[1] / ".local" / "discovery-ui-review"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / f"discovery-{width}.png"), full_page=True)


def test_review_can_be_cleared_using_the_same_button(library_page):
    page, services = library_page
    control = page.locator("#detail-actions .review-up")
    control.click()
    expect(control).to_have_attribute("aria-pressed", "true")
    expect(control).to_be_enabled()
    control.click()
    expect(control).to_have_attribute("aria-pressed", "false")
    events = services.tracks_history()["items"]
    assert [event["verdict"] for event in events] == ["clear", "up"]
    assert all(event["queue_slot"] == "top" for event in events)


def test_current_list_pages_keep_reviewed_tracks_until_browser_refresh(library_page):
    page, services = library_page
    add_set(
        services.db,
        "https://test/more",
        ["Selector"],
        [f"Producer {i} - Discovery {i}" for i in range(108)],
    )
    cache_assessments(services)
    expected = services.queue_list(offline=True)["items"]
    page.reload()
    expect(page.locator(".track-row")).to_have_count(50)
    expect(page.locator("#count")).to_have_count(0)
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator(".track-row")).to_have_count(100)
    selected = expected[75]
    page.locator(f'[data-track-id="{selected["track_id"]}"]').click()
    page.locator("#detail-actions .review-down").click()
    expect(page.locator(f'[data-track-id="{selected["track_id"]}"]')).to_have_count(1)
    expect(page.locator(".track-row")).to_have_count(100)
    expect(page.locator("#count")).to_have_count(0)
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator(".track-row")).to_have_count(110)
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(n => Number(n.dataset.trackId))"
    ) == [i["track_id"] for i in expected]
    expect(page.get_by_role("button", name="Load more", exact=True)).to_have_count(0)
    page.reload()
    expect(page.locator("#count")).to_have_count(0)
    assert services.queue_list(offline=True)["total"] == 109


@pytest.mark.parametrize("width", [390, 1800])
def test_track_search_in_both_tabs_preserves_player_and_reviews(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 900})
    expect(page.locator("#playing strong")).to_have_text("First")
    search = page.get_by_role("searchbox", name="Search tracks")
    expect(page.locator("#heading")).to_be_visible()
    search.fill("SECOND")
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("Second")
    expect(page.locator("#playing strong")).to_have_text("First")
    page.locator(".track-row .review-up").click()
    search.fill("missing song")
    expect(page.get_by_role("heading", name="No matching tracks")).to_be_visible()
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(search).to_have_value("")
    search.fill("OTHER")
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("Second")
    page.locator(".track-row .review-up").click()
    expect(page.locator(".track-row .review-up")).to_have_attribute("aria-pressed", "false")
    search.fill("not found")
    expect(page.get_by_role("heading", name="No matching tracks")).to_be_visible()
    page.get_by_role("tab", name="Current", exact=True).click()
    expect(search).to_have_value("missing song")
    search.fill("")
    expect(page.locator(".track-row")).to_have_count(2)
    expect(page.locator("#count")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
