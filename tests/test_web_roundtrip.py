"""Browser controls backed by the real API and an isolated fixture database."""

from urllib.parse import urlsplit

import pytest
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from conftest import add_set, cache_assessments, choose_setting, own
from playwright.sync_api import expect
from web_helpers import fulfil_web_asset, fulfil_web_response

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services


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
    services.settings_set("intent_weight", 1.33)
    cache_assessments(services)
    page = browser_page
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(request):
            url = urlsplit(request.request.url)
            assert url.netloc == "crate.test", "Browser tests must stay local"
            if url.path.startswith("/assets/"):
                fulfil_web_asset(request)
                return
            response = client.request(
                request.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                headers=request.request.headers,
                content=request.request.post_data,
            )
            fulfil_web_response(request, response)

        page.route("**/*", route)
        with page.expect_response(lambda response: urlsplit(response.url).path == "/api/queue"):
            page.goto("http://crate.test/?view=queue#token=fixture")
        expect(page.locator(".track-row")).to_have_count(2)
        yield page, services
        page.context.close()


def test_selector_trust_round_trip_preserves_independent_search_plan(library_page):
    page, services = library_page
    own(services.db, "Alpha - Collected", "Beta - Collected")

    def plan():
        return services.tracklists_fetch(dry_run=True)["sources"]["1001tracklists"]["plan"]

    assert plan()[0]["name"] == "Alpha"
    services.prefs_set("Beta", "producer", "less")
    page.get_by_role("button", name="Artists", exact=True).click()
    increase = page.get_by_role("button", name="Increase Selector affinity for Beta")
    expect(increase).to_be_enabled()
    increase.click()
    expect(increase).to_be_enabled()
    with services.db.read() as conn:
        pid = services.db.people.find(conn, "Beta")["id"]
    assert services.affinities_show(pid)["roles"]["selector"]["adjustment"] == 0.1
    assert plan()[0]["name"] == "Alpha"  # Trust tuning is independent of search priority.
    assert services.prefs_list("producer")[0]["preference"] == "less"
    assert services.prefs_list("dj") == []


