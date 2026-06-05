# DJ Crate Digger

Local rekordbox-assisted DJ crate digging CLI.

The tool scans the local music collection, imports the live rekordbox `master.db` through a safe
local copy, builds an artist-priority table from recent additions and affinity signals, deduplicates
candidates locally, evaluates them through company Bifrost, and can sync approved tracks to a
rolling Tidal review playlist.

## Make Targets

For common local workflows, use the thin `Makefile` wrapper around the project venv and CLI:

```bash
make init
make reset-db
make scan
make import
make status
make rekordbox-summary
make artist-priority
make tracks
make dig
make test
make lint
```

`make test` uses `.venv/bin/python -m pytest` so it still works when the venv does not expose a
standalone `pytest` entrypoint.

## Commands

```bash
crate-digger init-db
crate-digger dig
crate-digger scan-library
crate-digger rekordbox-locate
crate-digger import-rekordbox
crate-digger rekordbox-summary
crate-digger artist-priority --limit 50
crate-digger tracks --sort date-added --limit 100
crate-digger candidates --limit 50
crate-digger candidates --limit 10 --details
crate-digger candidates --limit 50 --save
crate-digger source-summary
crate-digger trends --limit 50
crate-digger trends --limit 10 --details
crate-digger context-preview --format pretty
crate-digger reports
crate-digger report-view 1 --details
crate-digger curate
crate-digger evaluations --limit 50
crate-digger approved --limit 50
crate-digger recurate --rejected --limit 25
crate-digger prune-unknowns
crate-digger tidal-auth
crate-digger lookup-tidal --limit 50
crate-digger sync-tidal
crate-digger run
crate-digger status
crate-digger demo
```

Use `dig` for the guided local end-to-end workflow. It scans the library, imports rekordbox,
extracts 1001tracklists in a headed browser, prunes unknown IDs, previews candidates, curates, and
saves report snapshots. Tidal sync is intentionally not part of `dig` yet.
The final output is a ranked `Tracks To Investigate` list explaining why each song is worth checking.

```bash
crate-digger dig --curate-limit 25
crate-digger dig --skip-extract --skip-curate --dry-run
crate-digger dig --extract-anchors 10 --extract-backfill 5 --sets-per-anchor 1
crate-digger dig --report-limit 50
crate-digger anchor-checks --limit 30
```

Use `--dry-run` with `curate`, `sync-tidal`, `dig`, or `run` to avoid live Bifrost or Tidal changes.

The reporting commands use Rich terminal-width tables by default and can also export CSV or JSON:

```bash
crate-digger artist-priority --format csv
crate-digger tracks --format json
```

Dense candidate and trend reports have `--details` for readable full-width cards instead of forcing
selectors, reasons and tracklist context into one wide table. Use `context-preview --format pretty`
for a human-readable JSON view, or `--format json` for machine-readable output.

Use `--save` on report commands to snapshot the generated payload for later review. Saved candidate
reports suppress those pending tracks from future `candidates` output for
`reports.suppress_recently_reported_days` days; use `--include-reported` to include them again.
`dig` saves the final ranked investigation report as `investigation-list`; view it later with
`crate-digger report-view ID --details`.
By default, `dig` also performs lookup-only Tidal URL enrichment for the final investigation tracks
when a saved Tidal session is available. Use `--skip-tidal-lookup` to skip this; playlist updates still
only happen through `sync-tidal`.

The 1001tracklists extractor runs with a local headed browser and a persistent profile. If
Cloudflare/Turnstile appears, solve it in the opened browser once, then press Enter in the terminal
so extraction can continue with the same session. `extract-fixture` remains available for parser
tests, and live extraction is still experimental because site protection can change.

```bash
crate-digger extract --source 1001tracklists
crate-digger extract --source 1001tracklists --anchors 25 --anchor-backfill 5 --sets-per-anchor 2 --max-age-days 92
```

## Configuration

The repo includes `config.yaml` for this Mac, pointing at:

```yaml
library:
  music_path: /Users/Ryan/Music/Collection
  rekordbox_ignored_artists:
    - Loopmasters
    - rekordbox
  rekordbox_ignored_genres:
    - Loop Samples

rekordbox:
  source: master_db
  master_db_path: /Users/Ryan/Library/Pioneer/rekordbox/master.db
  master_db_dir: /Users/Ryan/Library/Pioneer/rekordbox
  local_copy_path: ./.local/rekordbox/master.db
  copy_before_read: true
  xml_path: /Users/Ryan/Music/rekordbox/export.xml

database:
  path: ./.local/crate_digger.db
```

