"""Interactions shared by the shadcn/Radix browser acceptance tests."""

import copy
import re
from functools import cache
from mimetypes import guess_type
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect

from crate_digger.interfaces.api.app import STATIC
from crate_digger.interfaces.api.auth import CSP

# Enforce the server's image policy on mocked pages too. Playwright's
# wait_for_function needs script evaluation, so only apply the image directive.
IMAGE_POLICY = next(rule for rule in CSP.split("; ") if rule.startswith("img-src "))


def resize_and_settle(page, width, height):
    page.set_viewport_size({"width": width, "height": height})
    # Let media queries and ResizeObserver callbacks update the DOM before measuring.
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )


def settle(locator):
    """Wait for finite animations to end and the element to hold still."""
    locator.evaluate("""async el => {
      let last = '';
      for (let stable = 0; stable < 5;) {
        await Promise.allSettled(document.getAnimations()
          .filter(a => a.effect?.getTiming().iterations !== Infinity).map(a => a.finished));
        await new Promise(requestAnimationFrame);
        const box = JSON.stringify(el.getBoundingClientRect());
        stable = box === last ? stable + 1 : 0;
        last = box;
      }
    }""")


def check_phone_navigation(page, *, downloads=False):
    """The bottom bar has three or four evenly spaced library destinations."""
    nav = page.get_by_role("navigation", name="Library")
    labels = ["Listen", "New Dig", "Artists"]
    if downloads:
        labels.append("Downloads")
    expect(nav.get_by_role("button")).to_have_count(len(labels))
    expect(nav.locator(".nav-label")).to_have_text(labels)
    assert nav.evaluate("""nav => {
        const buttons = [...nav.querySelectorAll('button')];
        const bar = nav.getBoundingClientRect();
        const width = bar.width / buttons.length;
        return buttons.every((button, index) => {
            const box = button.getBoundingClientRect();
            const centre = bar.left + (index + 0.5) * width;
            return box.width >= 44 && box.height >= 44 && box.left >= 0 && box.right <= innerWidth &&
                Math.abs(box.width - width) < 1 &&
                [...button.querySelectorAll('.nav-label, .nav-status, svg')].every(item => {
                    const r = item.getBoundingClientRect();
                    return r.left >= box.left && r.right <= box.right &&
                        r.top >= box.top && r.bottom <= box.bottom &&
                        (item.matches('.nav-status') || Math.abs(r.left + r.width / 2 - centre) < 1);
                });
        });
    }""")


def check_phone_brand(screen, *, centre=30, interactive=True):
    """Check the foreground page or sheet, even when its parent remains mounted."""
    mark = screen.locator(".mobile-brand-mark:visible")
    expect(mark).to_have_count(1)
    settle(mark)
    # A failed SVG reference still gives the parent a box.
    expect(mark.locator("use")).to_be_visible()
    settings = screen.get_by_role("button", name="Settings", exact=True)
    if interactive:
        expect(settings).to_be_enabled()
        expect(settings.locator(".mobile-brand-mark")).to_be_visible()
    else:
        expect(settings).to_have_count(0)
    metrics = mark.evaluate("""mark => {
        const scope = mark.closest('.workspace-header, [role=dialog], [data-player-page]') || document;
        const button = mark.closest('button');
        const box = mark.getBoundingClientRect();
        const hit = button?.getBoundingClientRect() || box;
        const overlaps = r => r.left < hit.right && r.right > hit.left
            && r.top < hit.bottom && r.bottom > hit.top;
        const blocked = [...scope.querySelectorAll('button, input, [role=tablist]')]
            .filter(el => el !== button && overlaps(el.getBoundingClientRect()));
        // Sheet titles span the header. Only the text should clear the logo.
        const range = document.createRange();
        for (const title of scope.querySelectorAll("h1, h2")) {
            const text = document.createTreeWalker(title, NodeFilter.SHOW_TEXT);
            while (text.nextNode()) {
                range.selectNodeContents(text.currentNode);
                if ([...range.getClientRects()].some(overlaps)) blocked.push(title);
            }
        }
        return {
            inset: innerWidth - box.right, centre: box.y + box.height / 2,
            size: [box.width, box.height],
            target: button && [hit.width, hit.height],
            inBounds: hit.top >= 0 && hit.right <= innerWidth,
            blocked: blocked.map(el => el.ariaLabel || el.textContent || el.tagName),
        };
    }""")
    assert metrics["size"] == [28, 28], metrics
    assert metrics["target"] == ([44, 44] if interactive else None), metrics
    assert metrics["inBounds"], metrics
    assert abs(metrics["inset"] - 16) < 1, metrics
    assert abs(metrics["centre"] - centre) < 1, metrics
    assert not metrics["blocked"], metrics


