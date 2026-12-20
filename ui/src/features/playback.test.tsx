import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Track } from "@/lib/types";
import type { LibraryState } from "./library";
import { useTrackSteps } from "@/hooks/use-track-steps";
import {
  PlaybackEntries,
  prepareRecording,
  providerKey,
} from "./playback-source";
import { readPlaybackSession } from "./playback-session";
import { adjacentPlayableTrack } from "./playback-tracks";
import { PlayerBackdrop, PlaybackControls, PlaybackProvider } from "./playback";
import { Toaster, toast } from "@/components/ui/toast";

vi.mock("./player-backdrop", () => ({
  default: ({ playing }: { playing: boolean }) => (
    <div data-testid="mesh" data-moving={playing} />
  ),
}));

afterEach(() => {
  toast.close();
  cleanup();
  vi.restoreAllMocks();
  Reflect.deleteProperty(navigator, "mediaSession");
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

it("explains blocked autoplay and remembers when the hint is disabled", async () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const play = vi
    .spyOn(HTMLMediaElement.prototype, "play")
    .mockRejectedValue(
      new DOMException("Playback requires interaction", "NotAllowedError"),
    );
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            url: "/api/tracks/1/playback?provider=beatport",
            provider: "beatport",
          }),
        ),
    ),
  );
  const track = preloadTrack(1);
  const view = (autoplay: number) => (
    <>
      <Toaster />
      <PlaybackProvider track={track} autoplay={autoplay}>
        <div />
      </PlaybackProvider>
    </>
  );
  const { rerender } = render(view(1));
  expect(
    await screen.findByText("Allow autoplay to resume after refresh."),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("checkbox", { name: "Don’t show again" }));
  expect(localStorage.getItem("crate-digger-hide-autoplay-hint")).toBe("true");
  act(() => {
    toast.close("autoplay-blocked");
  });
  await waitFor(() =>
    expect(
      screen.queryByRole("checkbox", { name: "Don’t show again" }),
    ).not.toBeInTheDocument(),
  );
  // A later blocked attempt still tries playback but does not create another hint.
  rerender(view(2));
  await waitFor(() => expect(play).toHaveBeenCalledTimes(2));
  expect(
    screen.queryByRole("checkbox", { name: "Don’t show again" }),
  ).not.toBeInTheDocument();
});

