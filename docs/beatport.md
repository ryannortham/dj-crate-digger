# Beatport access and listening

Beatport is an optional provider for catalogue matching, purchase links, release covers,
artist search/photos, fallback biographies and labelled previews. It is disabled by default.
Full-track Beatport streaming is not implemented.

## Account login

Beatport uses your existing Beatport username and password, following
[beets-beatport4](https://github.com/Samik081/beets-beatport4)'s authorisation-code flow.
It discovers the public client ID from same-origin developer-documentation scripts, logs in
at `https://api.beatport.com/v4/auth/login/`, obtains a code for the fixed developer-portal
redirect, and exchanges it at `/v4/auth/o/token/`. No client secret is needed.
This is an unofficial frontend integration,
not an independently registered application; upstream changes can require maintenance.
Returned JavaScript is read for the public identifier, never executed. Redirects are
validated and never followed with credentials.

Full streaming is not implemented and streaming entitlement is not established.
Biographies use the catalogue artist endpoint for an already verified artist ID.

### Browser sign-in investigation

Live checks on 2 November 2026 found that the public developer-portal client cannot
deliver an authorisation code to Crate Digger's browser origin. Both
`api.beatport.com/v4/auth/o/authorize/` and `account.beatport.com/o/authorize/`
returned a callback with `target=https://api.beatport.com`, even when the requested
`redirect_uri` included `target=http://127.0.0.1:8000` or
`origin=http://127.0.0.1:8000`. The account callback's script sends the code to that
target with `window.opener.postMessage`; it does not forward OAuth `state`.
Authorisation-code exchange succeeded, but the returned target prevented delivery
to the local app.

The callback page itself accepts a localhost `target`, so testing that page alone
does not establish that browser sign-in works. Replacing the credential fields with
a popup requires a client registration that permits the app's callback or target,
and a live check of the complete browser flow. No device-code flow was established.
The existing account connection remains in use.

The localhost address above is an investigation example, not an application
setting. Any future browser connection must use the origin of the page the user
is visiting, including its scheme and port. In Docker behind a reverse proxy,
that is the external HTTPS address, not the container's address or the server's
loopback interface. Register the deployed callback with Beatport and verify the
complete flow from a browser on another machine. Keep tokens and session files
on a persistent server volume; never require a browser on the Docker host.

## Setup

In **Settings → Connections → Beatport**, save your username and password,
enable the provider and connect previews. **Test connection** checks one catalogue page,
one artist search, one artist biography lookup, one track lookup and a byte-range sample request.
Capability status is saved only after the relevant requests succeed.

The username is an ordinary visible setting, saved as `providers.beatport.username`
in `config.yaml`. It can also be saved with
`integrations configure provider beatport username YOUR_USERNAME`.

The password uses an environment variable first, then the first existing secret file:

| Value | Environment | Container file | Mac file |
| --- | --- | --- | --- |
| Password | `CRATE_DIGGER_BEATPORT_PASSWORD` | `/run/secrets/beatport_password` | `.local/secrets/beatport_password` |

Keep the account password in your credential manager. Use
`integrations configure provider beatport password -` to pass it through stdin rather
than a command argument.

Existing username references to environment variables or secret files remain readable.
When no username is configured, `CRATE_DIGGER_BEATPORT_USERNAME` and the legacy
`beatport_username` files remain fallback sources. Editing the username in Connections
saves a plain value in configuration, which takes precedence over those sources.

```bash
rtk uv run crate-digger integrations configure provider beatport enabled true
rtk uv run crate-digger integrations login beatport
rtk uv run crate-digger integrations check provider beatport
```

Sessions use a mode-0600 file, a ten-minute maximum cached access-token lifetime and
process-safe locking. Refresh uses the client ID saved with that session, without fetching
documentation again. Single-use refresh tokens are removed durably before refresh requests;
a timeout cannot cause reuse. A subsequent attempt can log in again using the saved
credentials. Changed credentials invalidate saved session and capability evidence.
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

Automated tests cover account login, refresh, credential changes, redirect validation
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
URL for subsequent byte ranges. The UI keeps one audio element and uses existing matches only
for automatic fallback. Seeking refers to the preview's own duration.
The player logo and track link follow the prepared playback provider, including after fallback.
The player, Track details and track lists identify previews to screen readers without showing
an extra label. The API and saved link evidence retain the preview mode. Beatport's icon comes from its
[official brand assets](https://support.beatport.com/hc/es/article_attachments/20473922262036).

## Further acceptance

The live account audit above covers desktop previews and token renewal. Physical-phone playback
and a larger sample of Tidal misses remain to be checked. Use an isolated database and rekordbox
copy directory to measure match precision, incremental preview/photo coverage, request counts
and latency. Full streaming requires separate verification before extending capability claims.
Do not enable background lookups or migrate the live database merely to run this audit.
