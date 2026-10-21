import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Track } from "@/lib/types";
import type { LibraryState } from "./library";
import { PlaybackControls, PlaybackProvider } from "./playback";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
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
