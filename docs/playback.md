# Playback sessions

The library owns the queue, including filters, pagination and review exclusions.
`PlaybackProvider` in `ui/src/features/playback.tsx` owns the active session, history,
transport controls, saved position and browser media session. A buffered handoff and
a native end both advance through the same queue action. A provider must never
advance a separate playlist.

## Adding a source

Register the provider through the existing integration registry. Return a stored
match and declare `playback_mode` as `full` or `preview`. A disabled match has a null
mode. Selection, exclusions, matching equivalent recordings and fallback stay in
`Services.tracks_playback`. Preparation requires the same authentication as playback.

- For a relayed file, implement `PlaybackSource`. Report the verified codec on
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
segments. The player fetches the rest after the handoff. Buffer pressure releases
played audio. Seeking into evicted data can require reopening the selected stream.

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
