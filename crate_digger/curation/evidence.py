from __future__ import annotations

import hashlib
import json
from typing import Any

EVIDENCE_SCHEMA_VERSION = "candidate-evidence-packet-v1"
SCORER_CONTRACT_VERSION = "evidence-grounded-scorer-v1"
SCORER_POLICY_VERSION = "evidence_grounded_scorer_v1"
SCORER_PROMPT_VERSION = "2026-07-evidence-grounded-scorer-v1"


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def availability(value: object, reason: str) -> dict[str, object]:
    present = value is not None and value != "" and value != []
    return {
        "status": "present" if present else "unavailable",
        "reason": None if present else reason,
    }


def circulation_interpretation(distinct_sets: int) -> dict[str, object]:
    if distinct_sets >= 8:
        label = "potential_overexposure"
        instruction = (
            "Potential overexposure evidence. This is not automatic proof of "
            "commerciality or a reason to reject."
        )
    elif distinct_sets >= 4:
        label = "strong_circulation"
        instruction = "Strong circulation evidence; independent repetition is positive."
    elif distinct_sets >= 2:
        label = "positive_corroboration"
        instruction = "Positive corroboration from multiple source sets."
    else:
        label = "initial_discovery"
        instruction = "Initial discovery; a one-set candidate is never overexposed."
    return {
        "version": "circulation-interpretation-v2",
        "label": label,
        "instruction": instruction,
        "overexposure_applicable": distinct_sets >= 8,
    }


