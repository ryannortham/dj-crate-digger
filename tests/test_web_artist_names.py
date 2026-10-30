from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_web_roundtrip import library_page as library_page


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
    page.get_by_role("tab", name="Artists", exact=True).click()
    composite = page.get_by_role("region", name="Groups and duos", exact=True)
    variants = page.get_by_role("region", name="Name variants", exact=True)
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
    page.get_by_role("tab", name="Discovery", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("Truth x Lies")
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        composite.get_by_role("button", name="Add artist", exact=True).click()
    assert saved.value.request.post_data_json["dry_run"] is False
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("")
    expect(composite).to_contain_text("Truth x Lies")
    with services.db.read() as conn:
        assert [row["name"] for row in services.db.tracks.credits(conn, tid)] == ["Truth x Lies"]

    page.get_by_label("Primary name", exact=True).fill("Hyperbeam")
    page.get_by_label("Primary name", exact=True).press("Enter")
    trigger = page.get_by_role("button", name="Variants for Hyperbeam", exact=True)
    expect(trigger).to_have_attribute("aria-expanded", "true")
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
    page.get_by_label("Add a variant", exact=True).fill("hyper")
    page.get_by_role("tab", name="Discovery", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    expect(page.get_by_label("Add a variant", exact=True)).to_have_value("hyper")
    page.get_by_label("Add a variant", exact=True).fill("OMNOM pres. HYPERBEAM")
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        variants.get_by_role("button", name="Add variant to Hyperbeam", exact=True).click()
    assert saved.value.request.post_data_json["dry_run"] is False
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(saved_variants.get_by_text("OMNOM pres. HYPERBEAM", exact=True)).to_be_visible()
    page.get_by_label("Add a variant", exact=True).fill("hyper")
    page.get_by_role("option", name="OMNOM (Hyperbeam)", exact=True).click()
    expect(page.get_by_label("Add a variant", exact=True)).to_have_value("")
    expect(trigger).to_have_attribute("aria-expanded", "true")
    expect(saved_variants.get_by_text("OMNOM (Hyperbeam)", exact=True)).to_be_visible()
    page.get_by_label("Add a variant", exact=True).fill("Hyperbeam alternate")
    page.get_by_label("Add a variant", exact=True).press("Enter")
    expect(saved_variants.get_by_text("Hyperbeam alternate", exact=True)).to_be_visible()
    page.get_by_role("button", name="Remove variant Hyperbeam alternate", exact=True).click()
    page.get_by_role("alertdialog").get_by_role("button", name="Remove", exact=True).click()
    expect(saved_variants.get_by_text("Hyperbeam alternate", exact=True)).to_have_count(0)
    assert next(rule for rule in services.names_list()["items"] if rule["name"] == "Hyperbeam")[
        "variants"
    ] == ["OMNOM pres. HYPERBEAM", "OMNOM (Hyperbeam)"]
    for label in ("Review", "Cancel", "Save", "Back", "Recovery backup"):
        expect(page.get_by_role("button", name=label, exact=True)).to_have_count(0)
    expect(page.get_by_role("dialog")).to_have_count(0)
    evidence = Path(__file__).parents[1] / ".local" / "artists-ui-review"
    evidence.mkdir(parents=True, exist_ok=True)
    page.screenshot(
        path=str(evidence / f"simple-artists-expanded-{width}.png"),
        full_page=True,
        animations="disabled",
    )
    page.get_by_label("Primary name", exact=True).scroll_into_view_if_needed()
    page.screenshot(
        path=str(evidence / f"simple-artists-inputs-{width}.png"),
        full_page=True,
        animations="disabled",
    )
    page.reload()
    expect(trigger).to_have_attribute("aria-expanded", "false")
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


def test_composite_removal_requires_confirmation(library_page):
    page, services = library_page
    with services.db.connect() as conn:
        services.db.settings.put(
            conn, "artist_name_rules", [{"name": "Truth x Lies", "variants": []}]
        )
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    with page.expect_response(lambda r: r.request.method == "DELETE") as saved:
        page.get_by_role("button", name="Remove Truth x Lies", exact=True).click()
        page.get_by_role("alertdialog").get_by_role("button", name="Remove", exact=True).click()
    assert "dry_run=false" in saved.value.url
    expect(page.get_by_role("button", name="Remove Truth x Lies", exact=True)).to_have_count(0)
    assert services.names_list()["items"] == []


def test_composite_save_preserves_the_merge_draft(library_page):
    page, _ = library_page
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    page.get_by_label("Primary name", exact=True).fill("Hyperbeam")
    page.get_by_role("button", name="Add name group", exact=True).click()
    page.get_by_label("Add a variant", exact=True).fill("Another spelling")
    page.get_by_label("Artist name", exact=True).fill("Truth x Lies")
    composite = page.get_by_role("region", name="Groups and duos", exact=True)
    composite.get_by_role("button", name="Add artist", exact=True).click()
    expect(page.get_by_label("Artist name", exact=True)).to_have_value("")
    expect(page.get_by_role("button", name="Variants for Hyperbeam")).to_be_visible()
    page.reload()
    expect(page.get_by_role("button", name="Variants for Hyperbeam")).to_be_visible()
    expect(page.get_by_label("Add a variant", exact=True)).to_have_value("Another spelling")


def test_saved_variant_and_whole_merge_removal_require_confirmation(library_page):
    page, services = library_page
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "artist_name_rules",
            [{"name": "Main Artist", "variants": ["Variant One", "Variant Two"]}],
        )
        first = services.db.tracks.upsert(conn, "Variant One", "First")
        second = services.db.tracks.upsert(conn, "Variant Two", "Second")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    trigger = page.get_by_role("button", name="Variants for Main Artist", exact=True)
    trigger.click()
    remove = page.get_by_role("button", name="Remove variant Variant One", exact=True)
    expect(remove).to_have_attribute("data-variant", "outline")
    remove.click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog.get_by_role("button", name="Cancel")).to_be_focused()
    assert services.names_list()["items"][0]["variants"] == ["Variant One", "Variant Two"]
    dialog.get_by_role("button", name="Cancel").click()
    expect(remove).to_be_visible()
    remove.click()
    page.get_by_role("alertdialog").get_by_role("button", name="Remove", exact=True).click()
    expect(remove).to_have_count(0)
    expect(trigger).to_have_attribute("aria-expanded", "true")
    assert services.names_list()["items"] == [{"name": "Main Artist", "variants": ["Variant Two"]}]
    with services.db.read() as conn:
        assert [row["name"] for row in services.db.tracks.credits(conn, first)] == ["Variant One"]
        assert [row["name"] for row in services.db.tracks.credits(conn, second)] == ["Main Artist"]
    page.evaluate(
        "localStorage.setItem('artist-name-groups-draft', JSON.stringify(['Main Artist']))"
    )
    page.reload()
    page.get_by_role("button", name="Remove name group Main Artist", exact=True).click()
    page.get_by_role("alertdialog").get_by_role("button", name="Remove", exact=True).click()
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    expect(trigger).to_have_count(0)
    assert services.names_list()["items"] == []
    page.reload()
    expect(trigger).to_have_count(0)
    assert page.evaluate("JSON.parse(localStorage.getItem('artist-name-groups-draft'))") == []


