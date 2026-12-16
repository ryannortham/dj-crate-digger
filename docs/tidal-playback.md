# Tidal playback

## Initial playback verification — 19 October 2026

Crate Digger now uses the existing `tidalapi` device session and a server-side audio relay.
The hosted embed has been replaced by one persistent native audio element with previous/next,
play/pause, seeking and volume controls. Its controls move between the desktop bottom bar, phone
sheet and compact phone player without replacing the audio element. Selecting another track stops playback.

Verified with the real saved Tidal session and a disposable copy of the application database:

- Track `275577007`, Rhyme Dust: raw playback response explicitly returned `FULL`.
- Unencrypted AAC (`audio/mp4`, `mp4a.40.2`), HIGH quality, duration 181.365 seconds.
- The integrated Crate Digger player advanced uninterrupted beyond 1:21, then sought to 2:20
  and advanced to 2:41 before being paused. This was the application relay on localhost:8445.
- The earlier isolated relay also advanced past the preview limit and supported seek/pause/resume.

No SDK developer-client token is used by this path. The official SDK probe remains restricted
to PREVIEW with `FULL_REQUIRES_HIGHER_ACCESS_TIER`; that result is separate from the working
`tidalapi` device session. The relay does not establish official SDK eligibility.

### Relay behaviour