The ignored rekordbox artists/genres filter out bundled sample and loop content before building
artist-priority tables. Adjust those lists in `config.yaml` if legitimate tracks are ever hidden.
The XML path is fallback-only; the default source is the live rekordbox `master.db`, copied into
`.local/rekordbox/master.db` before reading so the app does not touch the active database directly.

Artist priority uses `DateAdded` as a filter, not as the ranking itself. The app takes the newest
`priority.recent_track_window` rekordbox tracks, keeps artists represented in that recent window,
then ranks those artists with recent track depth, plays and ratings. Lifetime depth is retained as a
small prior so entrenched artists cannot dominate purely because they have years of history:

```yaml
priority:
  recent_track_window: 100
  weights:
    track_count: 55
    play_count: 25
    rating: 10
    lifetime: 10
    recency: 0
  caps:
    track_count: 10
    play_count: 20
    rated_tracks: 3

reports:
  suppress_recently_reported_days: 14

curation:
  continue_on_error: true
  save_error_evaluations: true
```

Release year is retained internally for track reports, but it is not part of the priority score.
Recency is also disabled by default because `DateAdded` already controls the candidate window;
leaving it at zero prevents newest one-off tracks from outranking older high-play artists inside
that window.

1001tracklists uses a persistent local browser profile by default:

```yaml
tracklists_1001:
  max_anchor_artists: 25
  max_anchor_backfill_artists: 5
  max_tracklists_per_search: 2
  respect_anchor_cooldown: true
  anchor_cooldown_productive_hours: 12
  anchor_cooldown_empty_hours: 72
  anchor_cooldown_error_hours: 24
  pause_for_captcha: true
  captcha_wait_timeout_seconds: 300
  user_data_dir: ./.local/browser/1001tracklists
```

Run `crate-digger extract --source 1001tracklists` when you expect to solve a browser check manually.
The browser always opens visibly because 1001tracklists regularly needs manual checks. The saved
profile may avoid repeated CAPTCHA prompts until the clearance expires.
The default extraction is breadth-first: many anchor artists and only a few sets per anchor, because
repeated songs across different selectors are more useful than deep sampling one DJ. Override per
run with `--anchors` and `--sets-per-anchor`.
The anchor limit counts productive anchors: if a ranked artist has no eligible recent unknown sets,
the extractor continues down the ranked artist list instead of consuming the anchor target. Backfill is
bounded by `max_anchor_backfill_artists`; `dig` is more conservative by default and searches at most
`extract_anchors + extract_backfill` artists with one new set per productive anchor.
Tracklists older than `tracklists_1001.max_tracklist_age_days` are skipped before loading when the
date is visible in the result URL/search context, with loaded-page date validation as a fallback.
Use `--max-age-days` per run to adjust the cutoff. Undated search results are allowed by default;
set `skip_undated_tracklists: true` if date parsing proves reliable enough to be strict.
Already-scraped 1001 tracklist URLs are skipped before loading by default to avoid duplicate scraping
and reduce rate-limit pressure. Use `--include-known` only when intentionally re-parsing known sets.
Anchor searches also use a local cooldown, so recently checked artists with no eligible new sets are
not searched again on every `dig` run. Use `crate-digger anchor-checks` to inspect recent anchor checks,
or `--ignore-anchor-cooldown` when you intentionally want to force a fresh pass.
Candidate, trend and curation-context reports use `curation.discovery_recent_days` by default, so stale
discoveries age out of the active queue while remaining available in the database for audit/history.

For isolated local development, use `config.local.example.yaml`.

Set `BIFROST_API_KEY` in the shell before running live curation.

The curator builds a review pile rather than an underground-only list. Recognisable tracks and
artists are allowed when the specific track has credible DJ utility; the filter is aimed at avoiding
over-exposed, cheesy, disposable, unknown `ID`, or weak DJ tools. 1001tracklists appearances from
ranked/anchor DJs are treated as the main taste filter, not as weak incidental evidence.

