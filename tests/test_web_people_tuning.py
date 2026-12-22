"""People, tuning and activity flows with local request doubles and no external side effects."""

import json
import re
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import expect
from web_helpers import (
    PreparedDigDouble,
    check_phone_brand,
    fulfil_disabled_download_stream,
    fulfil_owner_auth,
    fulfil_web_asset,
    resize_and_settle,
    settle,
)


@pytest.fixture
def app_page(browser_page):
    return browser_page


def filter_controls(page, subject):
    search = page.get_by_role("combobox", name=f"Search {subject}", exact=True)
    toggle = page.get_by_role(
        "button", name=f"Toggle {subject.removesuffix('s')} filters", exact=True
    )
    expect(search).to_be_disabled()
    expect(toggle).to_be_disabled()
    return search, toggle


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
        elif path.startswith("/api/runs/") and path.endswith("/events"):
            status, body = 503, {"detail": "SSE unavailable in mock"}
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
    title = (
        ".track-select .track-title strong"
        if page.viewport_size["width"] <= 850
        else "#playing strong"
    )
    expect(page.locator(title).first).to_have_text("Discovery")
    return data


def test_artist_skeletons_follow_directory_and_profile_layouts(app_page):
    app_page.set_viewport_size({"width": 390, "height": 844})
    mock_app(app_page)
    held = []
    app_page.route("**/api/people?*", lambda route: held.append(route))
    app_page.get_by_role("button", name=re.compile("^(Artists|People)$"), exact=True).click()
    loading = app_page.get_by_role("status", name="Loading artists", exact=True)
    expect(loading).to_be_visible()
    filters = filter_controls(app_page, "artists")
    expect(app_page.locator(".person-row")).to_have_count(0)
    expect(loading.locator("svg")).to_have_css("animation-name", "none")
    assert loading.bounding_box()["height"] <= 44
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    held.pop().fulfill(
        json={
            "items": [{"person_id": 1, "name": "Both"}],
            "total": 1,
        }
    )
    expect(loading).to_have_count(0)
    expect(app_page.locator(".portrait-card-summary")).to_contain_text("0 tracks")
    expect(app_page.locator(".person-row")).to_have_attribute("data-media-card", "portrait")
    for control in filters:
        expect(control).to_be_enabled()
    app_page.route(
        "https://resources.tidal.com/images/profile-fixture.jpg",
        lambda route: route.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="180" height="180"><rect width="180" height="180" fill="white"/></svg>',
        ),
    )
    profiles = []
    app_page.route("**/api/people/1?*", lambda route: profiles.append(route))
    # Intent starts one cache-only read before navigation; clicking reuses that request.
    with app_page.expect_request("**/api/people/1?*"):
        app_page.get_by_role("button", name="Both", exact=True).focus()
    expect(app_page.locator(".person-row")).to_be_visible()
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.get_by_role("status", name="Loading artist sections")).to_be_visible()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    toolbar = app_page.locator(".workspace-header .artist-toolbar")
    expect(toolbar.get_by_role("heading", name="Artists", exact=True)).to_be_visible()
    expect(toolbar.get_by_role("button", name="Back", exact=True)).to_be_enabled()
    toolbar_box = toolbar.bounding_box()
    assert len(profiles) == 1
    portrait = app_page.locator(".mobile-profile-heading .person-card-image")
    expect(portrait).to_have_attribute("data-artwork", "missing")
    expect(portrait).to_be_visible()
    expect(app_page.locator(".mobile-profile-heading .portrait-card h1")).to_have_text("Both")
    expect(app_page.locator(".mobile-profile-heading .profile-details")).to_be_visible()
    expect(app_page.locator(".mobile-profile-heading .profile-controls")).to_be_visible()
    skeleton_columns = {
        section: app_page.locator(f".mobile-profile-heading .{section}").bounding_box()
        for section in ("portrait-card", "profile-details", "profile-facts", "profile-controls")
    }
    sections = app_page.get_by_role("status", name="Loading artist sections")
    expect(sections.locator(".profile-section h3")).to_have_text(["Tracks", "Collection", "Sets"])
    expect(sections.locator("[data-list-loading]")).to_have_count(3)
    expect(sections.locator('[data-slot="skeleton"]')).to_have_count(0)
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # Navigation remains available while a slow profile request is in flight.
    app_page.get_by_role("button", name="Back", exact=True).click()
    expect(app_page.get_by_role("button", name="Both", exact=True)).to_be_visible()
    profiles.pop().fulfill(
        json={
            "person_id": 1,
            "name": "Both",
            "search_waits": [{"source": "Catalogue", "until": "2026-10-28T12:00:00Z"}],
            "genre_tags": ["Dance", "Tech House", "Garage", "Bass House", "Drum & Bass"],
            "artwork": [
                {
                    "provider": "tidal",
                    "provider_label": "Tidal",
                    "profile_url": "https://tidal.com/artist/1",
                    "url": "https://resources.tidal.com/images/profile-fixture.jpg",
                    "biography": "A producer and DJ. " * 40 + "\n\nA second paragraph.",
                },
                {
                    "provider": "beatport",
                    "provider_label": "Beatport",
                    "profile_url": "https://www.beatport.com/artist/both/2",
                },
            ],
            "collection": {"items": [], "total": 6},
            "recommendations": {"items": [], "total": 3},
            "tracklists": {"items": [], "total": 4},
        }
    )
    expect(app_page.locator(".person-profile")).to_have_count(0)
    app_page.get_by_role("button", name="Both", exact=True).click()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    expect(app_page.get_by_role("status", name="Loading artist sections")).to_have_count(0)
    assert toolbar.bounding_box() == pytest.approx(toolbar_box, abs=1)

    for section, skeleton_box in skeleton_columns.items():
        loaded_box = app_page.locator(f".mobile-profile-heading .{section}").bounding_box()
        assert abs(loaded_box["x"] - skeleton_box["x"]) < 1
        assert abs(loaded_box["width"] - skeleton_box["width"]) < 1

    check_loaded_profile(app_page)


def check_trust_dials(card):
    expect(card.get_by_role("slider")).to_have_count(2)
    assert card.get_by_role("slider").evaluate_all("""dials => {
        const [first, second] = dials.map(dial => dial.getBoundingClientRect());
        return first.right <= second.left && first.top === second.top &&
            dials.every(dial => {
                const [value, arc, label] = Array.from(dial.children, el => el.getBoundingClientRect());
                return value.bottom <= arc.top && arc.bottom <= label.top;
            });
    }""")


