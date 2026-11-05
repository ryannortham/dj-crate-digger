from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_web_roundtrip import library_page as library_page
from web_helpers import open_grouping


def seed_name_rule(services, name, variants):
    with services.db.connect() as conn:
        services.db.settings.put(conn, "artist_name_rules", [{"name": name, "variants": variants}])


@pytest.mark.parametrize("width", [390, 1440])
def test_long_artist_config_scrolls_only_inside_workspace(library_page, width):
    page, services = library_page
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "artist_name_rules",
            [{"name": f"Artist {i:02}", "variants": [f"Variant {i}"]} for i in range(40)],
        )
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_role("button", name="Other names for Artist 00", exact=True)).to_be_visible()
    main = page.locator("main")
    assert main.evaluate("node => node.scrollHeight > node.clientHeight")
    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
    main.evaluate("node => { node.scrollTop = node.scrollHeight; }")
    expect(page.get_by_label("Artist", exact=True)).to_be_in_viewport()
    page.get_by_role("button", name="Other names for Artist 39", exact=True).click()
    main.evaluate("node => { node.scrollTop = node.scrollHeight; }")
    expect(page.get_by_label("Add another name", exact=True)).to_be_in_viewport()
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    assert page.evaluate("window.scrollY") == 0
    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
    evidence = Path(__file__).parents[1] / ".local" / "artist-scroll"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / f"artists-{width}.png"))


def test_artist_groups_tolerate_backend_without_track_counts(library_page):
    page, services = library_page
    seed_name_rule(services, "Main Artist", ["Variant Artist"])
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def legacy_response(route):
        data = services.names_list()
        data.pop("track_counts", None)
        route.fulfill(json=data)

    page.route("**/api/names", legacy_response)
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    trigger = page.get_by_role("button", name="Other names for Main Artist", exact=True)
    expect(trigger).to_contain_text("Other names: 1")
    expect(trigger).to_contain_text("Tracks: —")
    trigger.click()
    expect(page.get_by_text("Variant Artist", exact=True)).to_be_visible()
    assert errors == []


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("screen", ["Artists", "Genres"])
def test_group_statistics_align_across_short_and_long_names(library_page, width, screen):
    page, services = library_page
    names = [
        "Short",
        "A moderately longer group"
        if width == 1440
        else "A much longer group name that wraps across several lines on a phone",
    ]
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "artist_name_rules",
            [{"name": name, "variants": [f"Variant {i}"]} for i, name in enumerate(names)],
        )
        for name in names:
            services.db.genres.bucket(conn, None, {"name": name})
    page.set_viewport_size({"width": width, "height": 1000})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Merge artists" if screen == "Artists" else "Merge genres")
    group_label = "Other names" if screen == "Artists" else "Included genres"
    positions = []
    for name in names:
        trigger = page.get_by_role("button", name=f"{group_label} for {name}", exact=True)
        expect(trigger).to_be_visible()
        positions.append(
            trigger.locator(".editable-list-stat").evaluate_all("""stats => stats.map(stat => {
                const label = stat.firstElementChild.getBoundingClientRect();
                const value = stat.lastElementChild.getBoundingClientRect();
                const heading = stat.parentElement.getBoundingClientRect();
                return {labelLeft: label.left, labelRight: label.right,
                    valueLeft: value.left, valueRight: value.right,
                    headingLeft: heading.left};
            })""")
        )
    for first, second in zip(*positions, strict=True):
        assert abs(first["labelLeft"] - second["labelLeft"]) < 1
        assert abs(first["valueRight"] - second["valueRight"]) < 1
        assert first["labelRight"] < first["valueLeft"]
        assert second["labelRight"] < second["valueLeft"]
        assert first["valueLeft"] - first["labelRight"] <= 5
        assert second["valueLeft"] - second["labelRight"] <= 5
    if width == 1440:
        longest = page.get_by_role("button", name=f"{group_label} for {names[1]}", exact=True)
        name_right = longest.locator(
            ".editable-list-heading > span:first-child > :first-child"
        ).evaluate("node => node.getBoundingClientRect().right")
        assert 11 <= positions[0][0]["labelLeft"] - name_right <= 13
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    evidence = Path(__file__).parents[1] / ".local" / "artist-group-counts"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence / f"aligned-{screen.lower()}-{width}.png"), full_page=True)
    if width == 1440:
        label = (
            f"Remove name group {names[1]}" if screen == "Artists" else f"Remove genre {names[1]}"
        )
        page.get_by_role("button", name=label, exact=True).click()
        expect(
            page.get_by_role("button", name=f"{group_label} for {names[1]}", exact=True)
        ).to_have_count(0)
        short = page.get_by_role("button", name=f"{group_label} for Short", exact=True)
        expect(short).to_be_visible()
        assert short.evaluate("""node => {
            const name = node.querySelector('.editable-list-heading > span:first-child > :first-child');
            const stat = node.querySelector('.editable-list-stat');
            const gap = stat.getBoundingClientRect().left - name.getBoundingClientRect().right;
            return gap >= 11 && gap <= 13;
        }""")


