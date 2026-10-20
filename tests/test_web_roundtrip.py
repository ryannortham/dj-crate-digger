"""Browser controls backed by the real API and an isolated fixture database."""

from urllib.parse import urlsplit

import pytest
from conftest import add_set, cache_assessments, own
from fastapi.testclient import TestClient
from playwright.sync_api import Error, expect, sync_playwright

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
    page.get_by_role("button", name="Details", exact=True).click()
    expect(page.locator("#workspace")).to_contain_text("source page")
    assert page.evaluate("window.progressExecuted") is None
    assert page.locator("#workspace img[src=x]").count() == 0
    page.get_by_role("button", name="Hide details", exact=True).click()
    with services.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


@pytest.fixture
def library_page(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(services.db, "https://test/alpha", ["Alpha"], ["Beta - First"])
    add_set(services.db, "https://test/beta", ["Beta"], ["Other - Second"])
    services.settings_set("exploration_share", 0.133)
    cache_assessments(services)
    with (
        TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client,
        sync_playwright() as pw,
    ):
        try:
            browser = pw.chromium.launch()
        except Error as error:
            pytest.skip(f"Chromium unavailable: {error}")
        page = browser.new_page()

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
        browser.close()


def test_people_preferences_round_trip_and_reorder_search_plan(library_page):
    page, services = library_page
    own(services.db, "Alpha - Collected", "Beta - Collected")

    def plan():
        return services.tracklists_fetch(dry_run=True)["sources"]["1001tracklists"]["plan"]

    assert plan()[0]["name"] == "Alpha"
    page.get_by_role("button", name="People", exact=True).click()
    preference = page.locator("#workspace").get_by_label("Beta: DJ preference", exact=True)
    preference.select_option("favourite")
    expect(preference).to_have_value("favourite")
    expect(page.locator("#toast")).to_contain_text("saved")
    assert plan()[0]["name"] == "Beta"
    page.get_by_role("combobox", name="Role", exact=True).select_option("producer")
    producer = page.locator("#workspace").get_by_label("Beta: producer preference", exact=True)
    producer.select_option("less")
    expect(producer).to_have_value("less")
    page.get_by_role("combobox", name="Role", exact=True).select_option("dj")
    preference.select_option("")
    expect(preference).to_have_value("")
    expect(page.locator("#toast")).to_contain_text("saved")
    # Wait for the server-backed refresh, not merely the select's immediate value.
    expect(preference).to_be_enabled()
    assert plan()[0]["name"] == "Alpha"
    assert services.prefs_list("producer")[0]["preference"] == "less"
    assert services.prefs_list("dj") == []


def test_tuning_fields_round_trip_without_overwriting_custom(library_page):
    page, services = library_page
    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.get_by_role("combobox", name="Wildcards", exact=True)).to_have_count(0)
    expect(page.get_by_role("combobox", name="Tracks per queue", exact=True)).to_have_count(0)
    assert services.settings_list()["exploration_share"] == 0.133
    before = services.settings_list()
    expect(page.get_by_role("combobox")).to_have_count(0)
    original_notes = services.settings_list()["notes"]
    page.get_by_label("More of", exact=True).fill("Space for warm basslines")
    expect(page.locator(".preference-fields .save-status").first).to_have_text("Saved")
    assert services.settings_list()["more_of"] == "Space for warm basslines"
    page.get_by_label("Less of", exact=True).fill("Familiar-hit reworks")
    expect(page.locator(".preference-fields .save-status").last).to_have_text("Saved")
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
def test_discovery_fields_save_individually_and_survive_reload(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    before = services.settings_list()
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Discovery", exact=True).click()
    expected = before.copy()
    for label, value, key in (
        ("Explore beyond your usual DJs", "0.35", "search_target_exploration_share"),
        ("Limit the effect of popularity", "0.25", "popularity_max_contribution"),
        ("Recent-set boost", "2", "freshness_weight"),
        ("Halve the boost after", "180", "freshness_half_life_days"),
    ):
        page.get_by_label(label, exact=True).select_option(value)
        expect(page.locator(f'[data-setting="{key}"] .save-status')).to_have_text("Saved")
        expected[key] = float(value)
        assert services.settings_list() == expected
    page.get_by_label("Explore beyond your usual DJs", exact=True).select_option("custom")
    page.get_by_label("Custom share of searches (%)").fill("13.375")
    expect(
        page.locator('[data-setting="search_target_exploration_share"] .save-status')
    ).to_have_text("Saved")
    expected["search_target_exploration_share"] = 0.13375
    assert services.settings_list() == expected
    page.reload()
    expect(page.get_by_label("Custom share of searches (%)")).to_have_value("13.375")
    expect(page.get_by_label("Halve the boost after", exact=True)).to_have_value("180")
    expect(page.get_by_role("button", name="Save", exact=True)).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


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
    expect(page.locator("#count")).to_contain_text("110")
    page.locator("#more").click()
    expect(page.locator(".track-row")).to_have_count(100)
    selected = expected[75]
    page.locator(f'[data-track-id="{selected["track_id"]}"]').click()
    page.locator("#detail-actions .review-down").click()
    expect(page.locator(f'[data-track-id="{selected["track_id"]}"]')).to_have_count(1)
    expect(page.locator(".track-row")).to_have_count(100)
    expect(page.locator("#count")).to_contain_text("110")
    page.locator("#more").click()
    expect(page.locator(".track-row")).to_have_count(110)
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(n => Number(n.dataset.trackId))"
    ) == [i["track_id"] for i in expected]
    expect(page.locator("#more")).to_be_hidden()
    page.reload()
    expect(page.locator("#count")).to_contain_text("109")
