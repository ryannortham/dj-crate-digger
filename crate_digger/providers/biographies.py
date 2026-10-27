"""Cache biographies for verified provider identities within the enrichment budget."""

from datetime import UTC, datetime, timedelta

from crate_digger.providers.lookups import lookups
from crate_digger.providers.provider import BiographyProvider, LookupDeferred
from crate_digger.text.timeutil import now, parse


def due(old, external_id, config, force=False):
    if not old or old["external_id"] != external_id or force:
        return True
    checked = parse(old["checked_at"])
    wait = (
        timedelta(hours=config.error_cooldown_hours)
        if old["outcome"] == "failed"
        else timedelta(days=30)
    )
    return not checked or checked + wait <= datetime.now(UTC)


def primary_providers(providers):
    return {
        p.name for p in providers if isinstance(p, BiographyProvider) and not p.biography_fallback
    }


def pending(db, provider, person_ids, force=False, *, providers=()):
    if not isinstance(provider, BiographyProvider):
        return {}
    with db.read() as conn:
        stored = {
            r["person_id"]: dict(r)
            for r in conn.execute(
                "SELECT * FROM person_biographies WHERE provider=?", (provider.name,)
            )
        }
        identities = {
            r["person_id"]: r["external_id"]
            for r in conn.execute(
                "SELECT person_id, external_id FROM person_artwork "
                "WHERE provider=? AND external_id IS NOT NULL",
                (provider.name,),
            )
        }
        primary = primary_providers(providers)
        covered = (
            {
                row["person_id"]
                for row in conn.execute(
                    "SELECT b.person_id, b.provider FROM person_biographies b "
                    "JOIN person_artwork a ON a.person_id=b.person_id AND a.provider=b.provider "
                    "AND a.external_id=b.external_id WHERE b.text IS NOT NULL AND b.text != ''"
                )
                if row["provider"] in primary
            }
            if provider.biography_fallback
            else set()
        )
    return {
        pid: identities[pid]
        for pid in dict.fromkeys(person_ids)
        if pid in identities
        and pid not in covered
        and due(stored.get(pid), identities[pid], provider.config, force)
    }


def enrich(db, provider, person_ids, budget, force=False, *, providers=()):
    counts = dict(matched=0, missed=0, failed=0, deferred=0)
    identities = pending(db, provider, person_ids, force, providers=providers)
    for pid, result in lookups(
        provider, identities, lambda pid: provider.person_biography(identities[pid], budget)
    ):
        biography, error = None, None
        try:
            biography = result.result()
            outcome = "matched" if biography and biography.text else "missed"
        except LookupDeferred:
            counts["deferred"] += 1
            continue
        except Exception as exc:
            outcome, error = "failed", f"{type(exc).__name__}: {exc}"
        counts[outcome] += 1
        with db.connect() as conn:
            conn.execute(
                """INSERT INTO person_biographies
                (person_id, provider, external_id, text, source, outcome, error, checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(person_id, provider) DO UPDATE SET
                text=CASE WHEN excluded.outcome='failed'
                    AND person_biographies.external_id=excluded.external_id
                    THEN person_biographies.text ELSE excluded.text END,
                source=CASE WHEN excluded.outcome='failed'
                    AND person_biographies.external_id=excluded.external_id
                    THEN person_biographies.source ELSE excluded.source END,
                external_id=excluded.external_id, outcome=excluded.outcome,
                error=excluded.error, checked_at=excluded.checked_at""",
                (
                    pid,
                    provider.name,
                    identities[pid],
                    biography.text if biography else None,
                    biography.source if biography else None,
                    outcome,
                    error,
                    now(),
                ),
            )
    return counts


def decorate(db, person, *, providers=()):
    """Attach saved text only to this profile's currently verified provider identities."""
    with db.read() as conn:
        stored = {
            (r["provider"], r["external_id"]): r
            for r in conn.execute(
                "SELECT * FROM person_biographies WHERE person_id=? AND text IS NOT NULL",
                (person["person_id"],),
            )
        }
    primary = primary_providers(providers)
    has_primary = any(
        image["provider"] in primary
        and (image["provider"], image["external_id"]) in stored
        and stored[image["provider"], image["external_id"]]["text"]
        for image in person["artwork"]
    )
    fallback = {
        p.name for p in providers if isinstance(p, BiographyProvider) and p.biography_fallback
    }
    for image in person["artwork"]:
        if has_primary and image["provider"] in fallback:
            continue
        if row := stored.get((image["provider"], image["external_id"])):
            image.update(biography=row["text"], biography_source=row["source"])
    return person