def check_loaded_profile(app_page):
    card = app_page.locator(".profile-heading, .mobile-profile-heading")
    facts = card.locator(".profile-facts")
    trust = card.locator(".profile-controls").bounding_box()
    tracks = app_page.locator(".profile-section-recommendations").bounding_box()
    collection = app_page.locator(".profile-section-collection").bounding_box()
    gap = collection["y"] - tracks["y"] - tracks["height"]
    assert gap > 0
    assert tracks["y"] - trust["y"] - trust["height"] == pytest.approx(gap, abs=1)
    expect(facts.locator("dt")).to_have_text(["Liked:", "Passed:", "Disliked:"])
    for index, icon in enumerate(("thumbs-up", "hand", "thumbs-down")):
        expect(facts.locator("dd").nth(index).locator(f".lucide-{icon}")).to_be_visible()
    check_trust_dials(card)
    for section, label in (
        ("collection", "Collection · 6"),
        ("recommendations", "Tracks · 3"),
        ("tracklists", "Sets · 4"),
    ):
        expect(
            app_page.locator(f".profile-section-{section}").get_by_role("button").first
        ).to_have_text(label)
    links = card.locator(".profile-links")
    for provider, label in [("tidal", "Tidal"), ("beatport", "Beatport")]:
        link = links.get_by_role("link", name=f"Open Both in {label}", exact=True)
        expect(link).to_be_visible()
        expect(link.locator(f'svg[data-provider-icon="{provider}"]')).to_be_visible()
        expect(link).to_have_text("")
        link.hover()
        expect(app_page.get_by_role("tooltip")).to_have_text(f"{label} profile")
        app_page.keyboard.press("Escape")
        expect(app_page.get_by_role("tooltip")).not_to_be_visible()
    label_colour = facts.locator("dt").first.evaluate("el => getComputedStyle(el).color")
    assert card.locator(".artist-affinity > .text-muted-foreground").evaluate_all(
        "els => els.map(el => getComputedStyle(el).color)"
    ) == [label_colour, label_colour]
    # Check the same artist as the biography moves between columns and a stack.
    resize_and_settle(app_page, 2135, 1000)
    check_profile_layout(app_page, card, facts, links)
    resize_and_settle(app_page, 1120, 1000)
    details = card.get_by_role("button", name="Artist details", exact=True)
    expect(details).to_have_attribute("aria-expanded", "false")
    expect(facts).to_be_hidden()
    expect(app_page.locator(".profile-section-recommendations")).to_be_in_viewport()
    details.click()
    check_profile_layout(app_page, card, facts, links)
    resize_and_settle(app_page, 320, 568)
    review_totals = facts.locator("dl > div:nth-child(-n + 3) dd")
    assert review_totals.evaluate_all(
        "items => new Set(items.map(item => item.getBoundingClientRect().y)).size === 1"
    )
    genres = card.get_by_role("list", name="Genres")
    more = genres.get_by_role("button", name=re.compile(r"Show \d+ more genre"))
    expect(more).to_be_visible()
    target = more.bounding_box()
    assert min(target["width"], target["height"]) >= 44
    measured = card.locator(".person-genre-measure .genre-counter").filter(
        has_text=more.inner_text()
    )
    assert measured.evaluate("el => el.getBoundingClientRect().width") == pytest.approx(
        target["width"], abs=1
    )
    pills = genres.locator('[data-slot="badge"]')
    assert pills.evaluate_all("""badges => {
        const first = badges[0].getBoundingClientRect();
        return badges.every(badge => {
            const rect = badge.getBoundingClientRect();
            return Math.abs(first.height - rect.height) < 1 && Math.abs(first.y - rect.y) < 1;
        });
    }""")
    assert genres.evaluate("el => el.scrollWidth <= el.clientWidth")
    more.click(position={"x": 2, "y": 2})
    popover = app_page.get_by_role("dialog", name="More genres")
    expect(popover).to_be_in_viewport(ratio=1)
    expect(popover.locator("[data-genre-tag]").filter(has_text="Drum & Bass")).to_be_visible()
    app_page.keyboard.press("Escape")
    expect(popover).to_be_hidden()
    resize_and_settle(app_page, 390, 1000)
    check_profile_layout(app_page, card, facts, links)
    expect(card.get_by_role("heading", name="Bio", exact=True)).to_be_visible()
    app_page.get_by_role("button", name="Read more", exact=True).click()
    dialog = app_page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name="Bio of Both")).to_be_visible()
    final_paragraph = dialog.get_by_text("A second paragraph.", exact=True)
    final_paragraph.scroll_into_view_if_needed()
    expect(final_paragraph).to_be_in_viewport(ratio=1)
    dialog.press("Escape")
    expect(dialog).to_be_hidden()


def check_profile_layout(app_page, card, facts, links):
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(links).to_be_visible()
    links_box = links.bounding_box()
    name_box = card.locator("h1").bounding_box()
    if app_page.viewport_size["width"] <= 850:
        assert links_box["y"] >= name_box["y"] + name_box["height"]
        next_search = card.locator(".portrait-card-summary .profile-cooldown")
        expect(next_search).to_have_text("Cooldown until: 28 Oct")
        bio = card.locator(".profile-biography")
        more = bio.get_by_role("button", name="Read more").bounding_box()
        assert abs(links_box["x"] - bio.bounding_box()["x"]) < 1
        assert links_box["x"] + links_box["width"] <= more["x"]
    else:
        assert links_box["y"] + links_box["height"] <= name_box["y"]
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
    identity = card.locator(".profile-portrait, .portrait-card").bounding_box()
    metadata_box = facts.bounding_box()
    controls = card.locator(".profile-controls").bounding_box()
    card_box = card.bounding_box()
    available_width = app_page.locator(".person-profile").bounding_box()["width"]
    assert abs(card_box["width"] - available_width) < 1
    if available_width > 1024:
        assert metadata_box["x"] >= identity["x"] + identity["width"]
        assert controls["x"] >= metadata_box["x"] + metadata_box["width"]
        assert abs(metadata_box["y"] - controls["y"]) < 1
        details = card.locator(".profile-details").bounding_box()
        assert details["x"] >= identity["x"] + identity["width"]
        assert metadata_box["x"] >= details["x"] + details["width"]
        assert abs(details["y"] - metadata_box["y"]) < 1
    elif available_width > 832:
        assert metadata_box["y"] >= identity["y"] + identity["height"]
        assert controls["x"] >= metadata_box["x"] + metadata_box["width"]
    else:
        previous = card.locator(".profile-details").bounding_box()
        assert previous["y"] >= identity["y"] + identity["height"]
        assert metadata_box["y"] >= previous["y"] + previous["height"]
        assert controls["y"] >= metadata_box["y"] + metadata_box["height"]
    image_box = card.locator(".profile-hero-image, .person-card-image").bounding_box()
    assert image_box["width"] <= card_box["width"]
    expect(card.locator(".profile-hero-image, .person-card-image")).not_to_have_css(
        "mask-image", "none"
    )
    if app_page.viewport_size["width"] == 390:
        toolbar = app_page.locator(".artist-toolbar")
        expect(toolbar.get_by_role("button", name="Back", exact=True)).to_be_visible()
        expect(toolbar).to_be_in_viewport(ratio=1)
        assert identity["height"] == 92
    else:
        expect(card.get_by_role("button", name="Back", exact=True)).to_have_css(
            "background-color", "rgba(0, 0, 0, 0.5)"
        )
    assert card.get_by_role("slider").first.bounding_box()["width"] >= 100