@pytest.mark.parametrize("width", [390, 1440])
def test_artist_names_save_directly_and_variants_start_collapsed(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "artist_name_rules",
            [
                {"name": name, "variants": []}
                for name in [
                    "Walker & Royce",
                    "Chase & Status",
                    "Camo & Krooked",
                    "Amyl & The Sniffers",
                ]
            ],
        )
        tid = services.db.tracks.upsert(conn, "Truth x Lies", "Song")
        services.db.tracks.upsert(conn, "OMNOM pres. HYPERBEAM", "Another")
        services.db.tracks.upsert(conn, "OMNOM (Hyperbeam)", "Third")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    composite = page.get_by_role("region", name="Groups and duos", exact=True)
    variants = page.get_by_role("region", name="Merge artists", exact=True)
    saved_variants = variants.locator(".editable-list-tree")
    artist_input = page.get_by_label("Artist name", exact=True)
    add_artist = composite.get_by_role("button", name="Add artist", exact=True)
    expect(add_artist.locator("svg")).to_have_count(1)
    expect(composite.get_by_role("group", name="Add artist", exact=True)).to_be_visible()
    expect(composite.locator('[data-slot="input-group"]')).to_have_count(0)
    expect(composite.get_by_role("listitem")).to_have_count(4)
    expect(composite.locator('[data-slot="button-group"].editable-list-row')).to_have_count(4)
    field_bounds = artist_input.bounding_box()
    button_bounds = add_artist.bounding_box()
    assert field_bounds and button_bounds
    assert abs(button_bounds["x"] - field_bounds["x"] - field_bounds["width"]) < 1
    assert abs(button_bounds["y"] - field_bounds["y"]) < 1
    assert abs(button_bounds["height"] - field_bounds["height"]) < 1
    remove_artist = composite.get_by_role("button", name="Remove Amyl & The Sniffers", exact=True)
    remove_bounds = remove_artist.bounding_box()
    assert remove_bounds
    assert remove_bounds["width"] == button_bounds["width"]
    assert remove_bounds["height"] == button_bounds["height"]
    assert remove_bounds["x"] == button_bounds["x"]
    page.get_by_label("Artist name", exact=True).fill("Truth x Lies")
    add_artist.hover()
    hover_colour = add_artist.evaluate(
        "el => { el.getAnimations().forEach(a => a.finish()); return getComputedStyle(el).backgroundColor; }"
    )
    remove_artist.hover()
    expect(remove_artist).to_have_css("background-color", hover_colour)
    page.get_by_role("tab", name="General", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("Truth x Lies")
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        composite.get_by_role("button", name="Add artist", exact=True).click()
    assert saved.value.request.post_data_json["dry_run"] is False
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("")
    expect(composite).to_contain_text("Truth x Lies")
    with services.db.read() as conn:
        assert [row["name"] for row in services.db.tracks.credits(conn, tid)] == ["Truth x Lies"]

    page.get_by_label("Artist", exact=True).fill("Hyperbeam")
    page.get_by_label("Artist", exact=True).press("Enter")
    trigger = page.get_by_role("button", name="Other names for Hyperbeam", exact=True)
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(trigger).to_contain_text("Other names: 0")
    expect(trigger).to_contain_text("Tracks: 0")
    cell = trigger.evaluate("""el => {
        const row = el.closest('[data-slot="button-group"]');
        const bounds = el.getBoundingClientRect();
        const outer = row.getBoundingClientRect();
        const action = row.querySelector('.list-action-button').getBoundingClientRect();
        return {left: bounds.left - outer.left, top: bounds.top - outer.top,
            height: bounds.height, rowHeight: outer.height, right: bounds.right,
            actionLeft: action.left, radius: getComputedStyle(el).borderRadius};
    }""")
    assert cell["left"] == cell["top"] == 0
    assert cell["height"] == cell["rowHeight"]
    assert cell["right"] == cell["actionLeft"]
    assert cell["radius"] == "0px"
    trigger.hover()
    hover_evidence = Path(__file__).parents[1] / ".local" / "artists-ui-review"
    hover_evidence.mkdir(parents=True, exist_ok=True)
    trigger.locator("xpath=ancestor::*[@data-slot='button-group'][1]").screenshot(
        path=str(hover_evidence / f"whole-cell-hover-{width}.png"), animations="disabled"
    )
    assert not any(rule["name"] == "Hyperbeam" for rule in services.names_list()["items"])
    page.get_by_label("Add another name", exact=True).fill("hyper")
    page.get_by_role("tab", name="General", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("hyper")
    page.get_by_label("Add another name", exact=True).fill("OMNOM pres. HYPERBEAM")
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        variants.get_by_role("button", name="Add another name to Hyperbeam", exact=True).click()
    assert saved.value.request.post_data_json["dry_run"] is False
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(saved_variants.get_by_text("OMNOM pres. HYPERBEAM", exact=True)).to_be_visible()
    page.get_by_label("Add another name", exact=True).fill("hyper")
    page.get_by_role("option", name="OMNOM (Hyperbeam)", exact=True).click()
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("")
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(saved_variants.get_by_text("OMNOM (Hyperbeam)", exact=True)).to_be_visible()
    page.get_by_label("Add another name", exact=True).fill("Hyperbeam alternate")
    page.get_by_label("Add another name", exact=True).press("Enter")
    expect(saved_variants.get_by_text("Hyperbeam alternate", exact=True)).to_be_visible()
    with page.expect_response(lambda response: response.request.method == "DELETE"):
        page.get_by_role("button", name="Remove other name Hyperbeam alternate", exact=True).click()
    expect(saved_variants.get_by_text("Hyperbeam alternate", exact=True)).to_have_count(0)
    assert next(rule for rule in services.names_list()["items"] if rule["name"] == "Hyperbeam")[
        "variants"
    ] == ["OMNOM pres. HYPERBEAM", "OMNOM (Hyperbeam)"]
    expect(trigger).to_contain_text("Other names: 2")
    expect(trigger).to_contain_text("Tracks: 2")
    for label in ("Review", "Cancel", "Save", "Back", "Recovery backup"):
        expect(page.get_by_role("button", name=label, exact=True)).to_have_count(0)
    expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
    evidence = Path(__file__).parents[1] / ".local" / "artists-ui-review"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(
        path=str(evidence / f"simple-artists-expanded-{width}.png"),
        full_page=True,
        animations="disabled",
    )
    page.get_by_label("Artist", exact=True).scroll_into_view_if_needed()
    page.screenshot(
        path=str(evidence / f"simple-artists-inputs-{width}.png"),
        full_page=True,
        animations="disabled",
    )
    page.reload()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(trigger).to_have_attribute("aria-expanded", "false")
    expect(trigger).to_contain_text("Other names: 2")
    expect(trigger).to_contain_text("Tracks: 2")
    expect(saved_variants.get_by_text("OMNOM (Hyperbeam)", exact=True)).not_to_be_visible()
    expect(composite).to_contain_text("Truth x Lies")
    assert [
        person["name"] for person in services.people_search("hyper", catalogue=False)["items"]
    ] == ["Hyperbeam"]
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.screenshot(
        path=str(evidence / f"simple-artists-{width}.png"),
        full_page=True,
        animations="disabled",
    )


def test_composite_removal_is_immediate_and_offers_undo(library_page):
    page, services = library_page
    with services.db.connect() as conn:
        services.db.settings.put(
            conn, "artist_name_rules", [{"name": "Truth x Lies", "variants": []}]
        )
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    with page.expect_response(lambda r: r.request.method == "DELETE") as saved:
        page.get_by_role("button", name="Remove Truth x Lies", exact=True).click()
        assert "dry_run=false" in saved.value.url
    expect(page.get_by_role("button", name="Remove Truth x Lies", exact=True)).to_have_count(0)
    assert services.names_list()["items"] == []


def test_composite_save_preserves_the_merge_draft(library_page):
    page, _ = library_page
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    page.get_by_label("Artist", exact=True).fill("Hyperbeam")
    page.get_by_role("button", name="Add name group", exact=True).click()
    page.get_by_label("Add another name", exact=True).fill("Another spelling")
    page.get_by_label("Artist name", exact=True).fill("Truth x Lies")
    composite = page.get_by_role("region", name="Groups and duos", exact=True)
    composite.get_by_role("button", name="Add artist", exact=True).click()
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("")
    expect(page.get_by_role("button", name="Other names for Hyperbeam")).to_be_visible()
    page.reload()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_role("button", name="Other names for Hyperbeam")).to_be_visible()
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("Another spelling")


def test_saved_variant_and_whole_merge_removal_offer_undo(library_page):
    page, services = library_page
    seed_name_rule(services, "Main Artist", ["Variant One", "Variant Two"])
    with services.db.connect() as conn:
        first = services.db.tracks.upsert(conn, "Variant One", "First")
        second = services.db.tracks.upsert(conn, "Variant Two", "Second")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    trigger = page.get_by_role("button", name="Other names for Main Artist", exact=True)
    trigger.click()
    remove = page.get_by_role("button", name="Remove other name Variant One", exact=True)
    with page.expect_response(lambda response: response.request.method == "DELETE"):
        remove.click()
    expect(page.locator('[data-slot="alert-dialog-content"]')).to_have_count(0)
    expect(remove).to_have_count(0)
    assert services.names_list()["items"] == [{"name": "Main Artist", "variants": ["Variant Two"]}]
    with page.expect_response(lambda response: response.request.method == "PUT"):
        page.get_by_role("button", name="Undo", exact=True).click()
    expect(remove).to_be_visible()
    with services.db.read() as conn:
        assert [row["name"] for row in services.db.tracks.credits(conn, first)] == ["Main Artist"]
        assert [row["name"] for row in services.db.tracks.credits(conn, second)] == ["Main Artist"]
    with page.expect_response(lambda response: response.request.method == "DELETE"):
        page.get_by_role("button", name="Remove name group Main Artist", exact=True).click()
    expect(trigger).to_have_count(0)
    assert services.names_list()["items"] == []
    with page.expect_response(lambda response: response.request.method == "PUT"):
        page.get_by_role("button", name="Undo", exact=True).click()
    expect(trigger).to_be_visible()
    assert services.names_list()["items"] == [
        {"name": "Main Artist", "variants": ["Variant Two", "Variant One"]}
    ]


def test_failed_merge_keeps_inputs_and_saved_names(library_page):
    page, services = library_page
    services.prefs_set("Main Artist", "producer", "more")
    services.prefs_set("Other Artist", "producer", "block")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    page.get_by_label("Artist", exact=True).fill("Main Artist")
    page.get_by_role("button", name="Add name group", exact=True).click()
    page.get_by_label("Add another name", exact=True).fill("Other Artist")
    page.get_by_role("option", name="Other Artist", exact=True).click()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "different producer settings"
    )
    expect(page.get_by_role("button", name="Other names for Main Artist")).to_be_visible()
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("Other Artist")
    assert services.names_list()["items"] == []


