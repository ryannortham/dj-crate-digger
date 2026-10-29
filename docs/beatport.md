# Beatport access and listening

Beatport is an optional provider for catalogue matching, purchase links, release covers,
artist search/photos, fallback biographies and labelled previews. It is disabled by default.
Full-track Beatport streaming is not implemented.

## Login modes

`providers.beatport.auth_mode` selects `application` (the backwards-compatible default)
or `account`. Beatport remains disabled by default.

Account mode uses your existing Beatport username and password, following
[beets-beatport4](https://github.com/Samik081/beets-beatport4)'s authorisation-code flow.
It discovers the public client ID from same-origin developer-documentation scripts, logs in
at `https://api.beatport.com/v4/auth/login/`, obtains a code for the fixed developer-portal
redirect, and exchanges it at `/v4/auth/o/token/`. No client secret is needed.
An optional `client_id` overrides discovery. This is an unofficial frontend integration,
not an independently registered application; upstream changes can require maintenance.
Returned JavaScript is read for the public identifier, never executed. Redirects are
validated and never followed with credentials.

Application mode uses issued `client_id` and `client_secret` with
`grant_type=client_credentials` at `https://account.beatport.com/o/token/`.
Beatport's [preview guide](https://partnerportal.beatport.com/hc/en-us/articles/13076939057812-How-to-receive-an-anon-token-for-Preview-Mode-and-an-access-token-for-signed-in-users)
describes this anonymous preview flow.

Neither mode implements full streaming or establishes streaming entitlement.
Biographies use the catalogue artist endpoint for an already verified artist ID.

## Setup

In **Settings → Connections → Beatport**, choose the login mode, save its credentials,
enable the provider and connect previews. **Test connection** checks one catalogue page,
one artist search, one artist biography lookup, one track lookup and a byte-range sample request.
Capability status is saved only after the relevant requests succeed.

Credentials use environment variables first, then the first existing secret file:

| Value | Environment | Container file | Mac file |
| --- | --- | --- | --- |
| Username | `CRATE_DIGGER_BEATPORT_USERNAME` | `/run/secrets/beatport_username` | `.local/secrets/beatport_username` |
| Password | `CRATE_DIGGER_BEATPORT_PASSWORD` | `/run/secrets/beatport_password` | `.local/secrets/beatport_password` |
| Client ID | `CRATE_DIGGER_BEATPORT_CLIENT_ID` | `/run/secrets/beatport_client_id` | `.local/secrets/beatport_client_id` |
| Client secret | `CRATE_DIGGER_BEATPORT_CLIENT_SECRET` | `/run/secrets/beatport_client_secret` | `.local/secrets/beatport_client_secret` |

Keep the account password in your credential manager. Use
`integrations configure provider beatport password -` to pass it through stdin rather
than a command argument; the same applies to the other credential fields.
For account mode:

```bash
rtk uv run crate-digger integrations configure provider beatport auth_mode account
rtk uv run crate-digger integrations configure provider beatport enabled true
rtk uv run crate-digger integrations login beatport
rtk uv run crate-digger integrations check provider beatport
```

Sessions use a mode-0600 file, a ten-minute maximum cached access-token lifetime and
process-safe locking. Refresh uses the client ID saved with that session, without fetching
documentation again. Single-use refresh tokens are removed durably before refresh requests;
a timeout cannot cause reuse. A subsequent attempt can log in again using the saved
credentials. Changed credentials or login mode invalidate saved session and capability evidence.
Account cookies and authorisation codes are transient; passwords never enter the session file.
Tokens, passwords, response bodies and preview URLs stay out of run events.
Ordinary reads never log in or contact Beatport.

## Acceptance

On 27 October 2026, live account login, authorisation-code exchange, token refresh,
catalogue access, artist search and preview delivery passed with the owner's account.
An isolated copy of the database was used for matching and playback, with no collection sync
or judge calls.

Three current Tidal misses produced two confirmed matching misses and one honest failure:
Beatport returned a published search result without artist credits. No replacement link was
invented. A separate control, Chris Lake's “Turn off the Lights”, matched successfully;
artist portrait lookup succeeded. The authenticated API relay returned HTTP 206 and
131,072 bytes of valid 44.1 kHz stereo MP3. The desktop browser played the live 90-second
preview through the native player (advancing time, ready state 4, no media error).
Physical-phone playback remains unverified.

The subsequent live sample matched nine of fifteen collection tracks. Its initially reported
recommendation match, “Multiply”, was a false positive for Nathan G instead of Walker & Royce
featuring Nathan Nicholson. Complete primary-artist name comparison now caps the fuzzy score;
the saved false link was invalidated through a forced recheck. All nine collection matches
still score 100. Expanded searches (50 results per query plus title-only searches) found no
exact versions for the fifteen sampled recommendations; this is a bounded search result, not
proof of global catalogue absence. Originals or other versions were present for Same Way Down,
Actin' Tough, Voodoo People, Chemicals, Wildstyle, Siren, Shella Verse and Stone Cold Eyes.

The incomplete-artist responses were DJ Edits: explicitly marked `is_ugc_remix`, with
`Artist - Title` in `name` and credits in `bsrc_remixer`. The adapter now reads that format.
An unrelated unusable row no longer discards valid search results; entirely unusable results
still fail instead of becoming a confirmed miss. Rechecking all fifteen recommendations plus
Tyla's Water completed with zero errors. Beatport lists James Hype's Water as an Edit, while
the collection requests a Remix. The subsequent shared matching policy treats remix/edit as
equivalent when the credited version creator agrees.

Automated tests cover both login modes, refresh, credential changes, redirect validation
and write-only secret settings. Acceptance files live in git-ignored
`.local/beatport-acceptance/`; credentials stay in Vaultwarden and private local secret files.

Also on 27 October 2026, account access to Eli Brown's verified artist ID `503102` returned
a 2,106-character biography while Tidal returned no biography. An isolated database backfill
passed before the live profile was backfilled with one catalogue request. The running profile
API returned the cached Beatport biography; no collection sync or judge calls were needed.

## Matching and presentation

Matching reuses shared query variants, exact version/credit checks, recording identity and
thresholds. Release artwork is used instead of track waveform images. Ambiguous artist names
and incomplete duos are not substituted; corroborated artist IDs survive absent portraits.
Useful primary-provider images take precedence.

Catalogue names sometimes repeat a non-version subtitle in `mix_name`, such as
`Billie (loving arms)` / `loving arms`. The adapter compares that subtitle once, preserving
genuine remix/edit/version labels and the raw catalogue name/mix name in link evidence.
A trailing `VIP` in the title is represented as an explicit version, so it matches the VIP
but never the original. Artist disambiguation suffixes remain intact. Searches stop after a
complete query returns a score-100 match; inexact matches still try the remaining variants.
These metadata fixes use no model calls. On 29 October 2026, a targeted 39-track catalogue
audit recovered four additional matches with the fixes; wider searches recovered none.

Artist biographies use `/v4/catalog/artists/{id}/` and its `bio` field. Tidal biographies
take display precedence. Beatport refreshes its own verified identities independently of
Tidal results and portrait availability.
Text is stripped of markup, cached for 30 days and preserved on lookup errors; reads make no
catalogue requests. A later Tidal biography takes precedence over an already cached Beatport bio.

`fallback_only` now controls automatic playback preference only. Beatport searches independently
of other providers and saves covers with its listening matches. Existing `track_artwork` rows
(migration 27) remain available. The legacy `artwork_fallback` setting is accepted for saved
configuration compatibility. Each provider has its own request budget, with listening links
checked before optional artwork and biographies. Disabling Beatport hides its links and artwork
without deleting stored data. Ordinary API/MCP/library
reads make no catalogue requests.

Explicit Play looks up the stored Beatport track ID to obtain a current preview. The relay
accepts HTTPS MP3s only from `geo-samples.beatport.com`; redirects, arbitrary hosts and non-audio
responses are rejected. Catalogue credentials and browser cookies never reach that host.
The prepared response supplies the provider and preview/full label, with a pinned same-origin
URL for subsequent byte ranges. The UI keeps one audio element and offers source selection;
automatic fallback uses existing matches only. Seeking refers to the preview's own duration.
The player logo and track link follow the prepared playback provider, including automatic
fallback and manual source switches. The owner requested removal of the visible preview text;
the API and saved link evidence retain the preview mode. Beatport's icon comes from its
[official brand assets](https://support.beatport.com/hc/es/article_attachments/20473922262036).

## Further acceptance

The live account audit above covers desktop previews and token renewal. Physical-phone playback
and a larger sample of Tidal misses remain to be checked. Use an isolated database and rekordbox
copy directory to measure match precision, incremental preview/photo coverage, request counts
and latency. Application-credential access and full streaming require separate
verification before extending capability claims. Do not enable background lookups or migrate
the live database merely to run this audit.
