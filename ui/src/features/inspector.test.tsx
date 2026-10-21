import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Track } from "@/lib/types";
import { Inspector, type LibraryState } from "./library";

afterEach(cleanup);

const track: Track = {
  track_id: 1,
  title: "Tune (Maker Remix)",
  artist: "Artist ft. Guest",
  facts: {
    credits: [
      { person_id: 7, name: "Artist", role: "artist" },
      { person_id: 8, name: "Maker", role: "remix" },
    ],
    signals: [{ label: "1001tracklists plays", value: 49 }],
    co_played_owned: ["AC - DC, Friend - Record - Extended Mix"],
    genres: ["House"],
    charts: ["Weekly chart"],
  },
  appearances: [
    {
      kind: "set",
      title: "Artist & Selector - Radio 001 2026-10-10",
      event: "Shortened event must not replace title",
      url: "https://example.com/set",
      recorded_at: "2026-10-10",
      curator_people: [
        { person_id: 7, name: "Artist" },
        { person_id: 9, name: "Selector" },
      ],
    },
    {
      kind: "set",
      title: "Another set",
      url: "https://example.com/another-set",
      curator_people: [{ person_id: 9, name: "Selector" }],
    },
    {
      kind: "chart",
      title: "Chart",
      curator_people: [{ person_id: 10, name: "Chart curator" }],
    },
  ],
};

function showInspector() {
  const onPerson = vi.fn();
  const library = {
    selected: track,
    detail: { data: track, isPending: false },
  } as LibraryState;
  const result = render(
    <TooltipProvider>
      <Inspector library={library} onPerson={onPerson} />
    </TooltipProvider>,
  );
  return { ...result, onPerson };
}

it("keeps source titles and related tracks intact and groups people by ID", () => {
  const { container } = showInspector();
  expect(screen.getByRole("heading", { name: "Related sets" })).toBeVisible();
  expect(screen.getByText(track.artist)).toBeVisible();
  const setLink = screen.getByRole("link", {
    name: track.appearances![0].title,
  });
  expect(setLink).toHaveAttribute("href", "https://example.com/set");
  expect(setLink.querySelector("svg")).toBeNull();
  expect(
    screen.queryByText(track.appearances![0].event!),
  ).not.toBeInTheDocument();
  expect(screen.getByText("1001tracklists plays: 49")).toBeVisible();
  expect(
    screen.getByText(track.facts!.co_played_owned![0]).closest("a"),
  ).toBeNull();
  expect(screen.queryByText("Chart curator")).not.toBeInTheDocument();
  const credits = container.querySelector(".track-credits")! as HTMLElement;
  expect(within(credits).getAllByRole("link")).toHaveLength(3);
  expect(screen.getAllByRole("link", { name: "Selector" })).toHaveLength(1);
  const artist = screen.getByRole("link", {
    name: "Artist",
  }).parentElement!;
  expect(within(artist).getByText("artist")).toBeVisible();
  expect(within(artist).getByText("selector")).toBeVisible();
  expect(within(credits).getByText("remix")).toBeVisible();
});

it("opens each person record without a preference dialog", () => {
  const { onPerson } = showInspector();
  for (const [name, id] of [
    ["Artist", 7],
    ["Maker", 8],
    ["Selector", 9],
  ] as const) {
    const link = screen.getByRole("link", { name });
    expect(link).toHaveAttribute("href", `?view=people&person=${id}`);
    fireEvent.click(link);
    expect(onPerson).toHaveBeenLastCalledWith(id);
  }
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("collapses sections independently while keeping track identity and the related-tracks hint available", () => {
  showInspector();
  const sets = screen.getByRole("button", { name: "Related sets" });
  fireEvent.click(sets);
  expect(sets).toHaveAttribute("aria-expanded", "false");
  expect(
    screen.queryByRole("link", { name: track.appearances![0].title }),
  ).toBeNull();
  expect(screen.queryByText("1001tracklists plays: 49")).toBeNull();
  expect(screen.getByRole("link", { name: "Artist" })).toBeVisible();

  for (const title of [
    "Credits",
    "Related tracks",
    "Set genres",
    "Charts and playlists",
  ]) {
    const trigger = screen.getByRole("button", { name: title });
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(sets).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
  }
  const related = screen.getByRole("button", { name: "Related tracks" });
  fireEvent.click(related);
  expect(
    screen.getByRole("button", { name: "About related tracks" }),
  ).toBeVisible();
  expect(screen.getByRole("heading", { name: track.title })).toBeVisible();
  expect(screen.getByText(track.artist)).toBeVisible();
  fireEvent.click(sets);
  expect(screen.getByText("1001tracklists plays: 49")).toBeVisible();
});