Candidate reports show compact trend context by default, including distinct set count, selectors and
any high-affinity collection artist credited in the title as a remixer/editor/bootlegger/VIP/dub. Use
`--details` to include genres, tracklists and reasons as full-width cards. Use `prune-unknowns` to
remove existing `ID` candidates, and `recurate --rejected` after prompt changes to revisit older
rejected items.

Curate builds one deterministic stable run context per run and sends it before each candidate. This
keeps every candidate evaluation independent while giving the model scene-wide trends, selector
patterns and collection taste context. The stable prefix is reused byte-for-byte for each candidate
so provider-side prompt caching can help when Bifrost supports it. Inspect it with
`context-preview --format json`; use `--no-run-context` on `curate` or `recurate` to disable it.
If Bifrost/provider evaluation fails for one candidate, curation continues by default. The failed
candidate is saved as rejected with `provider-error` and, where applicable, `content-filter` risk
flags so it does not crash the whole batch or reappear immediately.

## Testing

Local verification:

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/ruff format .
.venv/bin/ruff check .
.venv/bin/pytest
.venv/bin/crate-digger status --config config.local.example.yaml
.venv/bin/crate-digger demo --config config.local.example.yaml
.venv/bin/crate-digger status --config config.local.example.yaml
```

Host end-to-end dry test with the real local collection and a saved 1001tracklists fixture:

```bash
rm -rf .local
.venv/bin/crate-digger scan-library
.venv/bin/crate-digger rekordbox-locate
.venv/bin/crate-digger import-rekordbox
.venv/bin/crate-digger rekordbox-summary
.venv/bin/crate-digger artist-priority --limit 50
.venv/bin/crate-digger tracks --sort date-added --limit 50
.venv/bin/crate-digger extract-fixture tests/fixtures/1001tracklists_demo.html
.venv/bin/crate-digger extract --source 1001tracklists
.venv/bin/crate-digger extract --source 1001tracklists --anchors 25 --anchor-backfill 5 --sets-per-anchor 2 --max-age-days 92
.venv/bin/crate-digger prune-unknowns
.venv/bin/crate-digger source-summary
.venv/bin/crate-digger trends --limit 50
.venv/bin/crate-digger trends --limit 10 --details
.venv/bin/crate-digger context-preview --format pretty
.venv/bin/crate-digger candidates --limit 50
.venv/bin/crate-digger candidates --limit 10 --details
.venv/bin/crate-digger candidates --limit 10 --save
.venv/bin/crate-digger reports --limit 10
.venv/bin/crate-digger report-view 1 --details
.venv/bin/crate-digger dig --skip-extract --skip-curate --dry-run --candidate-preview 10 --no-save-reports
.venv/bin/crate-digger curate --dry-run
.venv/bin/crate-digger curate --limit 25
.venv/bin/crate-digger evaluations --limit 50
.venv/bin/crate-digger sync-tidal --dry-run
.venv/bin/crate-digger status
```

`status` only prints database counts. Use `demo` for a local no-network functional test, or
`scan-library`/`import-rekordbox`/reporting commands for the real local dataset.

Live integrations:

```bash
.venv/bin/crate-digger tidal-auth
.venv/bin/crate-digger curate
.venv/bin/crate-digger lookup-tidal --limit 50
.venv/bin/crate-digger sync-tidal --dry-run
.venv/bin/crate-digger sync-tidal
```

## Codex Model Catalog Sync

If you use Codex through the Bifrost OpenAI-compatible gateway, the live model list is available at
the configured Bifrost `base_url` plus `/v1/models`. This repo includes a helper that can turn that
response into a local Codex `model_catalog.json`.

Generate a catalog with explicit fallback limits:

```bash
OPENAI_API_KEY=... \
python3 scripts/sync_codex_model_catalog.py \
  --only-prefix azure/ \
  --overrides scripts/codex_model_overrides.example.json \
  --output ~/.codex/model_catalog.json
```

Then point Codex at it from [~/.codex/config.toml](</Users/Ryan/.codex/config.toml:1>):

```toml
model_catalog_json = "~/.codex/model_catalog.json"
model_context_window = 131072
```

The Bifrost endpoint currently returns model ids but not reliable `context_window` or `max_tokens`
metadata, so the script uses explicit defaults and lets you pin known values through an overrides
JSON file.