@cache
def web_assets(root: Path = STATIC) -> dict[str, bytes]:
    """Freeze one built bundle for this test process, including lazy-loaded chunks."""
    return {
        "/" + path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def fulfil_web_asset(route):
    path = urlsplit(route.request.url).path
    path = "/index.html" if path == "/" else path
    assets = web_assets()
    assert path in assets, path
    route.fulfill(
        body=assets[path],
        content_type=guess_type(path)[0] or "application/octet-stream",
        headers={"Content-Security-Policy": IMAGE_POLICY} if path == "/index.html" else {},
    )


def fulfil_web_response(route, response, *, status=None):
    """Keep API-backed pages on the frozen bundle while preserving real HTTP responses."""
    path = urlsplit(route.request.url).path
    if path.startswith("/assets/"):
        fulfil_web_asset(route)
        return
    body = (
        web_assets()["/index.html"]
        if path == "/" and response.status_code == 200
        else response.content
    )
    route.fulfill(
        status=response.status_code if status is None else status,
        body=body,
        headers={
            name: value
            for name, value in response.headers.items()
            if name.lower() not in {"content-length", "content-encoding", "set-cookie"}
        }
        | (
            {"set-cookie": "\n".join(response.headers.get_list("set-cookie"))}
            if response.headers.get_list("set-cookie")
            else {}
        ),
    )


class PreparedDigDouble:
    """Persistent pending dig HTTP double; all set data stays local to the browser test."""

    def __init__(self, page, people=None, record=None):
        self.people = people or [{"name": "Selector", "person_id": 1}]
        self.record = record
        self.rows = []
        self.pending_names = set()
        self.fail_feedback = False
        self.exists = True
        self.target_count = 1
        for person in self.people() if callable(self.people) else self.people:
            self.add(person)
        page.route("**/api/digs**", self.route)
        page.route(re.compile(r"/api/people/\d+\?"), self.profile)

    def profile(self, route):
        # Hovering or focusing an On Deck card prefetches its profile.
        pid = int(urlsplit(route.request.url).path.rsplit("/", 1)[-1])
        person = next((row for row in self.rows if row["person_id"] == pid), None)
        if not person:
            return route.fallback()
        empty = {"items": [], "total": 0}
        route.fulfill(
            json={
                "person_id": pid,
                "name": person["name"],
                "role": "dj",
                "collection": empty,
                "tracklists": empty,
                "recommendations": empty,
            }
        )

    def add(self, person):
        row = next(
            (r for r in self.rows if r["name"].casefold() == person["name"].casefold()), None
        )
        if row is None:
            row = {
                "person_id": person.get(
                    "person_id", max((r["person_id"] for r in self.rows), default=0) + 1
                ),
                "name": person["name"],
                "status": "ready",
                "sets": [
                    {
                        "title": f"{person['name']} @ Test Venue",
                        "url": f"https://example.test/{len(self.rows) + 1}",
                        "recorded_at": "2026-10-18",
                        "tracks": 12,
                    }
                ],
                "manual": False,
            }
            self.rows.append(row)
        row.update({k: v for k, v in person.items() if v is not None})
        row.update(included=True, removed=False, verdict=None)
        if person["name"] in self.pending_names:
            row.update(status="preparing", sets=[])
        return row

    def snapshot(self):
        if callable(self.people):
            for person in self.people():
                row = next((r for r in self.rows if r["person_id"] == person["person_id"]), None)
                if row:
                    row.update(person)
        active = [r for r in self.rows if r["included"] and not r["removed"]]
        return copy.deepcopy(
            {
                "source": "test",
                "sources": [{"name": "test", "label": "Test source"}],
                "exists": self.exists,
                "selectors": self.rows,
                "pending": any(r["status"] in {"queued", "preparing"} for r in active),
                "busy": any(r["status"] == "preparing" for r in active),
                "can_start": any(r["status"] == "ready" and r["sets"] for r in active),
                "set_count": len(
                    {s["url"] for r in active if r["status"] == "ready" for s in r["sets"]}
                ),
                "selector_count": sum(r["status"] == "ready" and bool(r["sets"]) for r in active),
                "target_count": self.target_count,
            }
        )

    def route(self, route):
        request = route.request
        path, method = urlsplit(request.url).path, request.method
        if self.record:
            self.record(method, path, request.post_data)
        status = 200
        if path == "/api/digs/selectors" and method == "POST":
            person = request.post_data_json
            self.add(person)["manual"] = True
            status = 202
        elif path.endswith("/review"):
            pid = int(path.split("/")[-2])
            row = next(r for r in self.rows if r["person_id"] == pid)
            verdict = request.post_data_json["verdict"]
            row.update(
                verdict=None if verdict == "clear" else verdict, included=verdict in {"clear", "up"}
            )
            status = 500 if self.fail_feedback else 200
        elif method == "DELETE":
            pid = int(path.rsplit("/", 1)[-1])
            next(r for r in self.rows if r["person_id"] == pid).update(included=False, removed=True)
        elif path == "/api/digs/prepare":
            status = 202
        route.fulfill(status=status, json=self.snapshot())


def choose(control, value):
    labels = {
        "": "Neutral",
        "favourite": "Favourite",
        "more": "More",
        "less": "Less",
        "block": "Block",
        "up": "Liked",
        "down": "Disliked",
        "dismiss": "Skipped",
    }
    control.click()
    control.page.get_by_role("option", name=labels.get(value, value), exact=True).click()


def open_grouping(page, *sections):
    """Open the combined settings tab and expand only the requested lists."""
    if page.viewport_size["width"] > 850:
        page.get_by_role("tab", name="Grouping", exact=True).click()
    elif "view=grouping" not in page.url:
        if "view=settings" not in page.url:
            page.get_by_role("button", name="Back to settings").click()
        page.get_by_role("button", name="Grouping", exact=True).click()
    for title in sections:
        trigger = page.get_by_role("button", name=title, exact=True)
        if trigger.get_attribute("aria-expanded") != "true":
            trigger.click()


def fulfil_disabled_download_stream(route):
    """A disabled acquisition feature closes after its initial queue snapshot."""
    route.fulfill(
        content_type="text/event-stream",
        body='event: snapshot\ndata: {"cursor":"fixture:0","jobs":[],"enabled":false}\n\n',
    )


def fulfil_owner_auth(route):
    """HTTP auth double only for UI tests whose entire backend is already mocked."""
    if urlsplit(route.request.url).path == "/api/auth/state":
        route.fulfill(
            json={
                "configured": True,
                "authenticated": True,
                "username": "owner",
                "csrf": "fixture-csrf",
            }
        )
        return True
    return False
