# Playback sessions

The library owns the queue, including filters, pagination and review exclusions.
`PlaybackProvider` in `ui/src/features/playback.tsx` owns the active session, history,
transport controls, saved position and browser media session. A buffered handoff and
a native end both advance through the same queue action. A provider must never
advance a separate playlist.

## Startup and timing

On Play, the server checks the enabled provider and saved match. For Tidal and Beatport
it resolves the media location once and waits for the browser's GET to open the audio.
The server keeps up to three file openers in memory for 60 seconds, keyed by provider,
account credentials and recording. The initial GET and later byte ranges still check
authorisation and the saved match. A failed open evicts that location. SoundCloud reuses
the prepared playlist through the existing HLS cache.

For a progressive AAC file with its index at the end, the browser can request the index
while the original stream continues. The range must match the requested position and
file length. If the index exceeds 2 MiB or the range fails or takes over three seconds,
the player continues reading sequentially. Standalone native
playback uses the browser's own buffering and range handling.

To inspect the last successful start, run this in the browser console after pressing Play.

```js
performance.getEntriesByName("crate-digger:playback-start").at(-1)
```

`duration` measures milliseconds from the Play action to the browser's first `playing`
event. This includes waiting for audio to become playable. Hardware output latency,
mute and silence in the recording are outside this measurement. The entry's `detail`
includes the provider and whether the player started cold, reused preparation, used
preloaded media, read the device cache (`cached`) or resumed an open session. The three
intervals are `prepareMs` through source selection, `openMs` through player setup, and
`bufferMs` from setup to playback.
They include any retries. A continuous handoff or rebuffer does not start a new timer.
The entry stays in the current page, without track names, media URLs or server telemetry.

## Adding a source

Register the provider through the existing integration registry. Return a stored
match and declare `playback_mode` as `full` or `preview`. A disabled match has a null
mode. Selection, exclusions, matching equivalent recordings and fallback stay in
`Services.tracks_playback`. Preparation requires the same authentication as playback.

- For a relayed file, implement `FilePlaybackSource` to separate resolution from opening.
  Return a server-only `PreparedFile` and a credential fingerprint for reuse.
  A simple `PlaybackSource` still supports a one-byte probe. Report the verified codec on
  `PlaybackResponse`. The file engine recognises MP3 and progressive AAC-LC in MP4.
- For segmented audio, implement `HLSPlaybackSource`. Pin every resource to its
  recording and provider. Declare `format="hls"` and `codec="aac"` for AAC playlists.
  The timeline accepts finite, continuous audio with an AAC fMP4 initialisation
  segment or ADTS frames. Other playlists use native HLS or hls.js when possible.
- For a provider-owned player, implement `ManagedPlaybackSource.playback_id` and
  register an adapter under the same provider name in `managedPlayers` in
  `ui/src/features/playback-engine.ts`. Return a public catalogue identifier only.
  The server does not proxy that audio. No live SDK integration ships with this path.

An adapter's `open` receives an abort signal, the prepared recording and the start
position. Return a transport and a `destroy` function. Report playback, timing,
volume, end and error events through the transport. Destroy must stop playback
and release listeners. Honour cancellation during setup. Keep provider credentials
and signed media locations out of preparation responses. Review provider terms and
the service's authentication requirements before enabling an SDK.

## Continuity and limits

The browser switches supported formats with Media Source Extensions. It keeps a
single audio element and uses track-relative times for seeking, display and restore.
When playback starts, the player prepares the next two playable tracks in parallel.
Only the first joins the timeline. The second stays in memory for a quick skip
and moves up when the queue advances. Each file is limited to 32 MiB. Each HLS
preload uses at most 4 MiB for playlists, initialisation data and three media
segments. The player fetches the rest after the handoff.

For replay, the browser retains up to 32 MiB of encoded audio per current and
previous track in memory. A file opened through Media Source Extensions can replay
its buffered start and continue the same download. Larger files fall back to a
fresh stream. HLS reuses its buffered prefix and requests missing segments on
activation. Native playback can reuse a preloaded file, but the browser owns
the bytes of a directly opened URL. The seek slider previews movement and seeks on release.
Forward seeks wait for the current stream to catch up. If the browser evicts earlier frames,
the player rebuilds the timeline from the encoded buffer where available. A seek outside
retained audio can still require streaming.

## Mobile playback cache

On secure mobile pages the player requests a cache key during the normal authenticated
preparation POST. The server derives it from the instance key, track, matched recording,
provider credential fingerprint, mode, format and codec. A change to any of these means a
miss. An in-memory preload can still be claimed without a second POST. A skip during a
bounded file preload can start reading the same response before the file finishes.

For mobile recordings with a cache key, the player keeps up to 16 more recent entries
within a shared 48 MiB audio allowance outside the current, previous and two upcoming
tracks. Partially played files and HLS segments can resume from this history. Moving in
either direction refreshes the selected track's place in the history.

When the player releases audio from memory, it retains up to 128 recent preparations
for the current owner session. For 30 minutes from preparation, a matching source can
reopen a complete recording from IndexedDB without another preparation request.
A changed link, provider exclusion, expired preparation or missing recording requires
normal preparation. Reloading the app drops all in-memory preparations.

IndexedDB holds encrypted complete files and complete supported AAC HLS recordings up to
32 MiB each. Stored HLS contains audio parts and timing information only. The player keeps
keys in memory and checks the authenticated ciphertext before playback. Native URL playback,
managed players, partial audio, files without a known size and oversized files can still
require another transfer. Fast skips can leave an incomplete recording.

The player automatically limits storage to 256 MiB per origin and evicts the least
recently used entries first. The browser may reclaim space under storage pressure.
A blocked database, missing entry, decryption failure or quota error falls back to normal
streaming. Sign-out and detected session expiry clear the device cache.

## Fallbacks

A standalone engine or an unsupported format change can replace the browser's
underlying player. A managed SDK may also require a user gesture. Continuous
background listening depends on the browser, operating system and player.

Use generated fixtures for development. The mixed playback journey in
`tests/test_web_playback.py` checks source identity, seek, pause, preload bounds and
the final stop. `ui/src/features/playback-engine.test.tsx` exercises an independent
transport. For device acceptance, lock an Android phone during playback in the
installed Chrome app and let several mixed-provider tracks finish naturally.
Check audio beyond the first few seconds of each track, lock-screen controls,
metadata, an intentional pause and the end of the queue. A hidden desktop tab
cannot establish physical lock-screen behaviour.