For an uncached track the player POSTs `/api/tracks/{id}/playback` to check the manifest.
The browser then GETs the provider-pinned path, using single byte ranges for a trailing
MP4 index or seeking. Each request checks the saved provider match. The server can
reuse the validated media location for 60 seconds with the same credentials.
See [startup and timing](playback.md#startup-and-timing) for limits and measurements.
The server accepts only an
explicit FULL response with a single unencrypted AAC URL on an HTTPS Tidal CDN host, and
does not follow redirects. Unsupported formats, DRM, missing login and previews fail visibly.

The normal API bearer token works for the relay. Native browser audio instead uses the existing
HttpOnly browser session cookie, restricted to same-origin audio GET/HEAD requests on this
route. No token or signed CDN URL is sent to the frontend. The relay forwards only the Range
request header and audio/range response headers, sends `Cache-Control: no-store`, closes
upstream connections on completion or disconnection, and does not store audio files.

Selecting or reviewing a track does not request a stream. Playback does not write reviews,
run records or taste. Existing artwork and provider links remain stored metadata.

This implementation currently supports HIGH AAC only. Lossless requests in the isolated test
still returned HIGH; lossless, DASH and DRM playback are not implemented. Live verification was
in the in-app Chromium browser, not Safari/iOS. The unofficial endpoint and account entitlement
can change; reconnect through Sync status if the device session expires, or use Open in Tidal.

## Earlier SDK and embed investigation

The sections below record the preceding investigation and SDK-specific constraints. The
proposed SDK plan was superseded by the verified relay above.

## Deployed embed test — 19 October 2026

Tested Tidal’s live hosted embed in Zen, inside the running Crate Digger at
`http://localhost:8000/`, using **Rhyme Dust — MK & Dom Dolla**, track `275577007`.
This was the deployed `https://embed.tidal.com/tracks/275577007` player, not the SDK probe
or a local copy of Tidal’s source.

1. Started playback in the iframe. After the preview interval it displayed **Sign up** and
   **Log in**.
2. Clicked the embed’s **Log in** link. It opened a separate tab at
   `https://tidal.com/login?autoredirect=true`, then redirected to `https://tidal.com/`.
   Tidal recognised the existing browser session and displayed the personalised player,
   collection and mixes without asking for credentials.
3. Returned to Crate Digger. The iframe still displayed the login prompt; there was no
   visible return or successful-login transition in the embed.
4. Reloaded Crate Digger, selected the same track and started its newly loaded iframe.
   Observed the timer advancing to **0:15 / 0:30**, despite the initial metadata showing
   **3:01**. After the preview ended, the iframe again displayed **Sign up** and **Log in**.
5. As a control, opened the same track in the signed-in Tidal web player and pressed Play.
   It reported **“There was an unexpected error. Try again later. (S6007)”**. No full-track
   playback was verified there; the player subsequently showed another track at 0:00.

**Result:** following the deployed embed’s login link did not unlock full playback in this
browser session, including after a reload. This is direct behavioural evidence of preview-only
playback in the tested iframe. It does not establish whether a token is transferred internally,
why the embed remains unauthenticated, or whether another browser behaves differently. The
external player’s S6007 is also undiagnosed and does not establish a subscription or entitlement
failure. The separate developer-client OAuth error 11102 was subsequently traced to a missing
callback registration, as described below.

No application code, account settings, browser security settings, reviews or playlists were
changed for this test. Existing Tidal sign-in was reused; a fresh credential-entry flow was not
tested. The Crate Digger developer client and localhost callback were not involved in this
hosted-embed flow.

## Developer application

Created **Crate Digger** in the Tidal developer portal on 19 October 2026.
Public client ID: `9Z4TTL4WUT0LUTZo`. The portal labels this application **Third party**.
No client secret is stored in this repository or needed for browser PKCE authentication.

The settings form exposes `playback` and `entitlements.read`, but does not expose `r_usr`
or a full-playback tier switch. Direct portal inspection found both scopes saved but
**Redirect URIs: None**. Registered `https://localhost:8443/callback` and verified the
saved settings display that exact URI and both scopes.
The authenticated SDK test reports that full playback requires a higher application access tier;
an available `playback` checkbox alone does not grant it.

## Local HTTPS test

An isolated SDK probe is prepared in git-ignored `.local/tidal-playback-probe/`.
It uses Auth 1.7.0, Player 0.20.1 and Event Producer 2.6.0, bundled locally with esbuild.
The local certificate was generated with the existing mkcert CA and passed macOS SSL
certificate verification. The server binds only to `127.0.0.1:8443` and serves an explicit
allowlist of public files; certificates, keys and package files are not served.

- Test page: `https://localhost:8443/`
- OAuth callback sent by the probe: `https://localhost:8443/callback`
- Requested permissions: `playback`, `entitlements.read`
- Restart: `npm --prefix .local/tidal-playback-probe start`
- Rebuild: `npm --prefix .local/tidal-playback-probe run build`

The probe initially reproduced error **11102** during authorisation. Correcting the missing
registered callback removed that error and allowed account selection followed by Tidal's
consent screen for the two expected scopes. After the owner approved the grant, Tidal returned
to the callback and the SDK successfully exchanged the authorisation code at
03:40:30 UTC (14:40 Melbourne) on 19 October 2026. The probe displayed **Signed in**, enabled
track loading and retained the signed-in state after a page reload. No client secret was used.

Loaded **Rhyme Dust — MK & Dom Dolla** (`275577007`). The SDK reported actual presentation
**PREVIEW**, actual duration **29.8 s**, preview reason **FULL_REQUIRES_HIGHER_ACCESS_TIER**
and state **PLAYING**, with position advancing. A later observation showed **29.8 s** and
**NOT_PLAYING** at the end of the preview.
This distinguishes the working OAuth flow from the remaining application-tier restriction.
The result does not diagnose the separate S6007 seen in Tidal's own web player.

After portal configuration, connect Tidal on the test page and load a known track link.
The page reports actual presentation, duration and preview reason from the SDK. It requires
`FULL` plus five seconds of advancing playback beyond 30 seconds before reporting full
playback verified. Seeking alone does not satisfy that check. Tokens stay in SDK-managed
browser storage; diagnostics omit tokens, callback queries and stream URLs.

## Authorisation error 11102

The probe uses the SDK's authorisation-code flow with S256 PKCE. Its configured client ID,
callback and scopes are shown above. SDK initialisation replaces persisted client ID and
scopes with the supplied values, so an old stored scope list does not explain this request.
The probe now validates the generated URL before navigation and records safe request metadata
and callback/token-exchange stages in session storage. Reload the page before retrying.
The live browser request was checked against the saved portal configuration on 19 October
2026: client ID and both scopes matched, but the portal had no registered redirect URI.
After saving the exact requested callback, an otherwise equivalent fresh SDK request reached
the consent screen instead of 11102. This confirms the missing callback registration caused
the observed rejection. No SDK request-code change was necessary.

[Tidal discussion 288](https://github.com/orgs/tidal-music/discussions/288) records a confirmed
11102 fix: the registered callback had a trailing slash absent from the request. Exact comparison
is required; this account instead had no callback registered at all.
[Discussion 337](https://github.com/orgs/tidal-music/discussions/337) reports the same generic
code despite an asserted matching callback; it has no answer. The error code alone cannot
establish which setting is wrong or whether full playback is permitted.

## Finding

Replacing the iframe with an authenticated SDK player is technically plausible. OAuth login
alone is not evidence that a developer application can play full tracks. The current manifest
API distinguishes a missing subscription from insufficient application access.

The checked SDK revision is
[`24bae58`](https://github.com/tidal-music/tidal-sdk-web/tree/24bae58f1f43d61c21d06080104a4a24f49b512b).
Its [API schema](https://github.com/tidal-music/tidal-sdk-web/blob/24bae58f1f43d61c21d06080104a4a24f49b512b/packages/api/bin/tidal-api-oas.json)
permits client credentials or user OAuth for `/trackManifests/{id}`. The user branch lists
`playback` and `r_usr`; the scope metadata marks `r_usr` as internal. Manifest responses expose
`FULL` or `PREVIEW`, with separate reasons for subscription, purchase and access-tier restrictions.
The schema alone does not prove an account is denied; the subsequent authenticated probe above
specifically reports an application-tier restriction for the tested track.

A [Tidal maintainer’s response](https://github.com/tidal-music/tidal-sdk-web/issues/133)
confirmed preview-only public SDK access in May 2024. That historical answer is not sufficient
on its own to establish current availability. The current schema is stronger evidence that
application access still needs checking.

## Recommended implementation

1. Register or identify a developer application owned by the user and confirm its full-playback
   entitlement with Tidal. Verify the available scopes and registered HTTPS callback. The
   existing Python device session is not proof of entitlement for a new browser client.
2. Make a small browser proof of concept using the official Auth and Player SDKs. Authenticate
   through authorisation code with PKCE, then give the player the Auth credentials provider.
   Let Auth handle refresh; keep credentials out of query strings, logs and app run events.
3. Verify actual playback beyond 30 seconds and seeking past the preview range. Inspect the
   player’s actual presentation and preview reason, rather than treating successful login as
   success. Test expiry, refresh, revoked login and unavailable tracks.
4. Once entitlement is proven, bundle the SDK and its required dependencies locally. Add an
   isolated Tidal browser adapter and a provider-neutral playback interface. The existing
   frontend currently has no dependencies, so this requires a deliberate build change.
5. Replace the iframe with one persistent player offering play/pause, seeking, elapsed time
   and volume. Move its view between desktop and phone without recreating the playback session.
   Keep review controls underneath and preserve review reconciliation and crate origin.
6. Use the SDK’s normal manifest, DRM and playback-event handling. Check Safari and Chromium
   on the actual HTTPS deployment. Keep catalogue authentication separate unless a
   supported, same-client credential migration is explicitly established.

The [Auth README](https://github.com/tidal-music/tidal-sdk-web/blob/24bae58f1f43d61c21d06080104a4a24f49b512b/packages/auth/README.md)
documents the redirect flow, refresh and same-client credential migration. The
[player resolver](https://github.com/tidal-music/tidal-sdk-web/blob/24bae58f1f43d61c21d06080104a4a24f49b512b/packages/player/src/internal/helpers/playback-info-resolver.ts)
shows manifest resolution and presentation reporting.

## Existing unofficial integration

The installed `tidalapi` library exposes `Track.get_stream()`, which requests a full stream
through `playbackinfopostpaywall` using its existing session. A separate feasibility spike could
check whether that session receives a full, browser-compatible stream. No live stream request
or audio download was made during this investigation.

This is an unofficial legacy integration, not the public SDK route. It would need verification
of account access, stream expiry, format/DRM, browser compatibility and Tidal’s permitted use.
Do not assume its manifest parser’s default `FULL` value proves a full response. Do not expose
the saved refresh token to the frontend or disguise a preview as full playback.

## Next decision

The owned developer client's OAuth flow is verified, but its authenticated playback response
explicitly requires a higher access tier for full playback. Obtain that access from Tidal before
replacing the production player, then repeat the probe's FULL and advancing-playback checks.
Evaluating the unofficial integration would be a separate approach.
