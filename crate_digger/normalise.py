from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

ARTIST_SPLIT_RE = re.compile(
    r"\s+(?:feat\.?|ft\.?|featuring|with|vs\.?|x|pres\.?|presents)\s+|\s*&\s*|\s*,\s*", re.I
)
ARTIST_PRES_RE = re.compile(r"^(.*?)\s+pres\.?\s+(.*)$", re.I)
ARTIST_SPLIT_NO_JOINERS_RE = re.compile(r"\s*,\s*", re.I)
BRACKET_RE = re.compile(r"[\[(]([^\])]+)[\])]")
PUNCT_RE = re.compile(r"[^a-z0-9\s]")
SPACE_RE = re.compile(r"\s+")

THROWAWAY_TITLE_TERMS = {
    "original mix",
    "extended mix",
    "radio edit",
    "club mix",
    "clean",
    "dirty",
    "remaster",
    "remastered",
    "explicit",
}

SIGNAL_TERMS = {"remix", "vip", "bootleg", "edit", "dub", "rework", "mashup"}


_PRESERVED_DUOS: list[str] = []
_PRESERVED_DUOS_LOWER: list[str] = []

def set_preserved_duos(duos: list[str]) -> None:
    global _PRESERVED_DUOS, _PRESERVED_DUOS_LOWER
    _PRESERVED_DUOS = duos
    _PRESERVED_DUOS_LOWER = [d.lower() for d in duos]

def safe_split_artists(text: str, regex: re.Pattern | None = None) -> list[str]:
    if regex is None:
        regex = ARTIST_SPLIT_RE

    if not _PRESERVED_DUOS:
        return regex.split(text)

    text_lower = text.lower()
    placeholders = {}
    
    # Simple replacement strategy
    current_text = text
    for i, duo in enumerate(_PRESERVED_DUOS):
        duo_lower = _PRESERVED_DUOS_LOWER[i]
        
        # We need a case-insensitive replace that preserves original case when restoring?
        # For simplicity, we can restore to the canonical capitalized duo from the config
        # or we can use re.sub with a placeholder.
        
        # Find all occurrences of the duo
        idx = 0
        while True:
            idx = text_lower.find(duo_lower, idx)
            if idx == -1:
                break
                
            # Make a placeholder
            placeholder = f"__DUO_{len(placeholders)}__"
            # Get the exact original casing for this match
            original_case = current_text[idx:idx + len(duo)]
            placeholders[placeholder] = original_case
            
            current_text = current_text[:idx] + placeholder + current_text[idx + len(duo):]
            text_lower = text_lower[:idx] + placeholder.lower() + text_lower[idx + len(duo):]
            idx += len(placeholder)

    parts = regex.split(current_text)
    
    # Restore placeholders
    restored_parts = []
    for part in parts:
        restored = part
        for placeholder, original in placeholders.items():
            restored = restored.replace(placeholder, original)
        restored_parts.append(restored)
        
    return restored_parts

def ascii_fold(value: str) -> str:
    normalised = unicodedata.normalize("NFKD", value)
    return normalised.encode("ascii", "ignore").decode("ascii")


def clean_token(value: str) -> str:
    value = ascii_fold(value).lower()
    value = value.replace("’", "'")
    value = PUNCT_RE.sub(" ", value)
    return SPACE_RE.sub(" ", value).strip()


def split_artist_presentation(artist: str) -> tuple[str, str | None]:
    """Split 'Artist pres. Project' into (Artist, Project). Returns (original, None) if no match."""
    match = ARTIST_PRES_RE.match(artist.strip())
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return artist, None


def normalise_artist(artist: str, split_on_joiners: bool = True) -> str:
    splitter = ARTIST_SPLIT_RE if split_on_joiners else ARTIST_SPLIT_NO_JOINERS_RE
    parts = [clean_token(part) for part in safe_split_artists(artist, splitter) if clean_token(part)]
    unique = sorted(set(parts))
    return " ".join(unique)


def _keep_bracket_content(content: str) -> str:
    cleaned = clean_token(content)
    if cleaned in THROWAWAY_TITLE_TERMS:
        return ""
    if any(term in cleaned.split() or term in cleaned for term in SIGNAL_TERMS):
        return f" {cleaned}"
    return ""


def normalise_title(title: str) -> str:
    title = BRACKET_RE.sub(lambda match: _keep_bracket_content(match.group(1)), title)
    cleaned = clean_token(title)
    words = cleaned.split()
    for term in THROWAWAY_TITLE_TERMS:
        term_words = term.split()
        if len(words) >= len(term_words) and words[-len(term_words) :] == term_words:
            words = words[: -len(term_words)]
    return " ".join(words).strip()


def canonical_key(
    artist: str, title: str, split_artist_joiners: bool = True
) -> tuple[str, str, str]:
    canonical_artist = normalise_artist(artist, split_on_joiners=split_artist_joiners)
    canonical_title = normalise_title(title)
    return canonical_artist, canonical_title, f"{canonical_artist}:{canonical_title}"


def fuzzy_match(left: str, right: str, threshold: int = 92) -> bool:
    return fuzz.token_set_ratio(left, right) >= threshold