def test_name_inputs_support_enter_suggestions_and_draft_removal(library_page):
    page, services = library_page
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    artist = page.get_by_label("Artist name", exact=True)
    expect(artist).to_have_attribute("placeholder", "Add a group or duo…")
    artist.fill("   ")
    expect(page.get_by_role("button", name="Add artist", exact=True)).to_be_disabled()
    artist.press("Enter")
    assert services.names_list()["items"] == []
    artist.fill("Chase & Status")
    artist.press("Enter")
    expect(artist).to_have_value("")
    assert services.names_list()["items"] == [{"name": "Chase & Status", "variants": []}]

    main = page.get_by_label("Artist", exact=True)
    for character in "Main Artist":
        main.press_sequentially(character)
        expect(main).to_be_focused()
    expect(main).to_have_value("Main Artist")
    main.press("Enter")
    variant = page.get_by_label("Add another name", exact=True)
    for character in "Bet":
        variant.press_sequentially(character)
        expect(variant).to_be_focused()
    expect(variant).to_have_value("Bet")
    option = page.get_by_role("option", name="Beta", exact=True)
    expect(option).to_be_visible()
    variant.press("ArrowDown")
    expect(option).to_have_attribute("aria-selected", "true")
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        variant.press("Enter")
    assert saved.value.request.post_data_json["variants"] == ["Beta"]
    expect(variant).to_have_value("")
    expect(variant).to_be_focused()
    expect(variant).to_have_attribute("aria-expanded", "false")
    assert next(rule for rule in services.names_list()["items"] if rule["name"] == "Main Artist")[
        "variants"
    ] == ["Beta"]

    main.fill("Unfinished Artist")
    page.get_by_role("button", name="Add name group", exact=True).click()
    page.get_by_role("button", name="Remove name group Unfinished Artist", exact=True).click()
    page.reload()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(page.get_by_role("button", name="Other names for Unfinished Artist")).to_have_count(0)
    assert not any(rule["name"] == "Unfinished Artist" for rule in services.names_list()["items"])


