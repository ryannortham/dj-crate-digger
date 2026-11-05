const key = "crate-digger-playback";

export type PlaybackSession = {
  trackId: number;
  time: number;
  playing: boolean;
};

export function readPlaybackSession(): PlaybackSession | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key) || "null");
    if (
      !value ||
      typeof value !== "object" ||
      !("trackId" in value) ||
      !("time" in value) ||
      !("playing" in value)
    )
      return null;
    return typeof value.trackId === "number" &&
      Number.isSafeInteger(value.trackId) &&
      value.trackId > 0 &&
      typeof value.time === "number" &&
      Number.isFinite(value.time) &&
      value.time >= 0 &&
      typeof value.playing === "boolean"
      ? { trackId: value.trackId, time: value.time, playing: value.playing }
      : null;
  } catch {
    return null;
  }
}

export function savePlaybackSession(value: PlaybackSession) {
  try {
    sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Playback remains available when browser storage is disabled.
  }
}