def check_artist_card_layout(app_page, cards, width):
    first, second, third = [cards.nth(index).bounding_box() for index in range(3)]
    if width >= 1600:
        assert abs(first["y"] - second["y"]) < 1
        assert second["x"] > first["x"] + first["width"]
        assert third["y"] >= first["y"] + first["height"]
    else:
        assert second["y"] >= first["y"] + first["height"]
    card = cards.first
    if width <= 600:
        expect(card.get_by_role("slider")).to_have_count(0)
        expect(card.locator(".portrait-card-summary")).to_contain_text("3 tracks")
        assert first["height"] == 92
        assert second["y"] - first["y"] - first["height"] == 8
        assert card.locator(".person-card-image").bounding_box()["width"] >= 100
        assert card.evaluate("""el => {
            const select = el.querySelector('.portrait-card-select');
            const box = el.getBoundingClientRect();
            const target = document.elementFromPoint(box.x + 20, box.y + box.height / 2);
            return select.getBoundingClientRect().height >= 44 && select.contains(target);
        }""")
        toggle = card.locator("button.dig-membership-toggle")
        expect(toggle).to_have_accessible_name("Remove Both from next dig")
        expect(toggle).to_have_attribute("aria-pressed", "true")
        expect(toggle.locator(".lucide-pickaxe")).to_be_visible()
        assert toggle.bounding_box()["width"] == 44
        assert card.evaluate("el => el.scrollWidth <= el.clientWidth")
        return
    tags = card.get_by_role("list", name="Genres", exact=True)
    expect(card.locator(".person-genres > span")).to_have_text("Genres:")
    labels = card.locator(".artist-affinity > .text-muted-foreground")
    expect(labels).to_have_text(["Producer", "Selector"])
    check_trust_dials(card)

    items = tags.get_by_role("listitem")
    texts = items.all_text_contents()
    genres = ["Dance", "Bass House", "Drum & Bass", "Garage", "Techno"]
    if texts[-1].startswith("+"):
        hidden = int(texts[-1][1:])
        assert texts[:-1] == genres[:-hidden]
        expect(items.last).not_to_have_attribute("title")
        items.last.hover()
        tooltip = app_page.get_by_role("tooltip")
        expect(tooltip.get_by_role("listitem")).to_have_text(genres[-hidden:])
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
    for cells in (keys, values):
        centres = [cell.bounding_box()["y"] + cell.bounding_box()["height"] / 2 for cell in cells]
        gaps = [right - left for left, right in zip(centres, centres[1:], strict=False)]
        assert max(gaps) - min(gaps) < 1
    assert (
        max(key.bounding_box()["x"] for key in keys) - min(key.bounding_box()["x"] for key in keys)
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
        assert image["x"] + image["width"] <= identity["x"] + 1
        assert texts[0] == genres[0]
        assert controls["x"] >= identity["x"] + identity["width"]
        assert abs(controls["y"] - identity["y"]) < 1
        assert abs(controls["y"] - first["y"] - 16) < 1
    expect(card.get_by_role("slider")).to_have_count(2)
    expect(card.get_by_role("slider", name="Producer trust for Both")).to_be_visible()
    assert round(card.get_by_role("slider").first.bounding_box()["width"]) >= 50
    assert (
        abs(
            card.locator(".person-genres").bounding_box()["x"]
            - card.locator(".artist-affinities").bounding_box()["x"]
        )
        < 1
    )


def test_artist_cards_match_history_layout_and_add_to_next_dig(app_page):
    app_page.set_viewport_size({"width": 2700, "height": 1000})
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
                    for index, name in enumerate(
                        [
                            "Both",
                            "Fisher",
                            "A very long artist collaboration with a second selector",
                            "Fourth",
                            "Fifth",
                            "Sixth",
                        ],
                        1,
                    )
                ],
                "total": 6,
            }
        ),
    )
    app_page.get_by_role("button", name="Artists", exact=True).click()
    cards = app_page.locator(".people-grid[aria-label=Artists] .person-row")
    expect(cards).to_have_count(6)
    check_artist_card_layout(app_page, cards, 2700)
    # Leave the genre tooltip before resizing. A card under the pointer prefetches its profile.
    app_page.mouse.move(0, 0)
    resize_and_settle(app_page, 390, 620)
    check_artist_card_layout(app_page, cards, 390)
    for width, height in ((320, 568), (430, 932), (844, 390), (390, 620)):
        resize_and_settle(app_page, width, height)
        assert cards.evaluate_all("""rows => rows.every(row => {
            const bounds = selector => row.querySelector(selector).getBoundingClientRect();
            const title = bounds('.portrait-card-name');
            const summary = bounds('.portrait-card-summary');
            const portrait = bounds('.person-card-image');
            const toggle = bounds('.portrait-card-action');
            const box = row.getBoundingClientRect();
            return title.right <= summary.left && summary.right <= toggle.left
                && Math.abs(title.left - portrait.left) < 1
                && Math.abs(title.bottom - box.bottom) < 1
                && box.height === 92 && Math.abs(portrait.height - box.height) < 1
                && Math.abs(toggle.top - box.top - 4) < 1
                && Math.abs(box.right - toggle.right - 4) < 1
                && toggle.width === 44 && toggle.height === 44
                && row.scrollWidth <= row.clientWidth;
        })"""), width
    # The same header must stay above the scrollable cards after collapsing to one column.
    main = app_page.locator("main")
    header = app_page.locator(".main-panel .page-header")
    before = header.bounding_box()
    main.evaluate("el => el.scrollTop = el.scrollHeight")
    assert main.evaluate("el => el.scrollTop") > 0
    after = header.bounding_box()
    assert abs(after["y"] - before["y"]) < 1
    assert abs(after["y"] + after["height"] - main.bounding_box()["y"]) < 1
    assert header.evaluate("""el => {
        const box = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + 1));
    }""")
    main.evaluate("el => el.scrollTop = 0")
    toggle = cards.first.locator("button.dig-membership-toggle")
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert data["dig"].rows[0]["removed"]
    toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    fisher = cards.nth(1).locator("button.dig-membership-toggle")
    expect(fisher).to_have_attribute("aria-pressed", "false")
    fisher.click()
    expect(fisher).to_have_attribute("aria-pressed", "true")
    expect(app_page.locator("#heading")).to_have_text("Artists")
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "Fisher"])
    toggle = app_page.get_by_role("radio", name="Pass on Fisher", exact=True)
    toggle.click()
    expect(toggle).to_be_checked()
    assert data["dig"].rows[1]["verdict"] == "down"
    app_page.get_by_role("button", name="Artists", exact=True).click()
    expect(cards.first.locator("button.dig-membership-toggle")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(cards.nth(1).locator("button.dig-membership-toggle")).to_have_attribute(
        "aria-pressed", "false"
    )
    app_page.reload()
    expect(cards.first.locator("button.dig-membership-toggle")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(cards.nth(1).locator("button.dig-membership-toggle")).to_have_attribute(
        "aria-pressed", "false"
    )
    assert any(
        method == "POST" and path == "/api/digs/selectors" and json.loads(body)["name"] == "Both"
        for method, path, body in data["calls"]
    )
    expect(app_page.locator(".person-profile")).to_have_count(0)


def test_track_headings_stay_below_top_bar_after_scroll_and_resize(app_page):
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
    app_page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(app_page.locator(".track-row")).to_have_count(40)

    def check_sticky_columns():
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

    check_sticky_columns()
    resize_and_settle(app_page, 1000, 900)
    check_sticky_columns()
    resize_and_settle(app_page, 1440, 900)
    check_sticky_columns()


def test_artist_and_genre_chips_filter_full_directory(app_page):
    app_page.set_viewport_size({"width": 390, "height": 900})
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
    expect(cards).to_have_count(1)
    suggestion = page.get_by_role("option", name="Artist 61", exact=True)
    expect(suggestion.locator(".portrait")).to_be_visible()
    suggestion.click()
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
    expect(filter_bar.get_by_role("button", name="Filter artists", exact=True)).to_have_count(0)
    assert page.get_by_role("button", name="Remove Artist 61 filter").bounding_box()["height"] >= 44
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
    # Returning to the unfiltered directory can reuse more than the first cached page.
    expect(cards.nth(11)).to_be_visible()
    expect(cards.first).to_contain_text("Artist 1")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    page.mouse.move(0, 0)
    expect(toggle).to_have_css("background-color", neutral_action_background)
    directory_search.fill("house")
    genre_suggestion = page.get_by_role("option", name="Deep House", exact=True)
    expect(genre_suggestion.locator('[data-genre-tag][data-slot="badge"]')).to_have_text(
        "Deep House"
    )
    genre_suggestion.click()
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
    expect(page.get_by_role("button", name="Filter artists", exact=True)).to_have_count(0)
    directory_search.fill("Artist 61")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(cards).to_have_count(1)
    page.get_by_role("option", name="Artist 61", exact=True).click()
    expect(cards.first).to_contain_text("Artist 61")
    directory_search.fill("Artist 2")
    page.get_by_role("option", name="Artist 2", exact=True).click()
    expect(cards).to_have_count(2)
    artist_badge = page.get_by_role("button", name="Remove Artist 2 filter", exact=True)
    expect(artist_badge).to_have_attribute("data-slot", "badge")
    expect(artist_badge.locator(":scope > span").last).to_have_text("Artist 2")
    expect(artist_badge.locator(".portrait")).to_be_visible()
    assert artist_badge.locator(".portrait").bounding_box()["width"] == 16
    page.get_by_role("button", name="Filter genres", exact=True).click()
    genre_option = page.get_by_role("option", name="Deep House", exact=True)
    expect(genre_option.locator('[data-genre-tag][data-slot="badge"]')).to_have_text("Deep House")
    genre_option.click()
    genre_badge = page.get_by_role("button", name="Remove Deep House filter", exact=True)
    expect(genre_badge).to_have_attribute("data-slot", "badge")
    expect(genre_badge).to_have_attribute("data-genre-tag", "true")
    expect(genre_badge).to_have_text("Deep House")
    expect(genre_badge.locator(".portrait")).to_have_count(0)
    expect(cards).to_have_count(1)
    directory_search.fill("unmatched artist")
    expect(page.get_by_role("option", name="Contains “unmatched artist”")).to_have_count(0)
    expect(cards).to_have_count(0)
    directory_search.press("Escape")
    expect(
        page.get_by_role("listbox", name="Matching artists and genres", exact=True)
    ).not_to_be_visible()
    directory_search.fill("")
    expect(cards).to_have_count(1)
    expect(cards.first).to_contain_text("Artist 61")
    toggle.click()
    expect(page.get_by_role("group", name="Artist filters", exact=True)).to_have_count(0)
    expect(cards).to_have_count(1)
    expect(toggle).to_have_text("3")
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
    expect(directory_search).to_have_value("HOUSE")


def test_dig_landing_selection_search_and_navigation(app_page):
    app_page.set_viewport_size({"width": 1440, "height": 900})
    data = mock_app(app_page)
    app_page.goto("http://crate.test/")
    expect(app_page.locator("#heading")).to_have_text("Listen")
    expect(app_page.locator(".sidebar nav button")).to_have_text(["Listen", "New Dig", "Artists"])
    # Older desktop sessions stored New Dig as the landing view on the root URL.
    app_page.evaluate("history.replaceState({landing: 'dig'}, '')")
    app_page.reload()
    expect(app_page.locator("#heading")).to_have_text("Listen")
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator("#heading")).to_have_text("On Deck")
    app_page.go_back()
    expect(app_page.locator("#heading")).to_have_text("Listen")
    app_page.go_forward()
    expect(app_page.locator("#heading")).to_have_text("On Deck")
    app_page.locator(".brand").click()
    expect(app_page.locator("#heading")).to_have_text("Listen")
    app_page.set_viewport_size({"width": 390, "height": 900})
    app_page.goto("http://crate.test/")
    expect(app_page.locator("#heading")).to_have_text("Listen")
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator("#heading")).to_have_text("New Dig")
    expect(app_page.locator(".sidebar nav button").first).to_have_text("Listen")
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both"])
    expect(app_page.get_by_role("button", name="Suggest people")).to_have_count(0)
    expect(app_page.get_by_role("button", name="Move Both up")).to_have_count(0)
    assert not any(path == "/api/runs" and method == "POST" for method, path, _ in data["calls"])
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    expect(app_page.locator(".portrait-card-summary")).to_have_text("Test Venue")
    expect(app_page.get_by_role("button", name="Options for Both")).to_have_count(0)
    expect(app_page.get_by_role("link", name="Both @ Test Venue")).to_be_visible()
    expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    assert not any(
        method == "POST" and path == "/api/digs/prepare" for method, path, _ in data["calls"]
    )
    field.fill("New Person")
    app_page.get_by_role("option", name="Add “New Person”").click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "New Person"])
    app_page.get_by_role("button", name="Artists", exact=True).click()
    app_page.get_by_role("button", name="New Dig", exact=True).click()
    expect(app_page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "New Person"])
    app_page.get_by_role("radio", name="Pass on Both").click()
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
    expect(app_page.get_by_role("button", name="View logs", exact=True)).to_have_count(0)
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


