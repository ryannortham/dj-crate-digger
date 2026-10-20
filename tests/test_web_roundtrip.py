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
    page.get_by_role("button", name="Dig activity", exact=True).click()
    expect(page.locator("#activity-content")).to_contain_text("Source unavailable")
    page.get_by_role("button", name="Show saved progress", exact=True).click()
    expect(page.locator("#activity-content")).to_contain_text("source page")
    assert page.evaluate("window.progressExecuted") is None
    assert page.locator("#activity-content img[src=x]").count() == 0
    page.get_by_role("button", name="Hide saved progress", exact=True).click()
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


def test_tuning_fields_and_trait_round_trip_without_overwriting_custom(library_page):
    page, services = library_page
    page.get_by_role("button", name="Taste & settings", exact=True).click()
    expect(page.get_by_role("combobox", name="Wildcards", exact=True)).to_have_count(0)
    expect(page.get_by_role("combobox", name="Tracks per queue", exact=True)).to_have_count(0)
    assert services.settings_list()["exploration_share"] == 0.133
    for label, value, key in (
        ("How much recent plays matter", "2", "freshness_weight"),
        ("How long recent plays matter", "180", "freshness_half_life_days"),
        ("Try new selectors", "0.35", "search_target_exploration_share"),
    ):
        page.get_by_role("combobox", name=label, exact=True).select_option(value)
        page.get_by_role("button", name=f"Save {label.lower()}", exact=True).click()
        expect(page.locator("#toast")).to_contain_text(f"{label} saved")
        assert services.settings_list()[key] == float(value)
    page.get_by_label("Your notes", exact=True).fill("Space for warm basslines")
    page.get_by_role("button", name="Save your notes", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Your notes saved")
    assert services.settings_list()["notes"] == "Space for warm basslines"
    page.get_by_label("Short name (lower-case letters, numbers or underscores)").fill("vocals")
    page.get_by_label("A yes/no question about the music").fill("Does this track have vocals?")
    page.get_by_role("combobox", name="What should happen?", exact=True).select_option("avoid")
    page.get_by_role("button", name="Add trait", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Trait saved")
    assert services.traits_list()[0]["weight"] == -0.5
    page.get_by_role("button", name="Remove trait", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Trait removed")
    assert services.traits_list() == []


def test_requested_crate_review_and_undo_keep_origin_across_views(library_page):
    page, services = library_page
    crate = services.crates_create(selector="Alpha", name="Alpha favourites")
    page.get_by_role("button", name="Saved history", exact=True).click()
    page.get_by_role("button", name="Alpha favourites", exact=True).click()
    expect(page.locator("#heading")).to_have_text("Alpha favourites")
    expect(page.locator(".track-row")).to_have_count(1)
    crate = services.crates_list()["items"][0]
    expect(page).to_have_url(f"http://crate.test/crates/{crate['id']}")
    page.locator("#detail").get_by_role("button", name="Like First", exact=True).click()
    expect(page.locator("#toast")).to_be_hidden()
    expect(page.locator("#undo")).to_be_visible()
    page.get_by_role("button", name="Saved history", exact=True).click()
    page.locator("#undo").click()
    expect(page.locator("#undo")).to_be_hidden()
    events = services.tracks_history()["items"]
    assert [event["verdict"] for event in events] == ["clear", "up"]
    assert all(event["crate_id"] == crate["id"] for event in events)
    assert all(event["queue_slot"] is None for event in events)
    page.get_by_role("button", name="Recommendations", exact=True).click()
    page.get_by_role("button", name="Reviewed", exact=True).click()
    expect(page.get_by_role("button", name="Review history", exact=True)).to_have_count(0)


def test_saved_crate_link_connects_automatically(library_page):
    page, services = library_page
    crate = services.crates_create(selector="Alpha", name="Saved link")
    page.evaluate("localStorage.clear()")
    page.goto(f"http://crate.test/crates/{crate['id']}")
    expect(page.locator("#auth")).to_have_count(0)
    expect(page.locator("#heading")).to_have_text("Saved link")
    expect(page).to_have_url(f"http://crate.test/crates/{crate['id']}")
    expect(page.locator(".track-row")).to_have_count(1)
    page.reload()
    expect(page.locator("#heading")).to_have_text("Saved link")


def test_saved_history_does_not_offer_new_crate_creation(library_page):
    page, services = library_page
    page.get_by_role("button", name="Saved history", exact=True).click()
    expect(page.locator("#workspace")).to_contain_text("No saved history")
    expect(page.get_by_role("button", name="Make crate", exact=True)).to_have_count(0)
    assert services.crates_list()["total"] == 0


def test_current_list_pages_and_review_undo_refresh_visible_ranking(library_page):
    page, services = library_page
    add_set(
        services.db,
        "https://test/more",
        ["Selector"],
        [f"Producer {i} - Discovery {i}" for i in range(108)],
    )
    cache_assessments(services)
    expected = services.queue_list(offline=True)["items"]
    page.locator("#refresh").click()
    expect(page.locator(".track-row")).to_have_count(50)
    expect(page.locator("#count")).to_contain_text("110")
    page.locator("#more").click()
    expect(page.locator(".track-row")).to_have_count(100)
    selected = expected[75]
    page.locator(f'[data-track-id="{selected["track_id"]}"]').click()
    page.locator("#detail-actions .review-down").click()
    expect(page.locator(f'[data-track-id="{selected["track_id"]}"]')).to_have_count(0)
    expect(page.locator(".track-row")).to_have_count(100)
    expect(page.locator("#count")).to_contain_text("109")
    page.locator("#more").click()
    expect(page.locator(".track-row")).to_have_count(109)
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(n => Number(n.dataset.trackId))"
    ) == [i["track_id"] for i in expected if i["track_id"] != selected["track_id"]]
    page.locator("#undo").click()
    expect(page.locator(".track-row")).to_have_count(110)
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(n => Number(n.dataset.trackId))"
    ) == [i["track_id"] for i in expected]
    expect(page.locator("#more")).to_be_hidden()
    assert services.crates_list()["total"] == 0
