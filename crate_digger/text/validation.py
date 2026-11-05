"""Validate owner-entered display names without restricting scripts or punctuation."""

import unicodedata

_HIDDEN = frozenset(
    "\u061c\u200b\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2060\u2066\u2067\u2068\u2069\ufeff"
)


def display_name(value: object, *, limit: int, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text")
    if any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} or c in _HIDDEN for c in value):
        raise ValueError(f"{label} cannot contain control or hidden formatting characters")
    value = value.strip()
    if (
        not value
        or len(value) > limit
        or not any(c.isprintable() and not c.isspace() for c in value)
    ):
        raise ValueError(f"Enter {label.lower()} between 1 and {limit} characters")
    return value