it("cancels a pending preview when that provider is disabled", async () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  let finish!: (response: Response) => void;
  const fetch = vi.fn(
    () =>
      new Promise<Response>((resolve) => {
        finish = resolve;
      }),
  );
  vi.stubGlobal("fetch", fetch);
  const track: Track = {
    track_id: 7,
    title: "Preview",
    artist: "Producer",
    links: [
      { provider: "beatport", label: "Beatport", playback_mode: "preview" },
    ],
  };
  const { container, rerender } = render(
    <PlaybackProvider track={track} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  const signal = (fetch.mock.calls[0] as unknown as [string, RequestInit])[1]
    .signal;
  rerender(
    <PlaybackProvider track={{ ...track, links: [] }} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  expect(signal?.aborted).toBe(true);
  await act(async () => {
    finish(
      new Response(
        JSON.stringify({
          url: "/api/tracks/7/playback?provider=beatport",
          provider: "beatport",
          label: "Beatport",
          mode: "preview",
        }),
      ),
    );
  });
  expect(container.querySelector("audio")).not.toHaveAttribute("src");
  expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
});

it.each(["broken json", '{"trackId":-1,"time":12,"playing":true}'])(
  "rejects invalid playback session %s",
  (saved) => {
    sessionStorage.setItem("crate-digger-playback", saved);
    expect(readPlaybackSession()).toBeNull();
  },
);

function renderPlayer() {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const track = {
    track_id: 1,
    title: "First track",
    artist: "Producer",
    links: [{ provider: "tidal", url: "https://tidal.com/track/1" }],
  } as Track;
  const library = {
    playbackTracks: [track],
    playbackTrack: track,
  } as LibraryState;
  const workspaceRender = vi.fn();
  function WorkspaceContent() {
    workspaceRender(useTrackSteps());
    return <div>Recommendations</div>;
  }
  const { container } = render(
    <TooltipProvider>
      <PlaybackProvider track={track} autoplay={0}>
        <WorkspaceContent />
        <PlaybackControls library={library} />
      </PlaybackProvider>
    </TooltipProvider>,
  );
  const audio = container.querySelector("audio")!;
  return { container, audio, workspaceRender };
}

it.each(["NaN", "2", "-1"])("resets invalid stored volume %s", (saved) => {
  localStorage.setItem("crate-digger-volume", saved);
  const { audio } = renderPlayer();
  expect(audio.volume).toBe(1);
  expect(localStorage.getItem("crate-digger-volume")).toBe("1");
});

it("updates the playback clock without rendering workspace siblings or replacing audio", () => {
  const { container, audio, workspaceRender } = renderPlayer();
  const renders = workspaceRender.mock.calls.length;
  expect(workspaceRender).toHaveBeenLastCalledWith({
    direction: 1,
    next: undefined,
    previous: undefined,
  });
  expect(screen.queryByText("0:00")).not.toBeInTheDocument();
  Object.defineProperty(audio, "duration", { value: 75, configurable: true });
  fireEvent.loadedMetadata(audio);
  expect(screen.getByText("0:00")).toBeVisible();
  expect(screen.getByText("1:15")).toBeVisible();
  for (const seconds of [1, 2, 3, 12]) {
    audio.currentTime = seconds;
    fireEvent.timeUpdate(audio);
  }
  expect(screen.getByText("0:12")).toBeVisible();
  expect(workspaceRender).toHaveBeenCalledTimes(renders);
  expect(container.querySelector("audio")).toBe(audio);
});

const preloadTrack = (id: number): Track => ({
  track_id: id,
  title: `Track ${id}`,
  artist: "Producer",
  links: [{ provider: "beatport", playback_mode: "preview" }],
});

it("browser play is idempotent and pause cancels pending stream preparation", async () => {
  const handlers = new Map<
    MediaSessionAction,
    MediaSessionActionHandler | null
  >();
  const session = {
    setActionHandler: (
      action: MediaSessionAction,
      handler: MediaSessionActionHandler | null,
    ) => handlers.set(action, handler),
  };
  Object.defineProperty(navigator, "mediaSession", {
    configurable: true,
    get: () => undefined,
  });
  vi.spyOn(navigator, "mediaSession", "get").mockReturnValue(
    session as unknown as MediaSession,
  );
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const play = vi
    .spyOn(HTMLMediaElement.prototype, "play")
    .mockResolvedValue(undefined);
  let finish!: (response: Response) => void;
  const fetch = vi.fn(
    () =>
      new Promise<Response>((resolve) => {
        finish = resolve;
      }),
  );
  vi.stubGlobal("fetch", fetch);
  const { container } = render(
    <PlaybackProvider track={preloadTrack(1)} autoplay={0}>
      <PlayerBackdrop track={preloadTrack(1)} />
    </PlaybackProvider>,
  );
  const audio = container.querySelector("audio")!;
  Object.defineProperty(audio, "paused", { configurable: true, value: false });
  act(() => handlers.get("play")?.({ action: "play" }));
  expect(fetch).not.toHaveBeenCalled();
  Object.defineProperty(audio, "paused", { configurable: true, value: true });
  act(() => handlers.get("play")?.({ action: "play" }));
  expect(fetch).toHaveBeenCalledOnce();
  // The relay has yet to answer and the audio element is still paused.
  const mesh = await screen.findByTestId("mesh");
  expect(mesh).toHaveAttribute("data-moving", "true");
  act(() => handlers.get("pause")?.({ action: "pause" }));
  expect(mesh).toHaveAttribute("data-moving", "false");
  await act(async () =>
    finish(
      new Response(
        JSON.stringify({
          url: "/api/tracks/1/playback?provider=beatport",
          provider: "beatport",
        }),
      ),
    ),
  );
  expect(play).not.toHaveBeenCalled();
  expect(audio).not.toHaveAttribute("src");
});

it("buffers both upcoming tracks and reuses them through a quick skip", async () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  const create = vi
    .fn()
    .mockReturnValueOnce("blob:second")
    .mockReturnValueOnce("blob:third")
    .mockReturnValueOnce("blob:second-replay");
  const revoke = vi.fn();
  vi.stubGlobal(
    "URL",
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke }),
  );
  const fetch = vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "POST")
      return new Response(
        JSON.stringify({
          url: `${url}?provider=beatport`,
          provider: "beatport",
        }),
      );
    return new Response(new Uint8Array([1, 2, 3]), {
      headers: { "Content-Type": "audio/mpeg" },
    });
  });
  vi.stubGlobal("fetch", fetch);
  const first = preloadTrack(1),
    second = preloadTrack(2),
    third = preloadTrack(3),
    fourth = preloadTrack(4);
  const { container, rerender, unmount } = render(
    <PlaybackProvider
      track={first}
      nextTrack={second}
      followingTrack={third}
      autoplay={1}
    >
      <div />
    </PlaybackProvider>,
  );
  const audio = container.querySelector("audio")!;
  await waitFor(() =>
    expect(audio).toHaveAttribute(
      "src",
      "/api/tracks/1/playback?provider=beatport",
    ),
  );
  expect(fetch).toHaveBeenCalledTimes(1);
  Object.defineProperty(audio, "paused", { value: false, configurable: true });
  fireEvent.play(audio);
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(5));
  // Wait for the streaming response to finish buffering, not just its headers.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  Object.defineProperty(audio, "paused", { value: true, configurable: true });
  rerender(
    <PlaybackProvider
      track={second}
      nextTrack={third}
      followingTrack={fourth}
      autoplay={2}
    >
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() => expect(audio).toHaveAttribute("src", "blob:second"));
  expect(container.querySelectorAll("audio")).toHaveLength(1);
  expect(container.querySelector("audio")).toBe(audio);
  expect(fetch).toHaveBeenCalledTimes(5);
  expect(create).toHaveBeenCalledWith(expect.any(Blob));
  Object.defineProperty(audio, "paused", { value: false, configurable: true });
  fireEvent.play(audio);
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(7));
  expect(fetch.mock.calls.slice(5).map(([url]) => url)).toEqual([
    "/api/tracks/4/playback",
    "/api/tracks/4/playback?provider=beatport",
  ]);
  Object.defineProperty(audio, "paused", { value: true, configurable: true });
  rerender(
    <PlaybackProvider track={third} nextTrack={fourth} autoplay={3}>
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() => expect(audio).toHaveAttribute("src", "blob:third"));
  expect(fetch).toHaveBeenCalledTimes(7);
  expect(revoke).toHaveBeenCalledWith("blob:second");
  Object.defineProperty(audio, "paused", { value: false, configurable: true });
  fireEvent.play(audio);
  Object.defineProperty(audio, "paused", { value: true, configurable: true });
  rerender(
    <PlaybackProvider
      track={second}
      nextTrack={third}
      followingTrack={fourth}
      autoplay={4}
    >
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() =>
    expect(audio).toHaveAttribute("src", "blob:second-replay"),
  );
  expect(create.mock.calls[2][0]).toBe(create.mock.calls[0][0]);
  expect(fetch).toHaveBeenCalledTimes(7);
  expect(revoke).toHaveBeenCalledWith("blob:third");
  unmount();
  expect(revoke).toHaveBeenCalledWith("blob:second-replay");
});

