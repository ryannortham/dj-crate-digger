"""Bounded v2 genre relationships for an already verified Tidal recording."""

from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

import httpx

from crate_digger.genres.models import GenreTerm
from crate_digger.providers.provider import LookupBudget

BASE = "https://openapi.tidal.com/v2/"


def track_genres(provider, external_id: str, budget: LookupBudget) -> list[GenreTerm]:
    if not external_id.isascii() or not external_id.isdigit() or int(external_id) <= 0:
        raise ValueError("Invalid provider recording identity")
    session = provider.session(budget=budget)
    path = f"tracks/{external_id}/relationships/genres"
    url, visited, result = BASE + path, set(), {}
    params = {"countryCode": session.country_code, "include": "genres"}
    with httpx.Client(
        timeout=15,
        transport=provider.transport,
        follow_redirects=False,
        headers={"Accept": "application/vnd.api+json"},
    ) as client:
        while url:
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or parsed.netloc != "openapi.tidal.com"
                or parsed.path != "/v2/" + path
                or url in visited
            ):
                raise ValueError("Invalid provider genre pagination")
            visited.add(url)
            response = _get(client, url, params, session, budget)
            body = response.json()
            ids = {str(row["id"]) for row in body["data"] if row.get("type") == "genres"}
            for row in body.get("included", []):
                if row.get("type") == "genres" and str(row.get("id")) in ids:
                    name = row.get("attributes", {}).get("genreName")
                    if not isinstance(name, str) or not name.strip():
                        raise ValueError("Incomplete provider genre name")
                    result[str(row["id"])] = GenreTerm(name.strip(), str(row["id"]))
            if ids - set(result):
                raise ValueError("Provider omitted related genre details")
            next_page = body.get("links", {}).get("next")
            next_page = next_page.get("href") if isinstance(next_page, dict) else next_page
            url = urljoin(url, next_page) if next_page else ""
            params = None
    return list(result.values())


def _get(client, url, params, session, budget):
    for attempt in range(2):
        budget.take()
        response = client.get(
            url,
            params=params,
            headers={"Authorization": f"{session.token_type} {session.access_token}"},
        )
        if response.status_code == 401 and attempt == 0 and session.refresh_token:
            budget.take()
            if session.token_refresh(session.refresh_token):
                continue
        response.raise_for_status()
        return response
    raise RuntimeError("Provider session could not be refreshed")


@contextmanager
def budgeted_auth(session, budget):
    """Count the SDK's actual authentication/session HTTP attempts, including retries."""
    if budget is None:
        yield
        return
    original = session.request_session.send

    def send(*args, **kwargs):
        budget.take()
        return original(*args, **kwargs)

    session.request_session.send = send
    try:
        yield
    finally:
        session.request_session.send = original
