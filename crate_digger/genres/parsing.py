"""Separate category alternatives while preserving compound musical names and raw labels."""

import re

from crate_digger.genres.models import key

SEPARATOR = re.compile(r"\s*(?:[/,;|+&]|\band\b)\s*", re.IGNORECASE)
COMPOUND = re.compile(
    r"\b(?:drum\s*(?:&|and)\s*bass|rhythm\s*(?:&|and)\s*blues|"
    r"rock\s*(?:&|and)\s*roll|[rd]\s*&\s*b)\b",
    re.IGNORECASE,
)


def _split(label, protected_names=()):
    protected = [m.span() for m in COMPOUND.finditer(label)]
    protected.extend(
        match.span()
        for name in protected_names
        for match in re.finditer(re.escape(name), label, re.IGNORECASE)
    )
    parts, start = [], 0
    for match in SEPARATOR.finditer(label):
        prefix = label[: match.start()]
        if prefix.count("(") > prefix.count(")") or any(
            left <= match.start() < right for left, right in protected
        ):
            continue
        part = label[start : match.start()].strip()
        if part:
            parts.append(part)
        start = match.end()
    tail = label[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def parse_label(label: str, protected_names=()) -> dict:
    """Parsed names are alternatives from one provider, never additional provider votes."""
    label = label.strip()
    if key(label) in {key(name) for name in protected_names}:
        return {"genres": [label]}
    genres, qualifiers = [], []
    for part in _split(label, protected_names):
        parenthetical = re.fullmatch(r"(.+?)\s*\(([^()]*)\)", part)
        if parenthetical:
            part = parenthetical[1].strip()
            qualifiers.extend(_split(parenthetical[2]))
        genres.append(part)
    result = {"genres": list(dict.fromkeys(genres))}
    if qualifiers:
        result["qualifiers"] = list(dict.fromkeys(qualifiers))
    return result


def model_terms(terms, protected_names=(), mappings=None):
    mappings = mappings or {}
    result = []
    for term in terms:
        parsed = parse_label(term["name"], protected_names)
        whole = mappings.get(key(term["name"]))
        names = [whole] if whole else [mappings.get(key(name), name) for name in parsed["genres"]]
        result.append({**term, **parsed, "genres": list(dict.fromkeys(names))})
    return result