def test_mobile_dig_search_replaces_the_deck_while_catalogues_load(app_page):
    app_page.set_viewport_size({"width": 320, "height": 844})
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
    tabs = app_page.get_by_role("tablist", name="Dig views", include_hidden=True)
    tabs_top = tabs.bounding_box()["y"]
    field = app_page.get_by_role("combobox", name="Add an artist or DJ")
    expect(field).to_be_in_viewport(ratio=1)
    expect(field).not_to_be_focused()
    expect(field).to_have_attribute("placeholder", "Search artists…")
    field.click()
    expect(tabs).to_be_visible()
    field_top = field.bounding_box()["y"]
    main = app_page.locator("main").bounding_box()
    with app_page.expect_request(
        lambda request: (
            "/api/people/search?" in request.url and "catalogue=false" not in request.url
        )
    ):
        field.fill("do")
    options = app_page.locator(".dig-matches [role=option] .truncate")
    expect(options).to_have_text(["Dom Trusted", "Dom"])
    expect(app_page.locator(".dig-search-status")).to_have_text("Searching…")
    expect(app_page.get_by_role("option", name="Add Dom to this dig", exact=True)).to_be_enabled()
    bounds = field.bounding_box()
    assert bounds["width"] <= 512
    assert bounds["x"] + bounds["width"] <= 320
    expect(card).to_be_hidden()
    assert abs(bounds["y"] - field_top) < 1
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
    # Keep the live results open while the phone width and motion preference change.
    for width, motion in ((320, "reduce"), (390, "no-preference")):
        app_page.emulate_media(reduced_motion=motion)
        resize_and_settle(app_page, width, 844)
        bounds = field.bounding_box()
        assert bounds["x"] + bounds["width"] <= width
        expect(card).to_be_hidden()
        expect(field).to_be_focused()
        menu = app_page.locator(".dig-matches").bounding_box()
        assert menu["y"] >= bounds["y"] + bounds["height"]
        expect(app_page.get_by_role("region", name="Dig summary")).to_be_hidden()
        assert menu["y"] < main["y"]
        assert menu["y"] + menu["height"] <= main["y"] + main["height"] + 1
        assert menu["x"] + menu["width"] <= width
        expect(app_page.locator(".dig-search-status")).to_have_count(0)
        expect(app_page.locator(".dig-matches a, .dig-matches .lucide-plus")).to_have_count(0)
        expect(app_page.locator(".dig-matches")).not_to_contain_text("search is unavailable")
        expect(app_page.locator(".dig-matches")).not_to_contain_text("Use profile")
        # A phone keyboard can shrink only the visual viewport, leaving the layout unchanged.
        app_page.evaluate("""() => {
            Object.defineProperty(visualViewport, "height", {configurable: true, value: 480});
            visualViewport.dispatchEvent(new Event("resize"));
        }""")
        manual = app_page.get_by_role("option", name="Add “do”", exact=True)
        manual.scroll_into_view_if_needed()
        expect(manual).to_be_in_viewport(ratio=1)
        box = manual.bounding_box()
        assert box["y"] + box["height"] <= 481
        assert abs(field.bounding_box()["y"] - field_top) < 1
        app_page.evaluate("""() => {
            delete visualViewport.height;
            visualViewport.dispatchEvent(new Event("resize"));
        }""")
    # Compare the restored deck at the same width as the original measurement.
    resize_and_settle(app_page, 320, 844)
    field.press("Escape")
    expect(app_page.locator(".dig-matches")).to_be_hidden()
    settle(card)
    assert abs(card.bounding_box()["y"] - card_top) < 1
    expect(field).to_have_value("do")
    field.press("ArrowDown")
    expect(app_page.locator(".dig-matches")).to_be_visible()
    app_page.get_by_role("option", name="Add Dom Trusted to this dig", exact=True).click()
    expect(app_page.get_by_role("dialog")).to_be_hidden()
    expect(app_page.locator(".dig-matches")).to_be_hidden()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both", "Dom Trusted"])
    assert data["dig"].rows[-1]["name"] == "Dom Trusted"
    expect(field).to_have_value("")
    field.fill("dom")
    app_page.get_by_role("option", name="Add Dom to this dig", exact=True).click()
    expect(app_page.locator(".dig-person-name")).to_have_text(["Both", "Dom Trusted", "Dom"])
    assert data["dig"].rows[-1]["name"] == "Dom"
    field.fill("dom")
    clear = app_page.get_by_role("button", name="Clear search", exact=True)
    clear.click()
    expect(field).to_have_value("")
    expect(field).to_be_focused()
    expect(clear).to_have_count(0)
    expect(tabs).to_be_visible()
    expect(app_page.locator(".dig-matches")).to_be_hidden()
    settle(card)
    assert abs(card.bounding_box()["y"] - card_top) < 1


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
        if page.viewport_size["width"] > 850:
            page.get_by_role("option", name="Contains “DJ”", exact=True).click()
        else:
            page.get_by_role("combobox", name="Search history").press("Enter")
    cards = page.locator(".dig-history-person")
    expect(cards).to_have_count(30)
    page.wait_for_function("!document.activeViewTransition")
    cards.last.scroll_into_view_if_needed()
    expect(cards).to_have_count(60)
    card = cards.filter(
        has=page.get_by_role(
            "button", name="View last dig for DJ 044", exact=True, include_hidden=True
        )
    )
    select = card.get_by_role(
        "button", name="View last dig for DJ 044", exact=True, include_hidden=True
    )
    select.click()
    expect(select).to_have_attribute("aria-pressed", "true")
    return card, select