it("replays multiple skips from memory and then disk, rechecking changed or expired matches", async () => {
  const entries = new PlaybackEntries();
  const key = providerKey(preloadTrack(1));
  const signal = new AbortController().signal;
  const warm = { blob: new Blob(["audio"]) };
  const read = vi.fn().mockResolvedValue(warm);
  const reusable = vi.fn().mockReturnValue(true);
  const fetch = vi.fn(async (url: string) =>
    Response.json({ url, provider: "beatport" }),
  );
  vi.stubGlobal("fetch", fetch);
  for (let id = 1; id <= 23; id++) {
    entries.set(id, {
      id,
      key,
      controller: new AbortController(),
      result: {
        url: `/api/tracks/${id}/playback`,
        device: { read, reusable, write: vi.fn() },
      },
      warm,
    });
    entries.trim(id, preloadTrack(id - 1), []);
  }
  expect(entries.size).toBe(18);
  for (let id = 22; id >= 1; id--) {
    const replay = await prepareRecording(id, key, [], entries, signal);
    expect(replay.result.url).toBe(`/api/tracks/${id}/playback`);
    expect(replay.entry.warm).toBe(warm);
    entries.set(id, replay.entry);
    entries.trim(id, preloadTrack(id - 1), [
      preloadTrack(id + 1),
      preloadTrack(id + 2),
    ]);
  }
  expect(read).toHaveBeenCalled();
  expect(fetch).not.toHaveBeenCalled();
  await prepareRecording(2, "different", [], entries, signal);
  await prepareRecording(3, key, ["beatport"], entries, signal);
  read.mockResolvedValueOnce(undefined);
  await prepareRecording(23, key, [], entries, signal);
  reusable.mockReturnValue(false);
  await prepareRecording(4, key, [], entries, signal);
  await prepareRecording(22, key, [], entries, signal);
  expect(fetch.mock.calls.map(([url]) => url)).toEqual([
    "/api/tracks/2/playback",
    "/api/tracks/3/playback?exclude=beatport",
    "/api/tracks/23/playback",
    "/api/tracks/4/playback",
    "/api/tracks/22/playback",
  ]);
});

