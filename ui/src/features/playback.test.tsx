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
import { PlaybackControls, PlaybackProvider } from "./playback";
import { Toaster, toast } from "@/components/ui/toast";

afterEach(() => {
  toast.close();
  cleanup();
  vi.restoreAllMocks();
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
  const track: Track = {
    track_id: 1,
    title: "Track 1",
    artist: "Producer",
    links: [{ provider: "beatport", playback_mode: "preview" }],
  };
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
    await screen.findByText("Enable browser autoplay to resume after refresh."),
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

it("updates the playback clock without rendering workspace siblings or replacing audio", () => {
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
  const library = { tracks: [track], selected: track } as LibraryState;
  const workspaceRender = vi.fn();
  function WorkspaceContent() {
    workspaceRender();
    return <div>Recommendations</div>;
  }
  const { container } = render(
    <TooltipProvider>
      <PlaybackProvider track={track} autoplay={0}>
        <WorkspaceContent />
        <PlaybackControls library={library} navigate={() => {}} />
      </PlaybackProvider>
    </TooltipProvider>,
  );
  const audio = container.querySelector("audio")!;
  const renders = workspaceRender.mock.calls.length;
  for (const seconds of [1, 2, 3, 12]) {
    audio.currentTime = seconds;
    fireEvent.timeUpdate(audio);
  }
  expect(screen.getByText("0:12")).toBeVisible();
  expect(workspaceRender).toHaveBeenCalledTimes(renders);
  expect(container.querySelector("audio")).toBe(audio);
});