def test_failed_group_removal_restores_group_without_confirmation(library_page):
    page, services = library_page
    seed_name_rule(services, "Main Artist", ["Other Artist"])
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    page.route(
        "**/api/names?**",
        lambda route: route.fulfill(status=500, json={"detail": "Removal failed"}),
    )
    page.get_by_role("button", name="Remove name group Main Artist", exact=True).click()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_be_visible()
    expect(page.locator('[data-slot="alert-dialog-content"]')).to_have_count(0)
    expect(page.get_by_role("button", name="Other names for Main Artist")).to_be_visible()
    expect(page.get_by_text("Main Artist removed", exact=True)).to_have_count(0)
    assert services.names_list()["items"] == [{"name": "Main Artist", "variants": ["Other Artist"]}]


@pytest.mark.parametrize("width", [390, 1440])
def test_artist_fields_block_controls_and_render_markup_as_literal_text(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    writes = []
    page.on(
        "request", lambda request: writes.append(request.url) if request.method == "PUT" else None
    )
    field = page.get_by_label("Artist name", exact=True)
    field.fill("Hidden\u202ename")
    add = page.get_by_role("button", name="Add artist", exact=True)
    add.click()
    expect(field).to_have_value("Hidden\u202ename")
    warning = page.locator('[data-slot="toast"][data-type="warning"]')
    expect(warning).to_contain_text(
        "Artist name cannot contain control or hidden formatting characters."
    )
    expect(warning.locator('[data-slot="toast-action"]')).to_have_count(0)
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    expect(add).to_have_attribute("aria-invalid", "true")
    assert add.evaluate("el => getComputedStyle(el).boxShadow") != "none"
    assert add.evaluate("el => parseFloat(getComputedStyle(el).borderTopRightRadius)") > 0
    assert add.evaluate("el => parseFloat(getComputedStyle(el).borderBottomRightRadius)") > 0
    expect(warning.locator('[data-slot="toast-icon"] svg')).to_have_css(
        "color", add.evaluate("el => getComputedStyle(el).color")
    )
    evidence = Path(__file__).parents[1] / ".local" / "artists-ui-review"
    evidence.mkdir(parents=True, exist_ok=True)
    page.mouse.move(0, 0)
    page.screenshot(
        path=str(evidence / f"group-validation-warning-{width}.png"),
        full_page=True,
        animations="disabled",
    )
    assert writes == []
    assert services.names_list()["items"] == []
    field.fill("Chase & Status")
    expect(add).not_to_have_attribute("aria-invalid", "true")
    expect(warning).to_have_count(0)
    primary = page.get_by_label("Artist", exact=True)
    primary.fill("Hidden\u200bname")
    primary.press("Enter")
    expect(primary).to_have_value("Hidden\u200bname")
    expect(page.get_by_role("button", name="Other names for Hidden\u200bname")).to_have_count(0)
    literal = '<img src=x onerror="window.nameExecuted=true">'
    field.fill(literal)
    field.press("Enter")
    expect(field).to_have_value("")
    expect(page.locator(".editable-list-rows")).to_contain_text(literal)
    expect(page.locator(".editable-list-rows img")).to_have_count(0)
    assert page.evaluate("window.nameExecuted === undefined")


def test_primary_artist_suggestions_exclude_raw_combined_credits(library_page):
    page, services = library_page
    with services.db.connect() as conn:
        services.db.tracks.upsert(conn, "Parsed Alpha & Parsed Beta", "Collaboration")
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    primary = page.get_by_label("Artist", exact=True)
    field_bounds = primary.bounding_box()
    action_bounds = page.get_by_role("button", name="Add name group", exact=True).bounding_box()
    assert field_bounds and action_bounds
    assert abs(field_bounds["x"] + field_bounds["width"] - action_bounds["x"]) < 1
    assert field_bounds["height"] == action_bounds["height"]
    primary.fill("Parsed")
    alpha = page.get_by_role("option", name="Parsed Alpha", exact=True)
    expect(alpha).to_be_visible()
    expect(alpha.locator(".artwork.portrait")).to_have_count(1)
    expect(page.get_by_role("option", name="Parsed Beta", exact=True)).to_be_visible()
    expect(page.get_by_role("option", name="Parsed Alpha & Parsed Beta", exact=True)).to_have_count(
        0
    )
    page.get_by_role("option", name="Parsed Alpha", exact=True).click()
    variant = page.get_by_label("Add another name", exact=True)
    variant.fill("Parsed")
    expect(
        page.get_by_role("option", name="Parsed Alpha & Parsed Beta", exact=True)
    ).to_be_visible()


def test_primary_artist_search_reuses_catalogue_portraits_and_keyboard_selection(library_page):
    page, _ = library_page
    portrait = "https://resources.tidal.com/images/artist/320x320.jpg"
    page.route(
        "https://resources.tidal.com/**",
        lambda route: route.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>',
        ),
    )
    page.route(
        "**/api/people/search?*",
        lambda route: route.fulfill(
            json={
                "items": [
                    {
                        "name": "Alice Artist",
                        "provider_label": "Catalogue",
                        "artwork": [{"provider": "tidal", "url": portrait}],
                    }
                ],
                "errors": [],
            }
            if "catalogue=false" not in route.request.url
            else {"items": [], "errors": []}
        ),
    )
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    field = page.get_by_label("Artist", exact=True)
    field.fill("Alice")
    option = page.get_by_role("option", name="Alice Artist", exact=True)
    expect(option).to_be_visible()
    expect(option.locator(".portrait img")).to_have_attribute("src", portrait)
    expect(option).to_contain_text("Catalogue")
    field.press("Enter")
    expect(
        page.get_by_role("button", name="Other names for Alice Artist", exact=True)
    ).to_be_visible()
    expect(page.get_by_role("button", name="Other names for Alice", exact=True)).to_have_count(0)
    expect(field).to_have_value("")


