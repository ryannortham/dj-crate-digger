"""Read-only stored-data checks. No migrations, provider lookups or judging."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from typing import Any
from urllib.parse import urlsplit

from crate_digger.db.identity import TrackIdentity
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.outcomes import metrics
from crate_digger.db.repair import repair
from crate_digger.db.runs import KEPT_EVENT_RUNS, KEPT_EVENTS
from crate_digger.providers.matching import best_match, version_credits_match
from crate_digger.providers.provider import Candidate, ProviderConfig


def inspect(services) -> dict:
    db = services.db
    report: dict[str, Any] = {
        "status": "ok",
        "schema": None,
        "expected_schema": len(MIGRATIONS),
        "checks": [],
    }

    def check(name, status, details):
        report["checks"].append({"name": name, "status": status, "details": details})
        if status in {"issues", "unavailable"}:
            report["status"] = "issues"

    try:
        # mode=ro refuses missing files; bypass Database.connect's mkdir/commit/migrations.
        conn = sqlite3.connect(db.path.resolve().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("BEGIN")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            report["schema"] = version
            if version != len(MIGRATIONS):
                report["status"] = "incompatible"
                check(
                    "schema",
                    "incompatible",
                    {"message": "Schema is incompatible; no migrations or deeper checks were run."},
                )
                return report
            check("schema", "ok", {"version": version})
            integrity = [r[0] for r in conn.execute("PRAGMA integrity_check")]
            check("integrity", "ok" if integrity == ["ok"] else "issues", integrity)
            foreign_keys = [dict(r) for r in conn.execute("PRAGMA foreign_key_check")]
            check("foreign_keys", "issues" if foreign_keys else "ok", foreign_keys)
            mismatches = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, owned, EXISTS(SELECT 1 FROM owned_copies o WHERE o.track_id = tracks.id) AS has_copy "
                    "FROM tracks WHERE owned != EXISTS(SELECT 1 FROM owned_copies o WHERE o.track_id = tracks.id)"
                )
            ]
            disabled = [
                r[0]
                for r in conn.execute("SELECT DISTINCT collection FROM owned_copies")
                if r[0] not in [*services.config.enabled_collections(), "legacy"]
            ]
            check(
                "owned_copies",
                "issues" if mismatches else "ok",
                {"mismatches": mismatches, "copies_from_disabled_collections": disabled},
            )
            identity = TrackIdentity.load(conn)
            check(
                "recording_identity",
                "issues" if identity.ambiguous else "ok",
                {
                    "equivalent_groups": [ids for ids in identity.groups.values() if len(ids) > 1],
                    "ambiguous_groups": identity.ambiguous,
                    "note": "Equivalent IDs are retained intentionally and are not duplicate queue entries.",
                },
            )
            # The same preview used by identity repair; its apply branch is never entered.
            if foreign_keys:
                check(
                    "credits_and_sources",
                    "unavailable",
                    {
                        "message": "Resolve orphaned references before the shared identity preview can run."
                    },
                )
            else:
                try:
                    preview = repair(conn, db)
                    details = {
                        k: preview[k]
                        for k in (
                            "key_changes",
                            "credit_changes",
                            "observation_collisions",
                            "equivalent_tracklists",
                            "tracklist_conflicts",
                            "review_conflicts",
                            "link_conflicts",
                            "preference_conflicts",
                        )
                    }
                    problems = any(v for k, v in details.items() if k != "equivalent_tracklists")
                    check("credits_and_sources", "issues" if problems else "ok", details)
                except (ValueError, KeyError, TypeError) as error:
                    check("credits_and_sources", "unavailable", {"error": str(error)})
            links, counts = _links(conn, identity, services)
            check(
                "link_evidence",
                "issues" if links else "ok",
                {
                    "findings": links,
                    **counts,
                    "scope": "Stored evidence only; no live provider verification.",
                },
            )
            from crate_digger.db.affinities import all_adjustments
            from crate_digger.ranking import artists

            artist_evidence = artists.profile(artists.load(conn), all_adjustments(conn))
            check(
                "artist_taste",
                "ok",
                {
                    "active": db.settings.taste(conn).taste_model == "artist",
                    "version": artists.VERSION,
                    "coverage": artist_evidence["coverage"],
                    "adjustments": len(all_adjustments(conn)),
                    "policy": "Frozen votes plus manual adjustments; exact-input answers only.",
                },
            )
            fits = set()
            answers = nulls = 0
            for row in conn.execute("SELECT track_id, question, value FROM judgements"):
                answers += 1
                nulls += row["value"] is None
                if (
                    row["question"] == "fit"
                    and row["value"] is not None
                    and row["track_id"] in identity.representative
                ):
                    fits.add(identity.representative[row["track_id"]])
            check(
                "cache_coverage",
                "ok",
                {
                    "logical_tracks": len(identity.groups),
                    "with_stored_fit": len(fits),
                    "without_stored_fit": len(identity.groups) - len(fits),
                    "answers": answers,
                    "null_answers": nulls,
                    "scope": "Stored answers only; exact-current-input validity is not assessed.",
                },
            )
            check("outcomes", "ok", metrics(conn))
            event_count = conn.execute("SELECT COUNT(*) FROM run_events").fetchone()[0]
            check(
                "run_events",
                "ok",
                {
                    "stored_events": event_count,
                    "max_events_per_run": KEPT_EVENTS,
                    "recent_runs_with_events": KEPT_EVENT_RUNS,
                    "pruning": "Only while starting a run or writing an event; run summaries are kept.",
                },
            )
        finally:
            conn.close()
    except (sqlite3.DatabaseError, OSError) as error:
        report["status"] = "unavailable"
        check("database", "unavailable", {"error": str(error)})
        report["status"] = "unavailable"
    return db.runs.redactor.clean(report)


def _links(conn, identity, services):
    duos = services.db.tracks.preserved(conn)
    findings = []
    counts = dict(matched=0, misses=0, unverified=0)
    linked = defaultdict(set)
    for row in conn.execute("SELECT * FROM track_links"):
        if row["external_id"] is None:
            counts["misses"] += 1
            continue
        counts["matched"] += 1
        issue = None
        try:
            url = urlsplit(row["url"] or "")
            safe = (
                url.scheme == "https"
                and bool(url.hostname)
                and not url.username
                and not url.password
            )
        except ValueError:
            safe = False
        if not safe:
            issue = "unsafe_or_missing_url"
        elif not row["evidence"]:
            counts["unverified"] += 1
            issue = "missing_evidence"
        else:
            issue = _link_evidence_issue(row, identity, services, duos)
        if issue:
            findings.append(
                {"track_id": row["track_id"], "provider": row["provider"], "issue": issue}
            )
        if row["track_id"] in identity.representative:
            linked[(identity.representative[row["track_id"]], row["provider"])].add(
                row["external_id"]
            )
    for (track, provider), ids in linked.items():
        if len(ids) > 1:
            findings.append(
                {"track_id": track, "provider": provider, "issue": "conflicting_equivalent_links"}
            )
    return findings, counts


def _link_evidence_issue(row, identity, services, duos):
    issue = None
    try:
        evidence = json.loads(row["evidence"])
        candidate = Candidate(**evidence["candidate"])
        if evidence["method"] not in {"search", "reference"}:
            raise ValueError("Unknown verification method")
        track = identity.tracks[row["track_id"]]
        config = services.config.providers.get(row["provider"])
        threshold = config.match_threshold if config else ProviderConfig().match_threshold
        matched = best_match(
            [candidate],
            track["artist"],
            track["title"],
            duos,
        )
        if candidate.external_id != row["external_id"] or candidate.url != row["url"]:
            issue = "candidate_link_mismatch"
        elif evidence["method"] == "search" and (matched is None or matched[1] < threshold):
            issue = "recording_mismatch"
        elif evidence["method"] == "reference":
            full_title = f"{candidate.title} - {candidate.version}".strip(" -")
            if not version_credits_match(track["title"], full_title):
                issue = "recording_mismatch"
    except (ValueError, TypeError, KeyError):
        issue = "malformed_evidence"
    return issue