def test_tuning_fields_round_trip_without_overwriting_custom(library_page):
    page, services = library_page
    page.goto("http://crate.test/?view=tuning")
    expect(page).to_have_url("http://crate.test/?view=discovery")
    expect(page.get_by_role("tab", name="Taste", exact=True)).to_have_count(0)
    expect(page.get_by_role("heading", name="Taste", exact=True)).to_have_count(0)
    expect(page.get_by_role("combobox", name="Wildcards", exact=True)).to_have_count(0)
    expect(page.get_by_role("combobox", name="Tracks per queue", exact=True)).to_have_count(0)
    assert services.settings_list()["intent_weight"] == 1.33
    before = services.settings_list()
    expect(page.get_by_role("combobox")).to_have_count(0)
    expect(page.get_by_role("textbox")).to_have_count(0)
    assert not {"notes", "more_of", "less_of"}.intersection(services.settings_list())
    page.reload()
    expect(page.locator('[data-slot="button-group"]')).to_have_count(5)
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
    page.get_by_role("tab", name="General", exact=True).click()
    expect(page.locator("#settings-tabs [role=tab]")).to_have_text(
        ["General", "Connections", "Grouping", "Security", "Activity"]
    )
    expect(page.get_by_role("tab", name="Taste", exact=True)).to_have_count(0)
    expect(
        page.locator("#workspace > section").last.get_by_role("heading", name="Taste", exact=True)
    ).to_have_count(0)
    expect(
        page.get_by_role("link", name="Manage DJ, producer and remixer preferences →")
    ).to_have_count(0)
    expect(page.get_by_role("textbox")).to_have_count(0)
    exploration = page.get_by_role("radiogroup", name="Explore", exact=True)
    expect(exploration.get_by_role("radio", name="10%", exact=True)).to_be_checked()
    expect(page.locator('[data-slot="button-group"]')).to_have_count(5)
    assert services.settings_list() == before
    expected = before.copy()
    for group, choice, key, value in (
        ("Explore", "10%", "search_target_exploration_share", 0.1),
        ("Explore", "30%", "search_target_exploration_share", 0.3),
        ("Explore", "40%", "search_target_exploration_share", 0.4),
        ("Popularity", "Strongly avoid", "popularity_preference", -1),
        ("Popularity", "Avoid", "popularity_preference", -0.5),
        ("Popularity", "No preference", "popularity_preference", 0),
        ("Popularity", "Prefer", "popularity_preference", 0.5),
        ("Popularity", "Strongly prefer", "popularity_preference", 1),
    ):
        with page.expect_response(lambda r: r.request.method == "PATCH"):
            choose_setting(page, group, choice)
        expect(
            page.get_by_role("radiogroup", name=group, exact=True).get_by_role(
                "radio", name=choice, exact=True
            )
        ).to_be_checked()
        expected[key] = value
        assert services.settings_list() == expected
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        page.get_by_role("radio", name="Strongly prefer", exact=True).press("ArrowLeft", delay=100)
    expected["popularity_preference"] = 0.5
    expect(page.get_by_role("radio", name="Prefer", exact=True)).to_be_checked()
    page.reload()
    expect(page.get_by_role("radio", name="Prefer", exact=True)).to_be_checked()
    expect(page.get_by_role("radiogroup", name="Track age")).to_have_count(0)
    expect(page.get_by_role("heading", name="Discovery", exact=True)).to_be_visible()
    assert services.settings_list()["freshness_half_life_days"] == 137
    expect(page.get_by_label("Fade over", exact=True)).to_have_count(0)
    assert services.settings_list() == expected
    text = page.locator(".discovery-settings").inner_text().lower()
    assert all(word not in text for word in ("sav", "current:", "next dig", "recommendations"))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    controls = page.locator(".setting-choices").all()
    assert len(controls) == 5
    bounds = [control.bounding_box() for control in controls]
    assert max(box["x"] for box in bounds) - min(box["x"] for box in bounds) < 1
    assert all(box["height"] >= 36 for box in bounds)
    assert max(box["width"] for box in bounds) - min(box["width"] for box in bounds) < 1
    for group in controls:
        buttons = [button.bounding_box() for button in group.get_by_role("radio").all()]
        assert max(box["width"] for box in buttons) - min(box["width"] for box in buttons) < 1
        for left, right in zip(buttons, buttons[1:], strict=False):
            assert abs(left["x"] + left["width"] - right["x"]) < 1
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
    services.settings_set("intent_weight", 1.33)
    cache_assessments(services)
    expected = services.queue_list(offline=True)["items"]
    page.set_viewport_size({"width": 2300, "height": 600})
    page.reload()
    expect(page.locator(".track-row")).to_have_count(12)
    expect(page.locator("#count")).to_have_count(0)
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator(".track-row")).to_have_count(62)
    selected = expected[35]
    page.locator(f'[data-track-id="{selected["track_id"]}"]').click()
    with page.expect_response(lambda r: r.url.endswith(f"/tracks/{selected['track_id']}/review")):
        page.locator(f'[data-outcome-track-id="{selected["track_id"]}"] .review-down').click()
    expect(page.locator(f'[data-track-id="{selected["track_id"]}"]')).to_have_count(1)
    expect(page.locator(".track-row")).to_have_count(62)
    expect(page.locator("#count")).to_have_count(0)
    with page.expect_response(lambda r: "/api/queue?limit=112&offset=0" in r.url):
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
    search = page.get_by_role("combobox", name="Search tracks")
    expect(page.locator("#heading")).to_be_visible()
    search.fill("SECOND")
    page.get_by_role("option", name="Contains “SECOND”", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("Second")
    expect(page.locator("#playing strong")).to_have_text("First")
    page.locator(".track-select").click()
    page.locator("#detail").get_by_role("button", name="Like Second", exact=True).click()
    if width == 390:
        page.locator("#close-detail").click()
    page.get_by_role("button", name="Remove Contains: SECOND filter", exact=True).click()
    search.fill("missing song")
    page.get_by_role("option", name="Contains “missing song”", exact=True).click()
    expect(page.get_by_text("No tracks match your search.", exact=True)).to_be_visible()
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(search).to_have_value("")
    search.fill("OTHER")
    page.get_by_role("option", name="Contains “OTHER”", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator(".track-row")).to_contain_text("Second")
    page.locator(".track-select").click()
    page.locator("#detail").get_by_role("button", name="Like Second", exact=True).click()
    if width == 390:
        page.locator("#close-detail").click()
    expect(page.locator(".track-row .review-up")).to_have_attribute("aria-pressed", "false")
    page.get_by_role("button", name="Remove Contains: OTHER filter", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(0)
    expect(search).to_be_disabled()
    page.get_by_role("tab", name="New", exact=True).click()
    expect(search).to_have_value("")
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(2)
    expect(page.locator("#count")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
