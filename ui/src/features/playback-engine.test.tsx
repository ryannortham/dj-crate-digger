import { act, cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { providerLinksFor } from "@/lib/providers";
import type { Track } from "@/lib/types";
import { isPlayable } from "./playback-tracks";
import { PlaybackProvider } from "./playback";
import { managedPlayers } from "./playback-engine";
import { readPlaybackSession } from "./playback-session";
import { describePlayback } from "./playback-source";

afterEach(() => {
  cleanup();
  managedPlayers.delete(link.provider);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "mediaSession");
  sessionStorage.clear();
});

const link = {
  provider: "new-catalogue",
  playback_mode: "full" as const,
  url: "https://example.test/album",
};
const track: Track = {
  track_id: 5,
  title: "Future",
  artist: "Someone",
  links: [link],
};
const result = {
  provider: link.provider,
  format: "managed",
  media_id: "song.42",
  track_id: 5,
};

it("admits registered formats only and keeps all providers pinned to the selected recording", () => {
  expect(isPlayable(track)).toBe(true);
  expect(providerLinksFor([link, link])).toEqual([link]);
  expect(() => describePlayback(result, [link], 5)).toThrow("Invalid playback");
  managedPlayers.set(link.provider, { open: vi.fn() });
  expect(describePlayback(result, [link], 5).provider).toBe(link.provider);
  expect(() => describePlayback(result, [link], 6)).toThrow("Invalid playback");
  expect(() =>
    describePlayback(
      { ...result, url: "https://example.test/stream" },
      [link],
      5,
    ),
  ).toThrow("Invalid playback");
});

it("drives a registered external transport through the same controls, progress and queue", async () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const actions = new Map<string, (event?: object) => void>();
  Object.defineProperty(navigator, "mediaSession", {
    configurable: true,
    value: {
      setActionHandler: (name: string, handler: () => void) =>
        actions.set(name, handler),
    },
  });
  const fetch = vi.fn(async () => Response.json(result));
  vi.stubGlobal("fetch", fetch);
  class Remote extends EventTarget {
    currentTime = 0;
    duration = 130;
    paused = true;
    ended = false;
    error = null;
    volume = 1;
    muted = false;
    async play() {
      this.paused = false;
      this.dispatchEvent(new Event("play"));
    }
    pause() {
      this.paused = true;
      this.dispatchEvent(new Event("pause"));
    }
  }
  const media = new Remote();
  const destroy = vi.fn(() => media.pause());
  const end = vi.fn();
  const open = vi.fn(() => ({ media, destroy }));
  managedPlayers.set(link.provider, { open });
  const { container, rerender } = render(
    <PlaybackProvider track={track} autoplay={1} onAdvance={end}>
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() => expect(media.paused).toBe(false));
  expect(open).toHaveBeenCalledWith(expect.objectContaining({ result }));
  expect(container.querySelector("audio")).not.toHaveAttribute("src");
  act(() => actions.get("seekto")!({ seekTime: 42 }));
  expect(media.currentTime).toBe(42);
  act(() => actions.get("pause")!());
  expect(readPlaybackSession()).toEqual({
    trackId: 5,
    time: 42,
    playing: false,
  });
  act(() => actions.get("play")!());
  expect(media.paused).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(1);
  act(() => {
    media.ended = true;
    media.dispatchEvent(new Event("ended"));
  });
  expect(end).toHaveBeenCalledTimes(1);
  rerender(
    <PlaybackProvider track={null} autoplay={1} onAdvance={end}>
      <div />
    </PlaybackProvider>,
  );
  expect(destroy).toHaveBeenCalledTimes(1);
  act(() => {
    media.dispatchEvent(new Event("ended"));
  });
  expect(end).toHaveBeenCalledTimes(1);
});