def test_failed_merge_keeps_inputs_and_saved_names(library_page):
    page, services = library_page
    services.prefs_set("Main Artist", "producer", "more")
    services.prefs_set("Other Artist", "producer", "block")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    page.get_by_label("Primary name", exact=True).fill("Main Artist")
    page.get_by_role("button", name="Add name group", exact=True).click()
    page.get_by_label("Add a variant", exact=True).fill("Other Artist")
    page.get_by_role("option", name="Other Artist", exact=True).click()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "different producer settings"
    )
    expect(page.get_by_role("button", name="Variants for Main Artist")).to_be_visible()
    expect(page.get_by_label("Add a variant", exact=True)).to_have_value("Other Artist")
    assert services.names_list()["items"] == []


def test_name_inputs_support_enter_suggestions_and_draft_removal(library_page):
    page, services = library_page
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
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

    main = page.get_by_label("Primary name", exact=True)
    for character in "Main Artist":
        main.press_sequentially(character)
        expect(main).to_be_focused()
    expect(main).to_have_value("Main Artist")
    main.press("Enter")
    variant = page.get_by_label("Add a variant", exact=True)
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
    page.get_by_role("alertdialog").get_by_role("button", name="Remove", exact=True).click()
    page.reload()
    expect(page.get_by_role("button", name="Variants for Unfinished Artist")).to_have_count(0)
    assert not any(rule["name"] == "Unfinished Artist" for rule in services.names_list()["items"])


def test_failed_group_removal_keeps_group_and_confirmation(library_page):
    page, services = library_page
    with services.db.connect() as conn:
        services.db.settings.put(
            conn,
            "artist_name_rules",
            [{"name": "Main Artist", "variants": ["Other Artist"]}],
        )
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    page.get_by_role("button", name="Remove name group Main Artist", exact=True).click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_contain_text("primary name and all its variant mappings")
    page.route(
        "**/api/names?**",
        lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"detail":"Removal failed"}'
        ),
    )
    dialog.get_by_role("button", name="Remove", exact=True).click()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Request failed."
    )
    assert services.names_list()["items"] == [{"name": "Main Artist", "variants": ["Other Artist"]}]
    dialog.get_by_role("button", name="Cancel").click()
    expect(page.get_by_role("button", name="Variants for Main Artist")).to_be_visible()


@pytest.mark.parametrize("width", [390, 1440])
def test_artist_fields_block_controls_and_render_markup_as_literal_text(library_page, width):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Artists", exact=True).click()
    writes = []
    page.on(
        "request", lambda request: writes.append(request.url) if request.method == "PUT" else None
    )
    field = page.get_by_label("Artist name", exact=True)
    field.fill("Hidden\u202ename")
    page.get_by_role("button", name="Add artist", exact=True).click()
    expect(field).to_have_value("Hidden\u202ename")
    assert writes == []
    assert services.names_list()["items"] == []
    primary = page.get_by_label("Primary name", exact=True)
    primary.fill("Hidden\u200bname")
    primary.press("Enter")
    expect(primary).to_have_value("Hidden\u200bname")
    expect(page.get_by_role("button", name="Variants for Hidden\u200bname")).to_have_count(0)
    literal = '<img src=x onerror="window.nameExecuted=true">'
    field.fill(literal)
    field.press("Enter")
    expect(field).to_have_value("")
    expect(page.locator(".editable-list-rows")).to_contain_text(literal)
    expect(page.locator(".editable-list-rows img")).to_have_count(0)
    assert page.evaluate("window.nameExecuted === undefined")