it("bounds partial streams outside the immediate playback window by bytes", () => {
  const entries = new PlaybackEntries();
  const device = { read: vi.fn(), write: vi.fn(), reusable: () => true };
  const controllers = [
    new AbortController(),
    new AbortController(),
    new AbortController(),
  ];
  for (const [id, controller] of controllers.entries()) {
    entries.set(id, {
      id,
      key: "link",
      controller,
      played: true,
      result: { device },
      warm: { replayBytes: 24 * 1024 * 1024 },
    });
  }
  entries.trim(4, undefined, []);
  expect([...entries.keys()]).toEqual([1, 2]);
  expect(controllers[0].signal.aborted).toBe(true);
  entries.clear();
  expect(controllers.every((controller) => controller.signal.aborted)).toBe(
    true,
  );
});

it("cancels stale preparation and reuses a pending request across a natural pause", async () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  const signals: AbortSignal[] = [];
  let finish!: (value: Response) => void;
  const fetch = vi.fn(async (url: string, options?: RequestInit) => {
    if (url === "/api/tracks/1/playback")
      return new Response(
        JSON.stringify({
          url: `${url}?provider=beatport`,
          provider: "beatport",
        }),
      );
    signals.push(options!.signal as AbortSignal);
    return new Promise<Response>((resolve) => {
      finish = resolve;
    });
  });
  vi.stubGlobal("fetch", fetch);
  const first = preloadTrack(1);
  const { container, rerender } = render(
    <PlaybackProvider
      track={first}
      nextTrack={preloadTrack(2)}
      followingTrack={preloadTrack(3)}
      autoplay={1}
    >
      <div />
    </PlaybackProvider>,
  );
  const audio = container.querySelector("audio")!;
  await waitFor(() => expect(audio).toHaveAttribute("src"));
  Object.defineProperty(audio, "paused", { value: false, configurable: true });
  fireEvent.play(audio);
  await waitFor(() => expect(signals).toHaveLength(2));
  rerender(
    <PlaybackProvider track={first} nextTrack={preloadTrack(3)} autoplay={1}>
      <div />
    </PlaybackProvider>,
  );
  await waitFor(() => expect(signals).toHaveLength(2));
  expect(signals[0].aborted).toBe(true);
  expect(signals[1].aborted).toBe(false);
  expect(audio).toHaveAttribute(
    "src",
    "/api/tracks/1/playback?provider=beatport",
  );
  Object.defineProperty(audio, "paused", { value: true, configurable: true });
  fireEvent.pause(audio);
  rerender(
    <PlaybackProvider track={preloadTrack(3)} autoplay={2}>
      <div />
    </PlaybackProvider>,
  );
  await act(async () =>
    finish(
      Response.json({
        url: "/api/tracks/3/playback?provider=beatport",
        provider: "beatport",
      }),
    ),
  );
  await waitFor(() =>
    expect(audio).toHaveAttribute(
      "src",
      "/api/tracks/3/playback?provider=beatport",
    ),
  );
  expect(signals).toHaveLength(2);
});

it.each(["failed", "oversized"])(
  "uses normal playback when next audio is %s",
  async (outcome) => {
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
    const response = new Response(new Uint8Array([1]), {
      headers: { "Content-Length": String(33 * 1024 * 1024) },
    });
    const cancel = vi.spyOn(response.body!, "cancel");
    const fetch = vi.fn(async (url: string, options?: RequestInit) => {
      if (options?.method === "POST")
        return new Response(
          JSON.stringify({
            url: `${url}?provider=beatport`,
            provider: "beatport",
          }),
        );
      if (outcome === "failed") throw new Error("Offline");
      return response;
    });
    vi.stubGlobal("fetch", fetch);
    const first = preloadTrack(1),
      second = preloadTrack(2);
    const { container, rerender } = render(
      <PlaybackProvider track={first} nextTrack={second} autoplay={1}>
        <div />
      </PlaybackProvider>,
    );
    const audio = container.querySelector("audio")!;
    await waitFor(() => expect(audio).toHaveAttribute("src"));
    Object.defineProperty(audio, "paused", {
      value: false,
      configurable: true,
    });
    fireEvent.play(audio);
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(3));
    if (outcome === "oversized") expect(cancel).toHaveBeenCalled();
    Object.defineProperty(audio, "paused", { value: true, configurable: true });
    fireEvent.pause(audio);
    rerender(
      <PlaybackProvider track={second} autoplay={2}>
        <div />
      </PlaybackProvider>,
    );
    await waitFor(() =>
      expect(audio).toHaveAttribute(
        "src",
        "/api/tracks/2/playback?provider=beatport",
      ),
    );
    expect(fetch).toHaveBeenCalledTimes(3);
  },
);

