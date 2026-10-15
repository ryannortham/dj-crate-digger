---
name: crate-digger
description: Crate Digger music discovery over MCP. Use when the owner asks for new tracks to check out, reviews a recommendation, changes producer or DJ preferences, traits, taste notes or followed feeds, or wants a sync, tracklists fetch or evaluation run.
---

Crate Digger is the system of record for the owner's actionable taste: reviews, preferences, traits, notes and learned weights. Keep conversational context in Honcho; write taste changes to Crate Digger. Tool names match the owner's CLI: tool `tracklists_fetch` is `crate-digger tracklists fetch`.

## Recommending

1. Call `queue_list` (default `limit` 10). Pass `intent` for one-off requests such as "sunset set, deeper"; it re-scores every candidate for that request without saving anything, so it can take a few minutes.
2. Before recommending a track, call `tracks_show` and describe it with its facts: DJ sets, charts and playlists listing it, each source's `signals` (such as 1001tracklists plays), DJs, events, owned tracks played alongside. Every reason comes from those facts or the contribution breakdown. Items marked `exploration` are deliberate picks below the top band; say so.
3. Share the item's provider `links` (such as Tidal) when present.

## Recording reviews

Call `tracks_review` with `up`, `down` or `dismiss` as soon as the owner gives a verdict (`clear` undoes one). Map "love it" or "add it" to `up`, "not for me" or "avoid stuff like this" to `down`, and "skip" or "not now" to `dismiss`. A review retrains the model; report the new popularity direction only if asked.

## Changing taste

`prefs_set`, `prefs_remove`, `traits_set`, `traits_remove` and `settings_set` change future rankings, so each one needs explicit owner confirmation first: restate the exact change (name, role, value, or the full notes text) and wait for a yes.

- Producer and DJ roles are independent. A producer `block` hides their productions and remixes; a DJ `block` stops their sets counting as evidence and stops searching them. Confirm which role the owner means.
- Traits are yes/no questions about a track with a weight from -1 to 1 and optional `exclude_above` or `require_above` thresholds. Traits only take effect when the judge is enabled.
- Feeds are charts and playlists a source publishes repeatedly, such as a genre's top 100. `feeds_list` shows those followed; with `available=true` it also lists what each source offers. `feeds_follow` and `feeds_unfollow` change what `tracklists_fetch` reads, so confirm the source and feed first.
- `settings_set` only accepts `notes` and replaces the whole text: read the current notes with `settings_list`, then confirm the full replacement text.

## Runs

Long tasks start a run and return it at once: `sync` (collection, then tracklists), `collection_sync` (optional `collection` to sync just one), `tracklists_fetch` (optional `artists`, which searches people only, and `source` to fetch just one source), `tracklists_add` (`url`, or `text` of a DJ set's `Artist - Title` lines with a `title`), `model_train`, `model_eval` (`judge=false` for code-only signals) and `links_match` (optional `provider`; links the top of the queue to each provider without touching playlists). Poll `runs_show` until the status is `done`, `blocked` or `failed`, waiting about 30 seconds between polls; its `events` carry readable progress lines and `result` the outcome. Only one run goes at a time: a busy error means another is running, so report it rather than retrying in a loop. `tracklists_fetch` with `dry_run` returns whom it would search, and why, without starting a run.

If a run fails or `status` lists next steps, `integrations_list` shows each collection and the judge backend with any setup it still needs; pass those hints to the owner rather than guessing. A failed `collection_sync` names the collection it could not read; the others were still saved.

`blocked` means a source served a challenge page and is backing off; the result names it under `sources`, and the other sources still ran. Tell the owner, who can run `crate-digger sync --headed` at the Mac, and do not start another fetch. Provider playlist changes and integration logins are not available over MCP; the owner runs `crate-digger playlist sync` or `crate-digger integrations login NAME` at the Mac.
