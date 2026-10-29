"""Validate upload references and assemble structured metadata for matching."""

from urllib.parse import urlsplit

from crate_digger.genres.models import GenreTerm
from crate_digger.providers.provider import Candidate


def artwork_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme == "https"
            and parsed.hostname in {"i1.sndcdn.com", "i2.sndcdn.com"}
            and not parsed.username
            and not parsed.password
            and not parsed.port
            and parsed.path.startswith("/artworks-")
            and parsed.path.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
        ):
            return value
    except ValueError:
        pass
    return None


def upload_candidate(item: dict, parser, budget=None) -> Candidate | None:
    external_id = str(item.get("id", ""))
    url, title, duration = item.get("permalink_url"), item.get("title"), item.get("duration")
    if not external_id.isascii() or not external_id.isdigit() or int(external_id) <= 0:
        return None
    if not isinstance(url, str) or not isinstance(title, str) or not title.strip():
        return None
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "soundcloud.com"
            or parsed.username
            or parsed.password
            or parsed.port
            or len(parsed.path.strip("/").split("/")) != 2
        ):
            return None
    except ValueError:
        return None
    if (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not 0 < duration <= 900000
    ):
        return None
    user, publisher = item.get("user") or {}, item.get("publisher_metadata") or {}
    description = item.get("description") or ""
    if (
        not isinstance(user, dict)
        or not isinstance(publisher, dict)
        or not isinstance(description, str)
    ):
        raise ValueError("Malformed SoundCloud artist metadata")
    metadata = {
        "title": title,
        "publisher_artist": publisher.get("artist"),
        "uploader": user.get("username"),
        "description": description,
        "duration_ms": duration,
    }
    result = parser.parse(metadata, budget)
    if not result.is_single_track or not result.base_title:
        return None
    return Candidate(
        external_id,
        url,
        result.title(),
        result.artist_candidates,
        artwork_url=artwork_url(item.get("artwork_url")),
        genres=[GenreTerm(item["genre"].strip())]
        if isinstance(item.get("genre"), str) and item["genre"].strip()
        else [],
        provenance={
            "method": "search",
            "upload_title": title,
            "uploader": user.get("username", ""),
            "parser_model": parser.config.model,
        },
    )
