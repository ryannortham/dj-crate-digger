import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SettingsIndex } from "@/features/compact-settings";
import { PlaybackProvider } from "@/features/playback";
import { PhoneTrackRow } from "./library-track-row";
import { MobileListRow, MobileRowContent } from "./mobile-list-row";
import { ListLoading } from "./shared";
import { TooltipProvider } from "./ui/tooltip";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("replaces the list indicator with one focusable portrait row", () => {
  const select = vi.fn();
  const { container, rerender } = render(
    <ListLoading label="Loading artists" />,
  );
  expect(screen.getByRole("status", { name: "Loading artists" })).toBeVisible();
  expect(container.querySelector("button, [tabindex]")).toBeNull();

  rerender(
    <MobileListRow
      variant="portrait"
      leading={<span aria-hidden="true">EB</span>}
      trailing={<time>13 Dec</time>}
      aria-label="View last dig for Eli Brown"
      aria-pressed
      onClick={select}
    >
      <strong>Eli Brown</strong>
      <span>3 recommended</span>
    </MobileListRow>,
  );
  const row = screen.getByRole("button", {
    name: "View last dig for Eli Brown",
    pressed: true,
  });
  expect(screen.queryByRole("status")).toBeNull();
  expect(row).toHaveTextContent("3 recommended");
  fireEvent.click(screen.getByText("13 Dec"));
  expect(select).toHaveBeenCalledOnce();
});

it("navigates from a Settings icon row without exposing the chevron", () => {
  const navigate = vi.fn();
  render(
    <SettingsIndex
      navigate={navigate}
      options={[["connections", "Connections"]]}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Connections" }));
  expect(navigate).toHaveBeenCalledWith("connections");
});

it("keeps playback separate from opening a track with a verdict", () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const play = vi.fn();
  const inspect = vi.fn();
  render(
    <TooltipProvider>
      <PlaybackProvider track={null} autoplay={0}>
        <PhoneTrackRow
          track={{
            track_id: 1,
            title: "Diggy",
            artist: "Sammy Virji",
            links: [{ provider: "beatport", playback_mode: "preview" }],
            verdict: "up",
          }}
          play={play}
          inspect={inspect}
        />
      </PlaybackProvider>
    </TooltipProvider>,
  );
  const playback = screen.getByRole("button", { name: "Play Diggy" });
  const details = screen.getByRole("button", { name: "Track details: Diggy" });
  expect(details).not.toContainElement(playback);
  expect(playback).toHaveTextContent("Sammy Virji");
  expect(playback).not.toHaveTextContent(/Preview|·/);
  fireEvent.click(screen.getByText("Diggy"));
  expect(play).toHaveBeenCalledOnce();
  expect(inspect).not.toHaveBeenCalled();
  fireEvent.click(details);
  expect(inspect).toHaveBeenCalledOnce();
  expect(play).toHaveBeenCalledOnce();
});

it("allows actions without navigation and labels an existing disclosure", () => {
  const { container } = render(
    <>
      <MobileListRow variant="cover" leading={<span />} chevron={false}>
        Play track
      </MobileListRow>
      <details>
        <summary data-mobile-trigger>
          <MobileRowContent
            leading={<span />}
            subtitle="Music source"
            trailing="Linked"
          >
            Collection
          </MobileRowContent>
        </summary>
      </details>
    </>,
  );
  expect(
    screen
      .getByRole("button", { name: "Play track" })
      .querySelector(".mobile-row-chevron"),
  ).toBeNull();
  const summary = container.querySelector("summary");
  expect(summary).toHaveTextContent("Music source");
  expect(summary).toHaveTextContent("Linked");
  expect(container.querySelectorAll("button")).toHaveLength(1);
});
