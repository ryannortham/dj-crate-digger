"""Read-only dig presentation and explicit catalogue searches."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import TYPE_CHECKING

from crate_digger.app import affinities
from crate_digger.app.reads import LibraryReads, page
from crate_digger.db import searches
from crate_digger.db.names import aliases, rules
from crate_digger.db.tracks import parse_credits
from crate_digger.discovery.search_plan import cooldown_hours
from crate_digger.providers.provider import PersonSearch, Provider
from crate_digger.ranking.corpus import Corpus
from crate_digger.text.normalise import clean_token
from crate_digger.text.timeutil import parse

if TYPE_CHECKING:
    from crate_digger.app.services import Services


def _corpus(services: Services, conn: sqlite3.Connection, providers: dict[str, Provider]) -> Corpus:
    return Corpus(
        conn,
        services.db.settings.taste(conn),
        providers={name: provider.label for name, provider in providers.items()},
    )


def person(corpus: Corpus, providers: dict[str, Provider], person_id: int) -> dict:
    result = corpus.person(person_id)
    for image in result["artwork"]:
        provider = providers.get(image["provider"])
        if isinstance(provider, PersonSearch):
            image["profile_url"] = provider.person_url(image["external_id"])
            image["provider_label"] = provider.label
    return result


def decorate_plan(services: Services, result: dict) -> dict:
    providers = {p.name: p for p in services.providers()}
    with services.db.read() as conn:
        corpus = _corpus(services, conn, providers)
        for source in result["sources"].values():
            for row in source.get("plan", []) + source.get("waiting", []):
                pid = row.get("person_id")
                if pid in corpus.people:
                    row.update(person(corpus, providers, pid))
    return result


def search(services: Services, query: str, limit: int, catalogue: bool = True) -> dict:
    """Return stored matches by selector trust, followed by distinct catalogue suggestions."""
    query = query.strip()
    query_key = clean_token(query)
    if not query_key or len(query) > 200:
        raise ValueError("Enter a name between 1 and 200 characters")
    page([], limit, 0)
    providers = {p.name: p for p in services.providers()}
    with services.db.read() as conn:
        corpus = _corpus(services, conn, providers)
        name_aliases = aliases(conn)
        matching = {clean_token(v) for k, v in name_aliases.items() if query_key in k}
        split_parts = {
            clean_token(part)
            for rule in rules(conn)
            for name in [rule["name"], *rule["variants"]]
            for part, _ in parse_credits(name, "")
            if clean_token(part) != clean_token(name)
        }
        active_people = {
            r[0]
            for r in conn.execute(
                "SELECT person_id FROM track_credits UNION SELECT person_id FROM tracklist_curators "
                "UNION SELECT person_id FROM collection_credits UNION SELECT person_id FROM person_prefs "
                "UNION SELECT person_id FROM artist_adjustments UNION SELECT person_id FROM dig_selectors "
                "UNION SELECT person_id FROM artist_profiles"
            )
        }
        identities = {
            (row["provider"], row["external_id"])
            for row in conn.execute(
                "SELECT provider, external_id FROM person_artwork WHERE external_id IS NOT NULL"
            )
        }
        rows = [
            person(corpus, providers, pid)
            for pid, name in corpus.people.items()
            if (pid in active_people or clean_token(name) not in split_parts)
            and clean_token(name) not in name_aliases
            and (query_key in clean_token(name) or clean_token(name) in matching)
        ]
        if rows:
            values = affinities.evidence(conn, corpus, display=True)
            for row in rows:
                detail = affinities.detail(values, row["person_id"], row["name"])
                row["selector_trust"] = detail.get("display_roles", detail["roles"])["selector"][
                    "value"
                ]
    rows.sort(
        key=lambda p: (
            -p["selector_trust"],
            clean_token(p["name"]) != query_key,
            p["name"].casefold(),
        )
    )
    stored_names = {clean_token(row["name"]) for row in rows}
    rows = rows[:limit]
    if not catalogue:
        return {"items": rows, "errors": []}
    errors = []
    suggestions = []
    for provider in providers.values():
        if not isinstance(provider, PersonSearch):
            continue
        try:
            # Leave room to discard related artists before applying the display limit.
            candidates = provider.search_people(query, 20)
        except Exception:
            errors.append(
                {"provider": provider.name, "message": f"{provider.label} search is unavailable."}
            )
            continue
        for candidate in candidates:
            # Catalogue search can include related artists, not just name matches.
            candidate_key = clean_token(candidate.name)
            if candidate_key in name_aliases:
                continue
            if query_key not in candidate_key:
                continue
            identity = (provider.name, candidate.external_id)
            # Suggestions never replace a stored person's profile metadata.
            if identity in identities or candidate_key in stored_names:
                continue
            suggestions.append(
                {
                    "name": candidate.name,
                    "provider": provider.name,
                    "provider_label": provider.label,
                    "external_id": candidate.external_id,
                    "profile_url": candidate.profile_url,
                    "artwork": [
                        {
                            "provider": provider.name,
                            "external_id": candidate.external_id,
                            "url": candidate.artwork_url,
                            "profile_url": candidate.profile_url,
                        }
                    ],
                }
            )
            identities.add(identity)

    def match_order(candidate: dict) -> tuple[bool, bool, int]:
        name = clean_token(candidate["name"])
        # Provider result order breaks ties between equally close names.
        return name != query_key, not name.startswith(query_key), len(name)

    suggestions.sort(key=match_order)
    return {"items": (rows + suggestions[:3])[:limit], "errors": errors}


def history(
    services: Services,
    source: str | None,
    search: str,
    limit: int,
    offset: int,
    *,
    artists=None,
    genres=None,
    contains=None,
) -> dict:
    page([], limit, offset)
    sources = {s.name for s in services.tracklist_sources(source)}
    providers = {p.name: p for p in services.providers()}
    with services.db.read() as conn:
        corpus = _corpus(services, conn, providers)
        checks = [
            row
            for row in searches.completed(conn, corpus.people)
            if row["source"] in sources
            and search.casefold() in corpus.people[row["person_id"]].casefold()
        ]
        if artists or genres or contains:
            reads = LibraryReads(services, people=True)
            rows = reads.filter_people(
                [
                    {
                        "person_id": row["person_id"],
                        "name": corpus.people[row["person_id"]],
                        "genre_tags": reads.genre_tags.get(row["person_id"], []),
                    }
                    for row in checks
                ],
                artists=artists,
                genres=genres,
                contains=contains,
            )
            eligible = {row["person_id"] for row in rows}
            checks = [row for row in checks if row["person_id"] in eligible]
        result = page(checks, limit, offset)
        completed = searches.completed_details(
            conn, result["items"], corpus.people, corpus.identity
        )
        current = {
            (row["person_id"], row["source"]): dict(row)
            for row in conn.execute("SELECT * FROM search_target_checks")
        }
        skipped = {
            (row["source"], row["person_id"]): parse(row["until"])
            for row in conn.execute("SELECT * FROM selector_cooldowns")
        }
        items = []
        for row in completed:
            latest = current.get((row["person_id"], row["source"]), row)
            checked_at = parse(latest["checked_at"])
            if checked_at is None:
                continue
            due = checked_at + timedelta(
                hours=cooldown_hours(services.config.fetch, latest["outcome"])
            )
            skip_until = skipped.get((row["source"], row["person_id"]))
            if skip_until and skip_until > due:
                due = skip_until
            items.append(
                person(corpus, providers, row["person_id"])
                | {
                    "source": row["source"],
                    "checked_at": row["checked_at"],
                    "completed_at": row["completed_at"],
                    "waiting_until": due.isoformat(),
                    "outcome": row["outcome"],
                    "sets": row["sets"],
                    "set_count": row["set_count"],
                    "recommendations": _history_tracks(
                        corpus, row["recommendations"], row["model_fits"]
                    ),
                }
            )
        return result | {"items": items}


def _history_tracks(
    corpus: Corpus, ids: list[int] | None, model_fits: dict[int, float | None]
) -> list[dict] | None:
    if ids is None:
        return None
    unique = dict.fromkeys(corpus.identity.representative[t] for t in ids)
    return [
        {
            "track_id": track_id,
            "title": corpus.tracks[track_id]["title"],
            "artist": corpus.tracks[track_id]["artist"],
            "model_fit": model_fits.get(track_id),
            "verdict": corpus.reviews.get(track_id),
            "links": corpus.links(track_id),
        }
        for track_id in sorted(
            unique, key=lambda tid: (model_fits.get(tid) is None, -(model_fits.get(tid) or 0.0))
        )
    ]
