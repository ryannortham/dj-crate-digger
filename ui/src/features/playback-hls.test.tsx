import { cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Track } from "@/lib/types";
import { PlaybackProvider } from "./playback";

const harness = vi.hoisted(() => ({
  ready: true,
  engines: [] as {
    destroy: ReturnType<typeof vi.fn>;
    loadSource: ReturnType<typeof vi.fn>;
  }[],
}));

vi.mock("hls.js", () => ({
  default: class {
    static Events = { ERROR: "error", MANIFEST_PARSED: "ready" };
    static isSupported = () => true;
    destroy = vi.fn();
    loadSource = vi.fn();
    callbacks = new Map<string, () => void>();
    constructor() {
      harness.engines.push(this);
    }
    once(name: string, callback: () => void) {
      this.callbacks.set(name, callback);
    }
    on() {}
    attachMedia(element: HTMLAudioElement) {
      element.src = "blob:http://localhost/hls";
      if (harness.ready) this.callbacks.get("ready")?.();
    }
  },
}));

afterEach(() => {
  cleanup();
  harness.engines = [];
  harness.ready = true;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const track: Track = {
  track_id: 7,
  title: "SoundCloud track",
  artist: "Producer",
  links: [{ provider: "soundcloud", playback_mode: "full" }],
};

function prepare() {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            url: "/api/tracks/7/playback?provider=soundcloud",
            provider: "soundcloud",
            label: "SoundCloud",
            mode: "full",
            format: "hls",
          }),
        ),
    ),
  );
}

it("destroys HLS when the provider is disabled and retains the single audio element", async () => {
  prepare();
  const { container, rerender } = render(
    <PlaybackProvider track={track} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() =>
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1),
  );
  const element = container.querySelector("audio");
  expect(harness.engines[0].loadSource).toHaveBeenCalledWith(
    "/api/tracks/7/playback?provider=soundcloud",
  );
  rerender(
    <PlaybackProvider track={{ ...track, links: [] }} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  expect(harness.engines[0].destroy).toHaveBeenCalledTimes(1);
  expect(container.querySelector("audio")).toBe(element);
  expect(element).not.toHaveAttribute("src");
  expect(container.querySelector("iframe")).toBeNull();
});

it("does not start audio when selection changes while the HLS manifest is pending", async () => {
  prepare();
  harness.ready = false;
  const { container, rerender } = render(
    <PlaybackProvider track={track} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() => expect(harness.engines).toHaveLength(1));
  rerender(
    <PlaybackProvider track={null} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  expect(harness.engines[0].destroy).toHaveBeenCalledTimes(1);
  expect(container.querySelector("audio")).not.toHaveAttribute("src");
  expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
});

it("uses browser-native HLS when available", async () => {
  prepare();
  vi.mocked(HTMLMediaElement.prototype.canPlayType).mockReturnValue("probably");
  const { container } = render(
    <PlaybackProvider track={track} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() =>
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1),
  );
  expect(harness.engines).toHaveLength(0);
  expect(container.querySelector("audio")).toHaveAttribute(
    "src",
    "/api/tracks/7/playback?provider=soundcloud",
  );
});
