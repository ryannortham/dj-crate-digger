import { useEffect, useRef } from "react";
import { artworkUrl } from "@/components/artwork";
import type { Track } from "@/lib/types";

interface SessionPlayback {
  track: Track | null;
  available: boolean;
  playing: boolean;
  time: number;
  duration: number;
  play: () => void;
  pause: () => void;
  seek: (time: number) => void;
  previous?: () => void;
  next?: () => void;
}

export function useMediaSession(playback: SessionPlayback) {
  const latest = useRef(playback);
  useEffect(() => {
    latest.current = playback;
  });
  const active = playback.available && !!playback.track;
  const hasPrevious = !!playback.previous;
  const hasNext = !!playback.next;
  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const session = navigator.mediaSession;
    const seek = (time: number) => {
      const current = latest.current;
      if (current.duration > 0)
        current.seek(Math.max(0, Math.min(time, current.duration)));
    };
    const handlers: Partial<
      Record<MediaSessionAction, MediaSessionActionHandler>
    > = {
      play: () => latest.current.play(),
      pause: () => latest.current.pause(),
      seekto: (event) => {
        if (event.seekTime !== undefined) seek(event.seekTime);
      },
      seekbackward: (event) =>
        seek(latest.current.time - (event.seekOffset ?? 10)),
      seekforward: (event) =>
        seek(latest.current.time + (event.seekOffset ?? 10)),
      ...(hasPrevious
        ? { previoustrack: () => latest.current.previous?.() }
        : {}),
      ...(hasNext ? { nexttrack: () => latest.current.next?.() } : {}),
    };
    const actions = Object.keys(handlers) as MediaSessionAction[];
    for (const action of actions) {
      try {
        session.setActionHandler(action, active ? handlers[action]! : null);
      } catch {
        // Browsers can expose Media Session without supporting every action.
      }
    }
    return () => {
      for (const action of actions) {
        try {
          session.setActionHandler(action, null);
        } catch {
          // Unsupported actions also reject removal in some browsers.
        }
      }
    };
  }, [active, hasPrevious, hasNext]);

  const track = active ? playback.track : null;
  useEffect(() => {
    if (!("mediaSession" in navigator) || typeof MediaMetadata === "undefined")
      return;
    const links = track?.links || track?.facts?.links || [];
    const cover =
      links.map((link) => artworkUrl(link.artwork_url)).find(Boolean) ||
      links
        .flatMap((link) => link.fallback_artwork || [])
        .map((image) => artworkUrl(image.url))
        .find(Boolean);
    navigator.mediaSession.metadata = track
      ? new MediaMetadata({
          title: track.title,
          artist: track.artist,
          artwork: cover ? [{ src: cover }] : [],
        })
      : null;
    return () => {
      navigator.mediaSession.metadata = null;
    };
  }, [track]);

  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const session = navigator.mediaSession;
    session.playbackState = active
      ? playback.playing
        ? "playing"
        : "paused"
      : "none";
    if (session.setPositionState) {
      if (active && playback.duration > 0 && Number.isFinite(playback.duration))
        session.setPositionState({
          duration: playback.duration,
          position: Math.max(0, Math.min(playback.time, playback.duration)),
          playbackRate: 1,
        });
      else session.setPositionState();
    }
  }, [active, playback.playing, playback.time, playback.duration]);
  useEffect(
    () => () => {
      if (!("mediaSession" in navigator)) return;
      navigator.mediaSession.playbackState = "none";
      navigator.mediaSession.setPositionState?.();
    },
    [],
  );
}
