"""Identity of set pages; retain unknown query parameters conservatively."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
        and k.lower() not in {"utm", "fbclid", "gclid", "tracking"}
    ]
    host = parts.netloc.lower()
    if host == "1001tracklists.com":
        host = "www.1001tracklists.com"
    return urlunsplit((parts.scheme.lower(), host, parts.path.rstrip("/"), urlencode(query), ""))