it("skips missing or disabled providers and stops at playable boundaries", () => {
  const tracks: Track[] = [
    { ...preloadTrack(1), links: [] },
    { ...preloadTrack(2), links: [{ provider: "tidal" }] },
    { ...preloadTrack(3), links: [] },
    { ...preloadTrack(4), links: [{ provider: "tidal", playback_mode: null }] },
    preloadTrack(5),
    { ...preloadTrack(6), links: [] },
  ];
  expect(adjacentPlayableTrack(tracks, 2, -1)).toBeUndefined();
  expect(adjacentPlayableTrack(tracks, 2, 1)).toBe(tracks[4]);
  expect(adjacentPlayableTrack(tracks, 5, 1)).toBeUndefined();
  expect(adjacentPlayableTrack(tracks, 5, -1)).toBe(tracks[1]);
});

it("walks the actual listening history without adding duplicate entries on resume", () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const tracks = [preloadTrack(1), preloadTrack(2), preloadTrack(3)];
  const onPrevious = vi.fn();
  const controls = (selected: Track) => (
    <TooltipProvider>
      <PlaybackProvider
        track={selected}
        autoplay={0}
        onPrevious={onPrevious}
        previousInQueue={adjacentPlayableTrack(tracks, selected.track_id, -1)}
        nextTrack={adjacentPlayableTrack(tracks, selected.track_id, 1)}
        onAdvance={vi.fn()}
      >
        <PlaybackControls
          library={
            { playbackTracks: tracks, playbackTrack: selected } as LibraryState
          }
        />
      </PlaybackProvider>
    </TooltipProvider>
  );
  const { container, rerender } = render(controls(tracks[2]));
  const audio = container.querySelector("audio")!;
  const previous = screen.getByRole("button", { name: "Previous track" });
  // A restored selection can be paused partway through a queue.
  fireEvent.click(previous);
  expect(onPrevious).toHaveBeenLastCalledWith(tracks[1]);
  rerender(controls(tracks[1]));
  fireEvent.play(audio);
  fireEvent.click(previous);
  expect(onPrevious).toHaveBeenLastCalledWith(tracks[0]);
  rerender(controls(tracks[0]));
  expect(previous).toBeDisabled();
  fireEvent.play(audio);
  onPrevious.mockClear();
  rerender(controls(tracks[2]));
  fireEvent.play(audio);
  fireEvent.pause(audio);
  fireEvent.play(audio);
  rerender(controls(tracks[1]));
  fireEvent.play(audio);
  fireEvent.click(previous);
  expect(onPrevious).toHaveBeenLastCalledWith(tracks[2]);
  rerender(controls(tracks[2]));
  fireEvent.play(audio);
  fireEvent.click(previous);
  expect(onPrevious).toHaveBeenLastCalledWith(tracks[0]);
  rerender(controls(tracks[0]));
  fireEvent.play(audio);
  expect(previous).toBeDisabled();
  expect(onPrevious).toHaveBeenCalledTimes(2);

  // Skip the middle track while it is still buffering, then step back twice
  // before either returned track has fired a play event.
  const next = screen.getByRole("button", { name: "Next track" });
  fireEvent.click(next);
  rerender(controls(tracks[1]));
  fireEvent.click(next);
  rerender(controls(tracks[2]));
  fireEvent.click(previous);
  expect(onPrevious).toHaveBeenLastCalledWith(tracks[1]);
  rerender(controls(tracks[1]));
  fireEvent.click(previous);
  expect(onPrevious).toHaveBeenLastCalledWith(tracks[0]);
  rerender(controls(tracks[0]));
  expect(previous).toBeDisabled();
});
