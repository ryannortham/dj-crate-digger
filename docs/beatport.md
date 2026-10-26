# Beatport access and listening

Beatport is an optional provider for catalogue matching, purchase links, release covers,
artist search/photos and labelled previews. It is disabled by default. Full-track Beatport
streaming and biographies are not implemented.

## Application access

Checked on 24 October 2026: the owner's credential store contains a Beatport website login,
but no issued application client ID or secret was located in that item, the environment or
the local runtime. The public API rejects unauthenticated catalogue-schema access with HTTP
401. The partner-documentation session's earlier successful catalogue requests are evidence
about response content, not permission for Crate Digger to use that session's credentials.

The current [Identity Service guide](https://partnerportal.beatport.com/hc/en-us/articles/24126185176468-Authenticating-with-our-Identity-Service)
and [Identity API documentation](https://account.beatport.com/docs/) document two distinct flows:

- Application previews: POST form-encoded `client_id`, `client_secret` and
  `grant_type=client_credentials` to `https://account.beatport.com/o/token/`.
  This is the flow implemented by **Connect Beatport previews** and `integrations login beatport`.
- Listener authorisation: an issued client ID, registered redirect URI and PKCE S256
  authorisation-code flow. A confidential application also supplies its client secret.
  Tokens have application-specific scopes. This flow and full streaming remain conditional
  work; the current integration does not request listener permissions or collect account passwords.

Ask Beatport to issue catalogue/artist-search and preview access for this application. For
full streaming, also establish the authorised SDK/API delivery mechanism, scopes, subscription
requirements and exact registered redirect URI. No streaming entitlement follows from a
track's streamability flag. Previous docs-tester 404s do not establish that artist biographies
or streaming access are unavailable.

| Capability | Implemented | Live application acceptance |
| --- | --- | --- |
| Catalogue matching and purchase links | Yes | Awaiting issued credentials |
| Artist search, profile IDs and photos | Yes | Awaiting issued credentials |
| Native MP3 previews | Yes | Awaiting issued credentials and playback check |
| Missing-cover fallback | Yes, separate cache | Awaiting issued credentials |
| Biographies | No | Access unverified |
| Full streaming | No | Entitlement and delivery unverified |

## Setup

In **Settings → Connections → Beatport**, save the issued client ID and secret, enable the
provider, and connect previews. **Test connection** checks one catalogue page, one artist
search, one track lookup and a byte-range sample request. Capability status is saved only
after the relevant requests succeed; an empty catalogue leaves preview delivery unverified.
Reconnect repeats the application grant. The interface exposes fallback-only matching,
supplementary artwork and the number of tracks to match, saving one field at a time.

On the CLI, supply credentials through `CRATE_DIGGER_BEATPORT_CLIENT_ID` and
`CRATE_DIGGER_BEATPORT_CLIENT_SECRET`, or the first existing files:

| Value | Container file | Mac file |
| --- | --- | --- |
| Client ID | `/run/secrets/beatport_client_id` | `.local/secrets/beatport_client_id` |
| Client secret | `/run/secrets/beatport_client_secret` | `.local/secrets/beatport_client_secret` |

Use `integrations configure provider beatport client_secret -` to read a secret from stdin
rather than a command argument. The same works for `client_id`. Then:

```bash
rtk uv run crate-digger integrations configure provider beatport enabled true
rtk uv run crate-digger integrations login beatport
rtk uv run crate-digger integrations check provider beatport
rtk uv run crate-digger links match --provider beatport
```

Sessions use a private file, ten-minute maximum access-token lifetime and process-safe locking.
Single-use refresh tokens are removed durably before sending a refresh request, so a timeout
cannot cause reuse. Changed application credentials invalidate the saved session and capability
evidence. Rate limits and failed lookups preserve successful links and use existing cooldowns.
No tokens, response bodies or preview URLs are persisted in run events or link evidence.

## Matching and presentation

Matching reuses shared query variants, exact version/credit checks, recording identity and
thresholds. Release artwork is used instead of track waveform images. Ambiguous artist names
and incomplete duos are not substituted; corroborated artist IDs survive absent portraits.
Useful primary-provider images take precedence.

`fallback_only` controls listening matches. `artwork_fallback` separately fills missing covers
for primary matches using `track_artwork` (migration 27), without inserting a Beatport listening
link. Both use the existing catalogue budget and reserve requests for portraits. Disabling
Beatport hides its links and artwork without deleting stored data. Ordinary API/MCP/library
reads make no catalogue requests.

Explicit Play looks up the stored Beatport track ID to obtain a current preview. The relay
accepts HTTPS MP3s only from `geo-samples.beatport.com`; redirects, arbitrary hosts and non-audio
responses are rejected. Catalogue credentials and browser cookies never reach that host.
The prepared response supplies the provider and preview/full label, with a pinned same-origin
URL for subsequent byte ranges. The UI keeps one audio element and offers source selection;
automatic fallback uses existing matches only. Seeking refers to the preview's own duration.

## Acceptance still required

Automated tests use mocked catalogue responses and generated local audio. They do not establish
live application access, catalogue response compatibility, licence rights or audible playback.
After credentials are issued, use an isolated database and rekordbox copy directory, run the
connection check and a bounded sample of real Tidal misses, and record match precision,
incremental preview/photo coverage, request counts and latency. Confirm preview playback on
desktop and phone. Record streaming and biography access separately before extending capability
claims. Do not enable background lookups or migrate the live database merely to run this audit.
