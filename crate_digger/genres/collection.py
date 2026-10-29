"""Trusted owner labels from current collection copies; never inferred assignments."""

from collections import defaultdict

from crate_digger.genres.models import key
from crate_digger.genres.resolver import Resolution


def labels(services, conn, identity):
    order = services.config.enabled_collections()
    copies = defaultdict(lambda: defaultdict(dict))
    for row in conn.execute(
        "SELECT track_id,collection,genre FROM owned_copies WHERE genre IS NOT NULL"
    ):
        name = row["genre"].strip()
        if row["collection"] not in order or not name:
            continue
        tid = identity.representative[row["track_id"]]
        copies[tid][row["collection"]].setdefault(key(name), name)
    result = {}
    for tid, sources in copies.items():
        source = next(name for name in order if name in sources)
        result[tid] = {"collection": source, "genres": list(sources[source].values())}
    return result


def admit(services):
    """Collection labels are owner confirmation, independent of provider admission thresholds."""
    from crate_digger.db.identity import TrackIdentity

    with services.db.connect() as conn:
        repo = services.db.genres
        identity = TrackIdentity.load(conn)
        names = {
            key(name): name
            for item in labels(services, conn, identity).values()
            for name in item["genres"]
        }
        for genre_key, name in sorted(names.items()):
            if genre_key == "unknown" or len(name) > 120:
                continue
            lookup = repo.lookup(conn)
            concept = lookup.get((genre_key, ""))
            if concept is not None and (
                repo.excluded(conn, concept)
                or conn.execute(
                    "SELECT 1 FROM genre_memberships WHERE concept_id=?", (concept,)
                ).fetchone()
                or conn.execute(
                    "SELECT name_key FROM genre_concepts WHERE id=?", (concept,)
                ).fetchone()[0]
                != genre_key
                or conn.execute(
                    "SELECT 1 FROM genre_history WHERE action='remove_group' AND json_extract(detail,'$.concept_id')=?",
                    (concept,),
                ).fetchone()
            ):
                continue
            # Retired buckets and deliberately removed groupings stay owner-controlled.
            if conn.execute(
                "SELECT 1 FROM genre_buckets WHERE name_key=?", (genre_key,)
            ).fetchone():
                continue
            if len(repo.vocabulary(conn)) >= 254:
                continue
            repo.bucket(conn, None, {"name": name}, origin="collection")


def resolve(item, lookup, memberships):
    if not item:
        return None
    buckets = {memberships.get(lookup.get((key(name), ""))) for name in item["genres"]}
    if len(buckets - {None}) > 1:
        raise ValueError("Equivalent recordings have conflicting collection genre labels")
    if None in buckets or not buckets:
        return None
    return Resolution(next(iter(buckets)), "collection", item)