def build_candidate_evidence_packet(
    *,
    row: dict[str, Any],
    signal: dict[str, Any],
    role_evidence: dict[str, Any],
    taste_intent: dict[str, Any],
    taste_intent_hash: str,
    prior_display_count: int,
    model_id: str,
) -> dict[str, Any]:
    """Create complete candidate-specific evidence without assigning a score."""
    candidate_id = int(row["id"])
    circulation = dict(signal["circulation"])
    source_sets = [
        {
            **source_set,
            "title_availability": availability(
                source_set.get("title"), "No source-set title metadata."
            ),
        }
        for source_set in circulation.pop("source_sets", [])
    ]
    source_families = list(circulation.pop("source_families", []))
    interpretation = circulation_interpretation(int(circulation["distinct_sets"]))
    exposure_preference = taste_intent["exposure_preference"]
    interpretation["exposure_preference_application"] = {
        "applicable": bool(interpretation["overexposure_applicable"]),
        "instruction": (
            exposure_preference["instruction"]
            if interpretation["overexposure_applicable"]
            else (
                "Exposure preference is not applicable to this candidate; "
                "independent circulation remains positive evidence."
            )
        ),
    }
    producers = list(role_evidence.get("producers", []))
    selectors = list(role_evidence.get("selectors", []))

    featured_artists = sorted(
        {
            str(producer["name"])
            for producer in producers
            if "featured" in producer.get("candidate_credit_roles", [])
        },
        key=str.casefold,
    )
    remix_edit_credits = [
        {
            "entity_id": producer["entity_id"],
            "name": producer["name"],
            "roles": sorted(
                set(producer.get("candidate_credit_roles", []))
                & {"remix", "edit", "bootleg", "vip", "dub", "rework", "flip", "refix"}
            ),
        }
        for producer in producers
        if set(producer.get("candidate_credit_roles", []))
        & {"remix", "edit", "bootleg", "vip", "dub", "rework", "flip", "refix"}
    ]
    genre_values = sorted(
        {str(value) for value in [row.get("genre"), *signal.get("genres", [])] if value},
        key=str.casefold,
    )
    metadata = {
        "genres": {
            "value": genre_values,
            "availability": availability(genre_values, "No verified genre metadata."),
        },
        "bpm": {
            "value": row.get("bpm"),
            "availability": availability(row.get("bpm"), "No BPM metadata."),
        },
        "key": {
            "value": row.get("key"),
            "availability": availability(row.get("key"), "No musical-key metadata."),
        },
        "release_date": {
            "value": row.get("release_date"),
            "availability": availability(row.get("release_date"), "No release-date metadata."),
        },
        "commercial_status": {
            "value": None,
            "availability": availability(
                None,
                "Commercial status is not supplied and must not be inferred.",
            ),
        },
    }

    evidence_registry: dict[str, dict[str, Any]] = {}
    identity_id = f"candidate:{candidate_id}"
    evidence_registry[identity_id] = {
        "kind": "identity",
        "artist": row["artist"],
        "title": row["title"],
    }
    for source_set in source_sets:
        evidence_id = f"source-set:{source_set['source_set_id']}"
        evidence_registry[evidence_id] = {
            "kind": "source_set",
            **source_set,
        }
    for producer in producers:
        projection = producer.get("projection_version") or "unavailable"
        evidence_id = f"producer:{producer['entity_id']}:{projection}"
        evidence_registry[evidence_id] = {
            "kind": "producer_relationship",
            **producer,
        }
    for selector in selectors:
        projection = selector.get("projection_version") or "unavailable"
        evidence_id = f"selector:{selector['entity_id']}:{projection}"
        evidence_registry[evidence_id] = {
            "kind": "selector_evidence",
            **selector,
        }
    for field, item in metadata.items():
        item_data = item if isinstance(item, dict) else {}
        availability_data = item_data.get("availability", {})
        if isinstance(availability_data, dict) and availability_data.get("status") == "present":
            evidence_registry[f"metadata:{candidate_id}:{field}"] = {
                "kind": "metadata",
                "field": field,
                "value": item_data.get("value"),
            }
    feedback = {
        "track": int(role_evidence.get("feedback", {}).get("track", 0)),
        "producer": int(role_evidence.get("feedback", {}).get("producer", 0)),
        "selector": int(role_evidence.get("feedback", {}).get("selector", 0)),
    }
    evidence_registry[f"feedback:{candidate_id}"] = {
        "kind": "direct_feedback",
        **feedback,
    }
    evidence_registry[f"display-exposure:{candidate_id}"] = {
        "kind": "display_exposure",
        "prior_display_count": prior_display_count,
    }

    packet = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "policy_version": SCORER_POLICY_VERSION,
        "prompt_version": SCORER_PROMPT_VERSION,
        "model_version": model_id,
        "candidate_id": candidate_id,
        "identity": {
            "artist": row["artist"],
            "title": row["title"],
            "canonical_key": row["canonical_key"],
            "featured_artists": {
                "value": featured_artists,
                "availability": availability(
                    featured_artists,
                    "No normalized featured-artist credits.",
                ),
            },
            "remix_edit_credits": {
                "value": remix_edit_credits,
                "availability": availability(
                    remix_edit_credits,
                    "No normalized remix or edit credits.",
                ),
            },
        },
        "metadata": metadata,
        "collection_relationships": {
            "producers": producers,
            "remixers": remix_edit_credits,
            "availability": role_evidence.get(
                "producer_evidence_availability",
                availability([], "No producer or remixer collection relationship."),
            ),
        },
        "source_evidence": {
            "sets": source_sets,
            "source_families": source_families,
            "availability": circulation["availability"],
        },
        "circulation": {
            **circulation,
            "interpretation": interpretation,
        },
        "selector_evidence": {
            "selectors": selectors,
            "availability": role_evidence.get(
                "selector_evidence_availability",
                availability([], "No selector evidence."),
            ),
        },
        "feedback": feedback,
        "prior_displayed_exposure": {
            "count": prior_display_count,
            "availability": {
                "status": "present",
                "reason": None,
            },
        },
        "taste_intent": taste_intent,
        "taste_intent_hash": taste_intent_hash,
        "evidence_registry": evidence_registry,
    }
    packet["evidence_hash"] = canonical_hash(packet)
    return packet


def build_scorer_request(
    packets: list[dict[str, Any]],
    system_prompt: str,
    *,
    validation_error: str | None = None,
    calibration: bool = False,
) -> dict[str, Any]:
    """Serialize the exact live/preview provider request."""
    evidence_json = canonical_json(packets)
    messages: list[list[str]] = [
        ["system", system_prompt],
        [
            "human",
            (
                "Calibrate final scores across this complete cohort:\n"
                if calibration
                else "Score this complete evidence cohort:\n"
            )
            + evidence_json,
        ],
    ]
    if validation_error:
        messages.append(
            [
                "human",
                "Repair the previous response. The evidence payload above is unchanged. "
                f"Validation errors: {validation_error}",
            ]
        )
    request = {
        "contract_version": SCORER_CONTRACT_VERSION,
        "policy_version": SCORER_POLICY_VERSION,
        "prompt_version": SCORER_PROMPT_VERSION,
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "calibration": calibration,
        "evidence_hash": canonical_hash(packets),
        "messages": messages,
    }
    request["request_hash"] = canonical_hash(request)
    return request
