import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useMediaSession } from "./media-session";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  Reflect.deleteProperty(navigator, "mediaSession");
  vi.unstubAllGlobals();
});

function setup() {
  // jsdom does not implement Media Session.
  Object.defineProperty(navigator, "mediaSession", {
    configurable: true,
    get: () => undefined,
  });

  const handlers = new Map<
    MediaSessionAction,
    MediaSessionActionHandler | null
  >();
  const session = {
    metadata: null,
    playbackState: "none",
    setPositionState: vi.fn(),
    setActionHandler: vi.fn(
      (
        action: MediaSessionAction,
        handler: MediaSessionActionHandler | null,
      ) => {
        handlers.set(action, handler);
      },
    ),
  };
  vi.spyOn(navigator, "mediaSession", "get").mockReturnValue(
    session as unknown as MediaSession,
  );
  vi.stubGlobal(
    "MediaMetadata",
    class {
      constructor(data: MediaMetadataInit) {
        Object.assign(this, data);
      }
    },
  );
  const playback = {
    track: {
      track_id: 1,
      title: "Track",
      artist: "Artist",
      links: [
        {
          provider: "tidal",
          artwork_url: "https://resources.tidal.com/cover.jpg",
        },
      ],
    },
    available: true,
    playing: false,
    time: 12,
    duration: 60,
    play: vi.fn(),
    pause: vi.fn(),
    seek: vi.fn(),
    previous: vi.fn(),
    next: vi.fn(),
  };
  return { handlers, session, playback };
}

it("publishes metadata, state and position and clears them on unmount", () => {
  const { session, playback } = setup();
  const { rerender, unmount } = renderHook(useMediaSession, {
    initialProps: playback,
  });
  expect(session.metadata).toMatchObject({
    title: "Track",
    artist: "Artist",
    artwork: [{ src: "https://resources.tidal.com/cover.jpg" }],
  });
  expect(session.playbackState).toBe("paused");
  expect(session.setPositionState).toHaveBeenLastCalledWith({
    duration: 60,
    position: 12,
    playbackRate: 1,
  });
  rerender({ ...playback, playing: true, time: 20 });
  expect(session.playbackState).toBe("playing");
  expect(session.setPositionState).toHaveBeenLastCalledWith({
    duration: 60,
    position: 20,
    playbackRate: 1,
  });
  unmount();
  expect(session.metadata).toBeNull();
  expect(session.playbackState).toBe("none");
  expect(session.setPositionState).toHaveBeenLastCalledWith();
});

it("routes actions to current callbacks, clamps seeks and removes unavailable navigation", () => {
  const { handlers, playback, session } = setup();
  const { rerender } = renderHook(useMediaSession, { initialProps: playback });
  const invoke = (action: MediaSessionAction, extra = {}) =>
    act(() => handlers.get(action)?.({ action, ...extra }));
  invoke("play");
  invoke("pause");
  invoke("nexttrack");
  invoke("previoustrack");
  expect(playback.play).toHaveBeenCalledOnce();
  expect(playback.pause).toHaveBeenCalledOnce();
  expect(playback.next).toHaveBeenCalledOnce();
  expect(playback.previous).toHaveBeenCalledOnce();
  invoke("seekto", { seekTime: 100 });
  expect(playback.seek).toHaveBeenLastCalledWith(60);
  invoke("seekbackward", { seekOffset: 30 });
  expect(playback.seek).toHaveBeenLastCalledWith(0);
  const seek = vi.fn();
  rerender({ ...playback, time: 40, seek });
  invoke("seekforward");
  expect(seek).toHaveBeenLastCalledWith(50);
  rerender({ ...playback, available: false });
  expect(handlers.get("nexttrack")).toBeNull();
  expect(handlers.get("play")).toBeNull();
  expect(session.metadata).toBeNull();
  expect(session.playbackState).toBe("none");
});

it("tolerates unsupported actions and missing optional position support", () => {
  const { playback, session } = setup();
  session.setActionHandler.mockImplementation(() => {
    throw new DOMException("Unsupported", "NotSupportedError");
  });
  Object.assign(session, { setPositionState: undefined });
  const { unmount } = renderHook(useMediaSession, { initialProps: playback });
  expect(session.playbackState).toBe("paused");
  expect(() => unmount()).not.toThrow();
});

it("leaves playback usable when Media Session is absent", () => {
  const { playback } = setup();
  vi.restoreAllMocks();
  Reflect.deleteProperty(navigator, "mediaSession");
  expect(() =>
    renderHook(useMediaSession, { initialProps: playback }),
  ).not.toThrow();
});