# Reload the phone profile before browser Back. Use the warm desktop card for in-app Back.
def test_history_artist_back_restores_selection_filter_and_scroll(app_page):
    page = app_page
    mock_app(page)
    offsets = paged_history(page, checked=True)
    for width in (390, 1440):
        phone = width == 390
        offsets.clear()
        page.set_viewport_size({"width": width, "height": 900})
        page.emulate_media(reduced_motion="no-preference" if phone else "reduce")
        if not phone:
            # Desktop adds the same filter via a chip. Clear only the saved phone filter.
            page.evaluate("localStorage.removeItem('dig-history-filters')")
            page.goto("http://crate.test/?view=queue")
        page.get_by_role("button", name="New Dig", exact=True).click()
        page.get_by_role("tab", name="History", exact=True).click()
        card, select = select_second_history_page_artist(page)
        if not phone:
            link = card.get_by_role("link", name="DJ 044", exact=True)
        else:
            link = page.locator(".dig-history-detail h2").get_by_role(
                "link", name="DJ 044", exact=True
            )
        link.scroll_into_view_if_needed()
        scroll_top = page.evaluate("history.state.digHistory.scrollTop")
        assert scroll_top > 1000
        link.click()
        expect(page.locator("#person-heading")).to_have_text("DJ 044")
        if phone:
            # A reload drops the query cache, so Back must fetch the saved pages again.
            page.reload()
            expect(page.locator("#person-heading")).to_have_text("DJ 044")
            page.go_back()
        else:
            page.get_by_role("button", name="Back", exact=True).click()
        expect(
            page.get_by_role("tab", name="History", exact=True, include_hidden=True)
        ).to_have_attribute("aria-selected", "true")
        if phone:
            expect(page.get_by_role("region", name="Last dig")).to_be_visible()
            expect(page.get_by_role("navigation", name="Library")).to_be_visible()
            page.get_by_role("button", name="Back to history").click()
        expect(page.get_by_role("combobox", name="Search history")).to_have_value(
            "DJ" if phone else ""
        )
        expect(select).to_have_attribute("aria-pressed", "true")
        page.wait_for_function("!document.activeViewTransition")
        page.wait_for_function(
            "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
            arg=scroll_top,
        )
        assert abs(page.locator("main").evaluate("e => e.scrollTop") - scroll_top) < 1
        expect(select).to_be_focused()
        expect(page.locator('.dig-history-select[aria-pressed="true"]')).to_have_count(1)
        if not phone:
            expect(page.locator("#inspector h2")).to_have_text("DJ 044")
        assert 30 in offsets


