"""Collection-derived artist tags shared by library and prepared-dig reads."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from sqlite3 import Connection

from crate_digger.db.identity import TrackIdentity


def artist_genre_tags(
    conn: Connection,
    identity: TrackIdentity,
    credits: Mapping[int, Sequence[tuple[int, str]]],
    collections: Sequence[str],
) -> dict[int, list[str]]:
    """Count each owned recording once, using current copies in collection order."""
    order = [*collections, "legacy"]
    precedence = {name: index for index, name in enumerate(order)}
    genres: dict[int, str] = {}
    copies = conn.execute(
        "SELECT track_id, collection, genre FROM owned_copies ORDER BY track_id"
    ).fetchall()
    for copy in sorted(copies, key=lambda row: precedence.get(row["collection"], len(order))):
        if copy["collection"] not in precedence:
            continue
        # Merged track metadata can retain a cleared genre; current copies cannot.
        if genre := (copy["genre"] or "").strip():
            genres.setdefault(identity.representative[copy["track_id"]], genre)
    counts: dict[int, Counter[str]] = defaultdict(Counter)
    labels: dict[int, dict[str, str]] = defaultdict(dict)
    for track_id, genre in sorted(genres.items()):
        if track_id not in identity.owned:
            continue
        for person_id in {person for person, _ in credits.get(track_id, ())}:
            key = genre.casefold()
            counts[person_id][key] += 1
            labels[person_id].setdefault(key, genre)
    return {
        person: [labels[person][key] for key in sorted(values, key=lambda k: (-values[k], k))]
        for person, values in counts.items()
    }
