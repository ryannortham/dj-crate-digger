"""Match upload metadata without treating a label or a remixer as the original artist."""

import re
from urllib.parse import urlsplit

from crate_digger.models.tracklist import TrackRef
from crate_digger.providers.matching import best_match
from crate_digger.providers.provider import Candidate
from crate_digger.text.normalise import clean_token, safe_split_artists

PROMOTION = r"(?:free\s+(?:download|dl)|out\s+(?:now|[a-z]+\s+\d{1,2})|premiere)"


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


def upload_title(title: str) -> str:
    """Remove known advertising labels, preserving all recording/version labels."""
    title = re.sub(r"^\s*(?:premiere|exclusive)\s*:\s*", "", title, flags=re.I)
    title = re.sub(rf"[\[(*]\s*{PROMOTION}\s*[!\s]*[\])*]", " ", title, flags=re.I)
    title = re.sub(rf"\s+(?:[-|:]\s*)?{PROMOTION}[!\s]*$", "", title, flags=re.I)
    # Uploaders spell joint remix credits with either "and" or "&". Restrict this
    # equivalence to explicit version labels so ordinary song titles stay intact.
    title = re.sub(
        r"([\[(])([^\])]+\b(?:remix|edit|bootleg|rework|flip|refix)\b[^\])]*)([\])])",
        lambda m: m[1] + re.sub(r"\s+and\s+", " & ", m[2], flags=re.I) + m[3],
        title,
        flags=re.I,
    )
    return " ".join(title.split()).strip()


def upload_candidate(item: dict, track: TrackRef) -> Candidate | None:
    """Parse independent artist evidence from an upload; never copy target credits blindly."""
    external_id = str(item.get("id", ""))
    url = item.get("permalink_url")
    title = item.get("title")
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
    # Sets and podcasts can match searches through their descriptions/tracklists.
    duration = item.get("duration")
    if not isinstance(duration, (int, float)) or not 0 < duration <= 15 * 60 * 1000:
        return None
    if re.search(r"\b(?:dj mix|podcast|radio show|live set|mix series)\b", title, re.I):
        return None
    title = upload_title(title)
    user = item.get("user") or {}
    publisher = item.get("publisher_metadata") or {}
    if not isinstance(user, dict) or not isinstance(publisher, dict):
        raise ValueError("Malformed SoundCloud artist metadata")
    artists = []
    for value in (publisher.get("artist"), user.get("username")):
        if isinstance(value, str) and value.strip():
            artists.append(value)
    # On label accounts, the track title commonly supplies the recording artist.
    if " - " in title:
        credit, remainder = title.split(" - ", 1)
        credit = re.sub(r"\s+and\s+", " & ", credit, flags=re.I)
        # Only interpret the prefix as an artist when it corroborates a target credit.
        if any(clean_token(n) == clean_token(credit) for n in safe_split_artists(track.artist)):
            artists.append(credit)
            title = remainder
        else:
            result = best_match(
                [Candidate(external_id, url, remainder, [credit])], track.artist, track.title
            )
            if result and result[1] >= 85:
                artists.append(credit)
                title = remainder
    # A linked artist profile can corroborate a label upload with no artist in its title.
    description = item.get("description") or ""
    if not isinstance(description, str):
        raise ValueError("Malformed SoundCloud description")
    profiles = re.findall(r"https?://(?:www\.)?soundcloud\.com/([\w-]+)", description)
    matched_profiles = []
    for name in safe_split_artists(track.artist):
        key = clean_token(name).replace(" ", "")
        matching_profiles = [
            slug
            for slug in profiles
            if slug.replace("-", "").lower() in {key, key + "music", key + "official"}
        ]
        if matching_profiles:
            artists.append(name)
            matched_profiles.extend(matching_profiles)
    return Candidate(
        external_id,
        url,
        title,
        list(dict.fromkeys(artists)),
        artwork_url=artwork_url(item.get("artwork_url")),
        provenance={
            "method": "search",
            "upload_title": item["title"],
            "uploader": user.get("username", ""),
            "artist_profiles": " ".join(matched_profiles),
        },
    )