def test_dig_tabs_restore_independent_scroll_search_selection_and_sections(app_page):
    page = app_page
    page.set_viewport_size({"width": 390, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    data = mock_app(page)
    for i in range(2, 31):
        data["dig"].add({"person_id": i, "name": f"Selector {i}"})
    paged_history(page, checked=False)
    page.get_by_role("button", name="New Dig", exact=True).click()
    field = page.get_by_role("combobox", name="Add an artist or DJ")
    expect(page.locator(".dig-selector")).to_have_count(30)
    toggle = page.get_by_role("radio", name="Pass on Selector 21", exact=True)
    toggle.click()
    expect(toggle).to_be_checked()
    page.wait_for_function("!document.activeViewTransition")
    page.locator(".dig-selector").nth(20).scroll_into_view_if_needed()
    deck_scroll = page.locator("main").evaluate("e => e.scrollTop")
    assert deck_scroll > 500
    field.fill("Unfinished artist query")
    check_phone_brand(page)
    expect(toggle).to_be_hidden()
    field.press("Escape")
    expect(toggle).to_be_in_viewport()
    assert abs(page.locator("main").evaluate("e => e.scrollTop") - deck_scroll) < 1
    tabs = page.get_by_role("tablist", name="Dig views")
    on_deck = tabs.bounding_box()
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_role("combobox", name="Search history")).to_be_visible()
    history = tabs.bounding_box()
    for axis in ("x", "y"):
        assert abs(history[axis] - on_deck[axis]) < 1
    _, select = select_second_history_page_artist(page)
    expect(page.get_by_role("button", name="Sets · 0", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    page.get_by_role("button", name="Back to history").click()
    expect(select).to_be_focused()
    history_scroll = page.locator("main").evaluate("e => e.scrollTop")
    assert history_scroll > 1000
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(field).to_have_value("Unfinished artist query")
    expect(page.locator(".dig-selector")).to_have_count(29)
    expect(toggle).to_have_count(0)
    page.wait_for_function("!document.activeViewTransition")
    page.wait_for_function(
        "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
        arg=deck_scroll,
    )
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_role("combobox", name="Search history")).to_have_value("DJ")
    expect(select).to_have_attribute("aria-pressed", "true")
    expect(select).to_be_focused()
    # Finish the snapshot animation before Playwright scrolls the card for its next click.
    page.wait_for_function("!document.activeViewTransition")
    page.wait_for_function(
        "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
        arg=history_scroll,
    )
    select.click()
    expect(page.get_by_role("button", name="Sets · 0", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    page.get_by_role("button", name="Back to history").click()
    expect(select).to_be_focused()

    # The tab memories also survive the artist-page round trip.
    select.click()
    page.locator(".dig-history-detail h2").get_by_role("link", name="DJ 044", exact=True).click()
    expect(page.locator("#person-heading")).to_have_text("DJ 044")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(select).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Back to history").click()
    expect(select).to_be_focused()
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(field).to_have_value("Unfinished artist query")
    expect(page.locator(".dig-selector")).to_have_count(29)
    expect(toggle).to_have_count(0)
    page.wait_for_function("!document.activeViewTransition")
    page.wait_for_function(
        "expected => Math.abs(document.querySelector('main').scrollTop - expected) < 1",
        arg=deck_scroll,
    )


def test_artist_collection_lookup_updates_covers_and_plays_in_shared_player(app_page):
    from test_web_playback import local_audio

    app_page.set_viewport_size({"width": 390, "height": 1000})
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
    cards = collection.locator(".phone-song")
    expect(cards).to_have_count(3)
    expect(cards.first.locator(".row-cover")).to_have_attribute("data-artwork", "loading")
    expect(collection.get_by_role("button", name="Play Collection song 501")).to_have_count(0)
    state["ready"] = True
    play = collection.get_by_role("button", name="Play Collection song 501", exact=True)
    expect(play).to_be_visible()
    expect(cards.first.locator(".row-cover")).to_have_attribute("data-artwork", "ready")
    expect(cards.nth(2).locator(".row-cover")).to_have_attribute("data-artwork", "missing")
    expect(cards.nth(2).get_by_role("button", name=re.compile("^Play "))).to_have_count(0)
    expect(cards.nth(2).get_by_role("button", name=re.compile("^Track details"))).to_be_visible()
    activity = cards.first.locator(".profile-track-activity")
    expect(activity.locator("dt, dd")).to_have_text(["Plays", "3", "Added", "1 Sept 2026"])
    expect(cards.first.locator(".cover-card")).not_to_have_attribute("data-selected", "true")
    expect(cards.first).to_contain_text("House")
    assert not calls
    play.click()
    app_page.wait_for_function("!document.querySelector('audio').paused")
    player = app_page.get_by_role("dialog", name="Now playing", exact=True)
    expect(player.locator("#playing strong")).to_have_text("Collection song 501")
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")
    expect(app_page.locator(".player .review-actions")).to_have_count(0)
    indicator = app_page.locator("#detail-actions .collection-status")
    expect(indicator).to_have_attribute("aria-label", "Added to rekordbox: 1 Sept 2026")
    icon_box = indicator.bounding_box()
    provider_box = app_page.locator(".player-provider-link").bounding_box()
    assert icon_box["width"] == provider_box["width"] == 44
    assert icon_box["height"] == provider_box["height"] == 44
    indicator.hover()
    expect(app_page.locator('[role="tooltip"]:not([data-state="closed"])')).to_contain_text(
        "Added to rekordbox: 1 Sept 2026"
    )
    app_page.keyboard.press("Escape")
    if player.is_visible():
        app_page.go_back()
    app_page.evaluate("window.collectionAudio = document.querySelector('audio')")
    app_page.locator(".mobile-mini").get_by_role("button", name="Pause", exact=True).click()
    app_page.wait_for_function("document.querySelector('audio').paused")
    assert cards.first.evaluate("""row => {
        const rect = selector => row.querySelector(selector).getBoundingClientRect();
        const card = rect('.cover-card'), cover = rect('.row-cover'), meter = rect('.track-meter');
        const facts = rect('.profile-track-facts');
        return meter.left === cover.left && meter.top === cover.top &&
            facts.left === rect('.track-title').left && facts.bottom < card.bottom;
    }""")
    collection.get_by_role("button", name="Play Collection song 501", exact=True).click()
    app_page.wait_for_function("!document.querySelector('audio').paused")
    player.get_by_role("button", name="Next track", exact=True).click()
    expect(app_page.locator("#playing strong")).to_have_text("Collection song 502")
    expect(indicator).to_have_attribute("aria-label", "Added to rekordbox: Date unknown")
    expect(app_page.locator(".player .review-actions")).to_have_count(0)
    expect(app_page.get_by_role("button", name="Next track", exact=True)).to_be_disabled()
    assert app_page.evaluate("window.collectionAudio === document.querySelector('audio')")
    assert all(tid in submitted for tid in (501, 502, 503))
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_profile_sections_page_independently_and_use_shared_set_links(app_page):
    app_page.set_viewport_size({"width": 2600, "height": 900})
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
    expect(profile_view.get_by_role("button", name="Listen · 25")).to_have_attribute(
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
    recommended_facts = recommendation_cards.first.locator(".profile-dates dt").first.bounding_box()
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
    sets_box = profile_view.locator(".profile-section-tracklists").bounding_box()
    assert sets_box["x"] >= collection_box["x"] + collection_box["width"]
    assert abs(sets_box["width"] - collection_box["width"]) < 1
    assert abs(review_box["width"] - collection_box["width"]) < 1
    expect(
        profile_view.locator(".profile-section-recommendations .profile-item-card")
    ).to_have_count(20)
    reviews = profile_view.get_by_role("region", name="Listen", exact=True)
    expect(reviews.locator(".profile-item-card").first).to_contain_text("Liked")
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
    expect(profile_view.get_by_role("button", name="Collection · 25")).to_have_attribute(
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
    collection.evaluate("el => { el.scrollTop = el.scrollHeight; }")
    expect(collection.get_by_text("Track 24", exact=True)).to_be_attached()
    expect(profile_view.get_by_role("button", name="Sets · 25")).to_have_attribute(
        "aria-expanded", "true"
    )
    sets_region = profile_view.get_by_role("region", name="Sets", exact=True)
    expect(sets_region.locator(".appearance-event span").first).to_have_text("Both @ Venue 0")
    expect(sets_region.locator(".appearance-event time").first).to_have_text("20 Oct 2026")
    expect(sets_region.locator(".appearance-event").first).to_have_attribute("target", "_blank")
    expect(sets_region.locator("img")).to_have_count(0)
    sets_region.locator(".set-list li").nth(19).scroll_into_view_if_needed()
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
        app_page.get_by_role("slider", name="Selector trust for Both", exact=True)
    ).to_be_visible()
    app_page.go_forward()
    expect(app_page.locator(".person-profile h1")).to_have_text("Both")


def test_profile_card_hover_playback_reviews_and_dates(app_page):
    app_page.set_viewport_size({"width": 1440, "height": 1000})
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
    ) == ["Dislike Profile song", "Pass Profile song", "Like Profile song"]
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
        if row.locator(".profile-recommendation-dates dt").count():
            assert dates_box["x"] >= title_box["x"] + title_box["width"]
        else:
            assert dates_box is None
            assert title_box["width"] > row_box["width"] * 0.8
            assert row_box["height"] < 120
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
    card.get_by_role("button", name="Pass Profile song", exact=True).click()
    expect(card.get_by_role("button", name="Pass Profile song", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(card).to_contain_text("Reviewed:")
    mode["response"] = "rejected"
    card.get_by_role("button", name="Dislike Profile song", exact=True).click()
    expect(card.get_by_role("button", name="Pass Profile song", exact=True)).to_have_attribute(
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
    details = cards.nth(1).get_by_role("button", name="Track details: Unreviewed song")
    details.click()
    sheet = app_page.get_by_role("dialog", name="Track details")
    expect(sheet.locator("#detail-heading h2")).to_have_text("Unreviewed song")
    expect(sheet).to_be_focused()
    expect(app_page.locator("#playing strong")).to_have_text("Profile song")
    app_page.keyboard.press("Escape")
    expect(details).to_be_focused()
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert errors == []


def test_artists_restore_directory_profile_and_sidebar_after_refresh(app_page):
    page = app_page
    page.set_viewport_size({"width": 390, "height": 900})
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
    from test_web_playback import local_audio

    local_audio(page)
    page.get_by_role("button", name="Artists", exact=True).click()
    cards = page.locator(".person-row")
    # A short first page may already have triggered the next fetch.
    for index in (11, 41):
        expect(cards.nth(index)).to_be_visible()
        cards.nth(index).scroll_into_view_if_needed()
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
    region = page.get_by_role("region", name="Tracks", exact=True)
    toolbar = page.locator(".workspace-header .artist-toolbar")
    toolbar_box = toolbar.bounding_box()
    region.scroll_into_view_if_needed()
    expect(region.locator(".phone-song")).to_have_count(3)
    region.get_by_role("button", name="Show all 45").click()
    region.locator(".phone-song").last.scroll_into_view_if_needed()
    expect(region.locator(".phone-song")).to_have_count(40)
    region.locator(".phone-song").last.scroll_into_view_if_needed()
    expect(region.locator(".phone-song")).to_have_count(45)
    assert toolbar.bounding_box() == pytest.approx(toolbar_box, abs=1)
    expect(toolbar.get_by_role("button", name="Back", exact=True)).to_be_in_viewport(ratio=1)
    region.get_by_role("button", name="Play Artist song 145", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    player.get_by_role("button", name="Pause", exact=True).click()
    expect(player.locator("#playing strong")).to_have_text("Artist song 145")
    page.go_back()
    page.locator(".person-profile").get_by_role("button", name=re.compile(r"^Collection")).click()
    page.evaluate(
        "() => Promise.all(document.getAnimations().map(a => a.finished.catch(() => {})))"
    )
    section_position = region.evaluate("e => e.scrollTop")
    profile_position = page.locator("main").evaluate("e => e.scrollTop")
    assert page.locator("main").evaluate("""main => {
        const previous = main.scrollTop;
        main.scrollTop = main.scrollHeight;
        const last = main.querySelector('.profile-section-tracklists').getBoundingClientRect();
        const player = document.querySelector('.mobile-mini').getBoundingClientRect();
        main.scrollTop = previous;
        return last.bottom < player.top;
    }""")
    page.reload()
    expect(page.locator(".person-profile h1")).to_have_text("Artist 61")
    expect(region.locator(".phone-song")).to_have_count(45)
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
    artist.click()
    expect(page.locator(".person-profile h1")).to_have_text("Artist 61")
    expect(page.locator(".profile-heading, .mobile-profile-heading")).to_be_in_viewport()
    page.wait_for_function("document.querySelector('main').scrollTop === 0")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(cards).to_have_count(61)
    page.get_by_role("button", name="Toggle artist filters", exact=True).click()
    page.get_by_role("combobox", name="Search artists").fill("Artist 61")
    expect(cards).to_have_count(1)
    page.reload()
    expect(page.get_by_role("button", name="Toggle artist filters", exact=True)).to_have_attribute(
        "aria-expanded", "true"
    )
    expect(page.get_by_role("combobox", name="Search artists")).to_have_value("Artist 61")
    expect(cards).to_have_count(1)


def test_appearance_follows_system_and_preserves_choice(app_page):
    app_page.set_viewport_size({"width": 390, "height": 1000})
    app_page.emulate_media(color_scheme="light")
    data = mock_app(app_page)
    app_page.get_by_role("button", name="Settings", exact=True).click()
    app_page.get_by_role("button", name="Discovery", exact=True).click()
    expect(app_page.locator('[data-slot="button-group"]')).to_have_count(1)
    expect(
        app_page.locator('[data-setting="popularity_preference"] [role="combobox"]')
    ).to_be_visible()
    expect(app_page.get_by_role("slider")).to_have_count(0)
    expect(app_page.get_by_label("Fade over", exact=True)).to_have_count(0)
    expect(app_page.get_by_role("radiogroup", name="Track age")).to_have_count(0)
    expect(app_page.get_by_role("heading", name="Discovery", exact=True)).to_be_visible()
    expect(app_page.get_by_role("radiogroup")).to_have_count(1)
    expect(app_page.get_by_role("textbox")).to_have_count(0)
    expect(app_page.get_by_role("heading", name="Taste", exact=True)).to_have_count(0)
    headings = app_page.locator("#workspace h2")
    expect(headings).to_have_text(["Explore", "Popularity"])
    discovery_width = app_page.locator(".discovery-settings .setting-choices").first.bounding_box()[
        "width"
    ]
    app_page.get_by_role("button", name="Back to settings").click()
    app_page.get_by_role("button", name="Appearance", exact=True).click()
    appearance = app_page.get_by_role("radiogroup", name="Theme", exact=True)
    expect(appearance.get_by_role("radio", name="Dark", exact=True)).to_be_checked()
    expect(headings).to_have_text(["Theme", "Accent colour"])
    expect(app_page.get_by_role("radiogroup")).to_have_count(2)
    assert abs(appearance.bounding_box()["width"] - discovery_width) < 1
    highlights = app_page.get_by_role("radiogroup", name="Accent colour", exact=True)
    dynamic = highlights.get_by_role("radio").first
    expect(dynamic).to_have_accessible_name("Dynamic")
    expect(dynamic).to_be_checked()
    expect(appearance.locator('[data-mode="dark"] .preview-brand').first).to_have_css(
        "background-color", "rgb(163, 138, 239)"
    )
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
    dark_preview = appearance.get_by_role("radio", name="Dark", exact=True).locator(
        ".appearance-preview-pane"
    )
    light_preview = appearance.get_by_role("radio", name="Light", exact=True).locator(
        ".appearance-preview-pane"
    )
    expect(dark_preview).to_have_css("background-color", "rgb(8, 10, 14)")
    expect(light_preview).to_have_css("background-color", "rgb(181, 187, 194)")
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
    expect(app_page.locator('meta[name="theme-color"]')).to_have_attribute("content", "#c5cbd3")
    expect(app_page.locator("body")).to_have_css("background-color", "rgb(197, 203, 211)")
    expect(light_preview.locator(".preview-sidebar")).to_have_css(
        "background-color", "rgb(209, 215, 222)"
    )
    header = app_page.locator(".workspace-header > header")
    amber_wash = header.evaluate("el => getComputedStyle(el).backgroundImage")
    assert "linear-gradient" in amber_wash
    for colour, (_dark, light) in colours.items():
        expect(highlights.get_by_role("radio", name=colour, exact=True).locator("svg")).to_have_css(
            "color", light
        )
    expect(dark_preview).to_have_css("background-color", "rgb(8, 10, 14)")
    expect(light_preview).to_have_css("background-color", "rgb(181, 187, 194)")
    appearance.get_by_role("radio", name="System", exact=True).click()
    expect(appearance.get_by_role("radio", name="System", exact=True)).to_be_checked()
    app_page.emulate_media(color_scheme="dark")
    expect(app_page.locator("html")).to_have_class("dark")
    app_page.reload()
    expect(highlights.get_by_role("radio", name="Amber", exact=True)).to_be_checked()
    amber = highlights.get_by_role("radio", name="Amber", exact=True)
    amber.focus()
    amber.press("ArrowRight")
    expect(dynamic).to_be_focused()
    dynamic.press("Space")
    expect(dynamic).to_be_checked()
    expect(app_page.locator("html")).to_have_attribute("data-highlight", "dynamic")
    expect(appearance.get_by_role("radio", name="System", exact=True)).to_be_checked()
    app_page.emulate_media(color_scheme="light")
    expect(app_page.locator("html")).not_to_have_class("dark")
    assert header.evaluate("el => getComputedStyle(el).backgroundImage") != amber_wash
    expect(app_page.locator("#theme")).to_have_count(0)
    appearance.get_by_role("radio", name="Dark", exact=True).click()
    expect(appearance.get_by_role("radio", name="Dark", exact=True)).to_be_checked()
    expect(app_page.locator("html")).to_have_class("dark")
    assert not [call for call in data["calls"] if call[0] == "PATCH"]
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
