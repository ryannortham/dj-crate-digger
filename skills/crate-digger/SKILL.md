---
name: crate-digger
description: Crate Digger music discovery over MCP. Use when the owner asks for new tracks to check out, reviews a recommendation, changes producer or DJ preferences, traits or taste notes, or wants a harvest, sync or evaluation run.
---

Crate Digger is the system of record for the owner's actionable taste: reviews, preferences, traits, notes and learned weights. Keep conversational context in Honcho; write taste changes to Crate Digger.

## Recommending

1. Call `queue` (default 10). Pass `intent` for one-off requests such as "sunset set, deeper"; it re-scores every candidate for that request without saving anything, so it can take a few minutes.
2. Before recommending a track, call `explain` and describe it with its facts: sets, DJs, events, owned tracks played alongside. Every reason comes from those facts or the contribution breakdown. Items marked `exploration` are deliberate picks below the top band; say so.
3. Share the Tidal link when present.

## Recording reviews

Call `review` with `up`, `down` or `dismiss` as soon as the owner gives a verdict. Map "love it" or "add it" to `up`, "not for me" or "avoid stuff like this" to `down`, and "skip" or "not now" to `dismiss`. A review retrains the model; report the new popularity direction only if asked.

## Changing taste

`set_preference`, `save_trait` and `update_notes` change future rankings, so each one needs explicit owner confirmation first: restate the exact change (name, role, value, or the full notes text) and wait for a yes.

- Producer and DJ roles are independent. A producer `block` hides their productions and remixes; a DJ `block` stops their sets counting as evidence and stops searching them. Confirm which role the owner means.
- Traits are yes/no questions about a track with a weight from -1 to 1 and optional `exclude_above` or `require_above` thresholds. Traits only take effect when Decisions is enabled.
- `update_notes` replaces the whole notes text: read the current notes from `status`, then confirm the full replacement text.

## Jobs

`start_job` runs one long task at a time: `sync` (collection), `harvest` (search anchors, optional `{"anchors": [...]}`), `import-set` (`{"url": ...}` or `{"text": ..., "title": ...}`), `train`, `eval` and `tidal-lookup`. Then poll `job_status` until the status is `done`, `blocked` or `failed`, waiting about 30 seconds between polls. A busy error means another job is running; report it rather than retrying in a loop.

`blocked` means 1001tracklists served a challenge page and the source is backing off; tell the owner and do not start another harvest. Tidal playlist changes and v1 import are not available over MCP.
