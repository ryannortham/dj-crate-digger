"""Browser controls backed by the real API and an isolated fixture database."""

from urllib.parse import urlsplit

import pytest
from conftest import add_set, own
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
    page.get_by_role("button", name="Sync status", exact=True).click()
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
    with TestClient(create_app(services, token="fixture")) as client, sync_playwright() as pw:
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
        page.goto("http://crate.test/#token=fixture")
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
    expect(page.get_by_role("combobox", name="Wildcards", exact=True)).to_have_value("custom")
    page.get_by_role("combobox", name="Tracks per queue", exact=True).select_option("50")
    page.get_by_role("button", name="Save tracks per queue", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Tracks per queue saved")
    assert services.settings_list()["queue_size"] == 50
    assert services.settings_list()["exploration_share"] == 0.133
    wildcard_form = page.locator("form").filter(
        has=page.get_by_role("combobox", name="Wildcards", exact=True)
    )
    wildcard_form.get_by_label("Custom value", exact=True).fill("0.137")
    wildcard_form.get_by_role("button", name="Save wildcards", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Wildcards saved")
    assert services.settings_list()["exploration_share"] == 0.137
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
    page.get_by_role("button", name="Crates", exact=True).click()
    page.get_by_text("Make a crate", exact=True).click()
    page.get_by_label("Name (optional)", exact=True).fill("Alpha favourites")
    page.get_by_label("DJ (optional)", exact=True).fill("Alpha")
    page.get_by_role("button", name="Make crate", exact=True).click()
    expect(page.locator("#heading")).to_have_text("Alpha favourites")
    expect(page.locator(".track-row")).to_have_count(1)
    crate = services.crates_list()["items"][0]
    expect(page).to_have_url(f"http://crate.test/crates/{crate['id']}")
    page.locator("#detail").get_by_role("button", name="Like First", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Liked")
    expect(page.locator("#undo")).to_be_visible()
    page.get_by_role("button", name="Crates", exact=True).click()
    page.locator("#undo").click()
    expect(page.locator("#toast")).to_contain_text("Review cleared")
    events = services.tracks_history()["items"]
    assert [event["verdict"] for event in events] == ["clear", "up"]
    assert all(event["crate_id"] == crate["id"] for event in events)
    assert all(event["queue_slot"] is None for event in events)
    page.get_by_role("button", name="Queue", exact=True).click()
    page.get_by_role("button", name="Reviewed", exact=True).click()
    page.get_by_role("button", name="Review history", exact=True).click()
    expect(page.locator(".history-summary")).to_contain_text("Now: 1 unreviewed")
    page.get_by_role("combobox", name="Historical verdict", exact=True).select_option("up")
    expect(page.locator(".history-summary")).to_contain_text("Then: 1 liked")
    expect(page.locator("#workspace .list-row")).to_have_count(1)


def test_saved_crate_link_enrolment_returns_to_original_crate(library_page):
    page, services = library_page
    crate = services.crates_create(selector="Alpha", name="Saved link")
    page.evaluate("localStorage.clear()")
    page.goto(f"http://crate.test/crates/{crate['id']}")
    expect(page.locator("#auth")).to_be_visible()
    page.goto("http://crate.test/#token=fixture")
    expect(page.locator("#heading")).to_have_text("Saved link")
    expect(page).to_have_url(f"http://crate.test/crates/{crate['id']}")
    expect(page.locator(".track-row")).to_have_count(1)
    page.reload()
    expect(page.locator("#heading")).to_have_text("Saved link")


def test_failed_request_does_not_save_a_crate(library_page):
    page, services = library_page
    page.get_by_role("button", name="Crates", exact=True).click()
    page.get_by_text("Make a crate", exact=True).click()
    page.get_by_label("DJ (optional)", exact=True).fill("Missing selector")
    page.get_by_role("button", name="Make crate", exact=True).click()
    expect(page.locator("#run")).to_contain_text("failed")
    expect(page.locator("#workspace")).to_contain_text("No crate was saved")
    assert services.crates_list()["total"] == 0


def test_history_month_switch_keeps_current_verdicts_and_resets_paging(library_page, monkeypatch):
    page, services = library_page
    with services.db.connect() as conn:
        first = services.db.tracks.find(conn, "Beta", "First")["id"]
        second = services.db.tracks.find(conn, "Other", "Second")["id"]
        # More than one page of events for one track: summaries count tracks, not changes.
        for minute in range(51):
            stamp = f"2026-08-10T12:{minute:02}:00+00:00"
            monkeypatch.setattr("crate_digger.db.reviews.now", lambda stamp=stamp: stamp)
            services.db.reviews.set(conn, first, "up")
        monkeypatch.setattr("crate_digger.db.reviews.now", lambda: "2026-09-01T12:00:00+00:00")
        services.db.reviews.set(conn, first, "down")
        monkeypatch.setattr("crate_digger.db.reviews.now", lambda: "2026-09-02T12:00:00+00:00")
        services.db.reviews.set(conn, second, "up")
        current_before = [
            tuple(row) for row in conn.execute("SELECT * FROM reviews ORDER BY track_id")
        ]

    page.get_by_role("button", name="Queue", exact=True).click()
    page.get_by_role("button", name="Reviewed", exact=True).click()
    page.get_by_role("button", name="Review history", exact=True).click()
    month = page.get_by_role("combobox", name="Review month", exact=True)
    verdict = page.get_by_role("combobox", name="Historical verdict", exact=True)
    rows = page.locator("#workspace .list-row")
    summary = page.locator(".history-summary")
    previous = page.locator("#workspace").get_by_role("button", name="Previous", exact=True)
    next_page = page.locator("#workspace").get_by_role("button", name="Next", exact=True)
    expect(month.locator("option")).to_have_text(["All months", "September 2026", "August 2026"])
    month.select_option("2026-08")
    expect(rows).to_have_count(50)
    expect(summary).to_contain_text("Then: 1 liked")
    expect(summary).to_contain_text("Now: 1 disliked")
    expect(rows.first).to_contain_text("Liked then · Disliked now")
    expect(previous).to_be_disabled()
    expect(next_page).to_be_enabled()
    next_page.click()
    expect(rows).to_have_count(1)
    expect(summary).to_contain_text("Then: 1 liked")
    expect(summary).to_contain_text("Now: 1 disliked")
    expect(previous).to_be_enabled()
    expect(next_page).to_be_disabled()

    # Changing the month resets the second-page offset and keeps today's verdicts.
    month.select_option("2026-09")
    expect(rows).to_have_count(2)
    expect(rows.filter(has_text="Beta — First")).to_contain_text("Disliked then · Disliked now")
    expect(rows.filter(has_text="Other — Second")).to_contain_text("Liked then · Liked now")
    expect(summary).to_contain_text("Then: 1 liked, 1 disliked")
    expect(summary).to_contain_text("Now: 1 liked, 1 disliked")
    expect(previous).to_have_count(0)
    expect(next_page).to_have_count(0)
    verdict.select_option("down")
    expect(rows).to_have_count(1)
    expect(summary).to_contain_text("Then: 1 disliked")
    expect(summary).to_contain_text("Now: 1 disliked")

    month.select_option("2026-08")
    expect(rows).to_have_count(0)
    expect(summary).to_contain_text("Then: No reviews")
    expect(page.locator("#workspace")).to_contain_text("No reviews match this period and verdict.")
    verdict.select_option("up")
    expect(rows).to_have_count(50)
    expect(summary).to_contain_text("Then: 1 liked")
    expect(summary).to_contain_text("Now: 1 disliked")
    expect(previous).to_be_disabled()
    page.get_by_role("button", name="Clear filters", exact=True).click()
    expect(month).to_have_value("")
    expect(verdict).to_have_value("")
    expect(rows).to_have_count(50)
    with services.db.connect() as conn:
        assert [
            tuple(row) for row in conn.execute("SELECT * FROM reviews ORDER BY track_id")
        ] == current_before
        assert conn.execute("SELECT COUNT(*) FROM review_history").fetchone()[0] == 53