@pytest.mark.parametrize("variant", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_artist_removal_undo_is_immediate_and_waits_for_pending_delete(
    library_page, variant, fails
):
    page, services = library_page
    seed_name_rule(services, "Main Artist", ["Variant One"])
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    if variant:
        page.get_by_role("button", name="Other names for Main Artist", exact=True).click()
    deleting, restoring = [], []
    page.route("**/api/names?**", lambda route: deleting.append(route))

    def record_restore(route):
        if route.request.method == "PUT":
            restoring.append(route)
        route.fallback()

    page.route("**/api/names", record_restore)
    label = "Remove other name Variant One" if variant else "Remove name group Main Artist"
    name = "Variant One" if variant else "Main Artist"
    remove = page.get_by_role("button", name=label, exact=True)
    remove.click()
    expect(remove).to_have_count(0)
    expect(page.locator('[data-slot="alert-dialog-content"]')).to_have_count(0)
    undo = page.get_by_role("button", name="Undo", exact=True)
    expect(undo).to_be_enabled()
    undo.click()
    undo.click()
    expect(remove).to_be_enabled()
    assert deleting and not restoring
    if fails:
        deleting[0].fulfill(status=500, json={"detail": "Removal failed"})
        expect(page.locator('[data-slot="toast"][data-type="error"]')).to_be_visible()
        expect(page.get_by_text(f"{name} removed", exact=True)).to_have_count(0)
        assert not restoring
    else:
        with page.expect_response(lambda response: response.request.method == "PUT"):
            deleting[0].fallback()
        assert len(restoring) == 1
        expect(page.get_by_text(f"{name} removed", exact=True)).to_have_count(0)
    expect(remove).to_be_enabled()
    assert services.names_list()["items"] == [{"name": "Main Artist", "variants": ["Variant One"]}]


def test_draft_artist_group_undo_restores_unsaved_variant(library_page):
    page, services = library_page
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    page.get_by_label("Artist", exact=True).fill("Draft Artist")
    page.get_by_role("button", name="Add name group", exact=True).click()
    page.get_by_label("Add another name", exact=True).fill("Unfinished variant")
    page.get_by_role("button", name="Remove name group Draft Artist", exact=True).click()
    expect(
        page.get_by_role("button", name="Other names for Draft Artist", exact=True)
    ).to_have_count(0)
    page.get_by_role("button", name="Undo", exact=True).click()
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("Unfinished variant")
    page.reload()
    open_grouping(page, "Groups and duos", "Merge artists")
    expect(
        page.get_by_role("button", name="Other names for Draft Artist", exact=True)
    ).to_be_visible()
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("Unfinished variant")
    assert services.names_list()["items"] == []


def test_artist_undo_failure_can_be_retried(library_page):
    page, services = library_page
    seed_name_rule(services, "Main Artist", ["Other Artist"])
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    with page.expect_response(lambda response: response.request.method == "DELETE"):
        page.get_by_role("button", name="Remove name group Main Artist", exact=True).click()
    failing = [True]
    page.route(
        "**/api/names",
        lambda route: (
            route.fulfill(status=500, json={"detail": "Restore failed"})
            if failing[0] and route.request.method == "PUT"
            else route.fallback()
        ),
    )
    page.get_by_role("button", name="Undo", exact=True).click()
    error = page.locator('[data-slot="toast"][data-type="error"]')
    expect(error).to_be_visible()
    expect(
        error.get_by_role("button", name="Retry", exact=True, include_hidden=True)
    ).to_be_enabled()
    assert services.names_list()["items"] == []
    failing[0] = False
    with page.expect_response(lambda response: response.request.method == "PUT"):
        error.get_by_role("button", name="Retry", exact=True, include_hidden=True).click()
    expect(
        page.get_by_role("button", name="Other names for Main Artist", exact=True)
    ).to_be_visible()
    expect(error).to_have_count(0)
    assert services.names_list()["items"] == [{"name": "Main Artist", "variants": ["Other Artist"]}]


def test_artist_draft_undo_survives_navigation(library_page):
    page, _ = library_page
    page.get_by_role("button", name="Settings", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    page.get_by_label("Artist", exact=True).fill("Draft Artist")
    page.get_by_role("button", name="Add name group", exact=True).click()
    page.get_by_label("Add another name", exact=True).fill("Unfinished variant")
    page.get_by_role("button", name="Remove name group Draft Artist", exact=True).click()
    page.get_by_role("tab", name="General", exact=True).click()
    open_grouping(page, "Groups and duos", "Merge artists")
    page.get_by_role("button", name="Undo", exact=True).click()
    trigger = page.get_by_role("button", name="Other names for Draft Artist", exact=True)
    expect(trigger).to_be_visible()
    trigger.click()
    expect(page.get_by_label("Add another name", exact=True)).to_have_value("Unfinished variant")
