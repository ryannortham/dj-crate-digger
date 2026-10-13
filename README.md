# Crate Digger

Finds tracks that DJs play which are missing from your collection, then ranks them using weights
learned from your own reviews. It reads your rekordbox library and music folder, harvests
tracklists from 1001tracklists, and can keep a Tidal playlist in step with the queue.

## Setup

```sh
make init                            # Python packages and Playwright's Chromium
cp config.example.yaml config.yaml   # edit paths; omit keys to use Mac defaults
export CRATE_DIGGER_OPENAI_API_KEY=…  # Decisions API; switches fit ranking on
uv run crate-digger sync              # owned tracks from rekordbox + music folder
uv run crate-digger harvest --interactive   # first run: solve any challenge, saving the profile
uv run crate-digger queue
```

After the first harvest, plain `harvest` runs headless and never waits for input.
`crate-digger status` lists the next steps for an incomplete setup. Without a Decisions API key
the queue reflects only freshness and preferences; learned weights start after three thumbs-up
and three thumbs-down or dismissals.

Importing a v1 database (read-only, safe to repeat). It brings sets, tracks, Tidal matches and
anchor history; v1 preferences and reviews are deliberately left behind:

```sh
uv run crate-digger import-v1 path/to/v1/crate_digger.db
```

## Commands

Every command accepts `--json` and never prompts. Run `crate-digger <command> --help` for options.

| Command | Purpose |
|---|---|
| `sync` | Owned tracks from the newest healthy `master*.db` (XML fallback) plus a folder scan |
| `anchors` / `harvest` | Show whom the next harvest searches and why, or search; `--anchor NAME`, `--interactive` for local CAPTCHA solving |
| `import-set` | One set from `--url` or a `--file` of `Artist - Title` lines (`-` for stdin) |
| `queue` / `explain ID` | Ranked queue with exploration picks; per-track contributions and facts |
| `review ID up\|down\|dismiss\|clear` | Record a review and retrain |
| `prefs`, `traits`, `settings` | Producer/DJ preferences, owner traits, taste settings |
| `train` / `eval` | Retrain; evaluation gate (`--no-decisions` for offline) |
| `tidal-login` / `tidal-lookup` / `sync-tidal` | Tidal device login, matching, playlist sync |
| `runs` / `status` | Job history and counts |
| `serve` | HTTP API, review page and MCP server |

Exit codes: 0 done, 1 failed, 2 blocked (the source served a challenge page and is backing off).

## Scoring

A track's score is the sum of contributions:

- **baseline** plus learned weights × features: popularity (sets), DJ line-ups (a multi-DJ set
  counts once), co-occurrence with owned tracks, collection artist overlap, and Decisions **fit**
- **producer preferences**: `block` excludes; `less`, `more` and `favourite` adjust
- **DJ preferences**: `less`, `more` and `favourite` adjust when that DJ played the track; a
  blocked DJ's sets are ignored as evidence
- **traits**: your yes/no questions with weights from −1 to 1 and optional thresholds
- **intent**: a one-off request on `queue --intent`, never saved
- **freshness**: a boost that halves every `freshness_half_life_days` since the latest set that
  played the track

Reviews train the weights (thumbs down full weight, dismiss reduced). Settings to know:

| Setting | Default | Meaning |
|---|---|---|
| `notes` | empty | Free text added to the taste card |
| `queue_size` / `exploration_share` | 30 / 0.1 | Queue length and share drawn below the top band |
| `decisions_enabled` | on when a key is set | Use the Decisions API for fit, traits and intent; `false` turns it off |
| `dismissed_weight` | 0.3 | Sample weight of a dismissal |
| `producer_adjustments` | less −1, more 0.5, favourite 1 | Score change per producer preference |
| `dj_adjustments` | less −0.5, more 0.15, favourite 0.25 | Score change when a DJ with that preference played the track |
| `freshness_weight` / `freshness_half_life_days` | 1.0 / 90 | Boost for recently played tracks, halving every 90 days since the latest set; 0 turns it off |
| `anchor_good_fit` / `anchor_prior_sets` | 0.75 / 3 | What counts as a good find; how many sets of evidence before a DJ's own yield outweighs the average |
| `anchor_exploration_share` | 0.2 | Share of harvest anchors reserved for little-known artists and DJs |
| `anchor_dj_adjustments` | less −0.5, more 0.5, favourite 1 | Added to an anchor's yield by DJ preference |

## Anchors

A harvest searches anchors in the order `anchors` shows. Each person's **yield** is the good new
finds per set their sets have produced: unowned tracks scoring fit ≥ `anchor_good_fit` (or
reviewed up), credited only to the set where the track was first seen, so a DJ who repeats
the same records runs dry. Yield is pulled towards the overall average until there are
`anchor_prior_sets` sets of evidence, and DJ preferences are added on top. Every fifth slot (by
default) is exploration, alternating between collection artists never searched and DJs met in
harvested sets. Blocked DJs and anchors on cooldown are skipped.

## Configuration

`config.yaml` holds infrastructure only; see [config.example.yaml](config.example.yaml) and
`crate_digger/config.py` for every key. Secrets are read from a file or an environment variable:

| Secret | Environment variable | File |
|---|---|---|
| OpenAI platform key (Decisions) | `CRATE_DIGGER_OPENAI_API_KEY` | `/run/secrets/openai_api_key` |
| API and MCP bearer token | `CRATE_DIGGER_TOKEN` | `/run/secrets/crate_digger_token` |

## Interfaces

`crate-digger serve` exposes, on one port:

- `/` – review page (enter the token once; it stays in the browser)
- `/health` – unauthenticated health check
- `/api/...` – queue, tracks, reviews, prefs, traits, settings and `/api/jobs`
- `/mcp` – MCP over streamable HTTP for Hermes; see [skills/crate-digger/SKILL.md](skills/crate-digger/SKILL.md)

Everything except `/` and `/health` needs `Authorization: Bearer <token>`. Long tasks run as jobs,
one at a time, with statuses `running`, `done`, `blocked` and `failed`.

## Container

[compose.yaml](compose.yaml) runs the image as UID/GID 568 with `/config`, `/data`, read-only
music and rekordbox mounts, and the two secrets. Put `config.yaml` in `/config`.
