import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import * as device from "@/hooks/use-mobile";
import type { Track } from "@/lib/types";
import { Inspector, type LibraryState } from "./library";
import { PlaybackProvider } from "./playback";

beforeEach(() => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.restoreAllMocks();
});

const track: Track = {
  track_id: 1,
  title: "Tune (Maker Remix)",
  artist: "Artist ft. Guest",
  related_tracks: [
    {
      track_id: 2,
      artist: "AC - DC, Friend",
      title: "Record - Extended Mix",
      owned: true,
      links: [{ provider: "tidal", url: "https://tidal.com/track/2" }],
    },
  ],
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

function showInspector(selected = track) {
  const onPerson = vi.fn();
  const play = vi.fn();
  const library = {
    contextView: "queue",
    selected,
    playbackTrack: selected,
    detail: { data: selected, isPending: false },
  } as LibraryState;
  const result = render(
    <TooltipProvider>
      <PlaybackProvider track={null} autoplay={0}>
        <Inspector library={library} onPerson={onPerson} play={play} />
      </PlaybackProvider>
    </TooltipProvider>,
  );
  return { ...result, onPerson, play };
}

it("keeps source titles and related tracks intact and groups people by ID", () => {
  const { container } = showInspector();
  expect(screen.getByRole("heading", { name: /^Sets · 2/ })).toBeVisible();
  expect(
    document.querySelector(".detail-identity .player-artist"),
  ).toHaveTextContent(track.artist);
  const setLink = screen.getByRole("link", {
    name: track.appearances![0].title,
  });
  expect(setLink).toHaveAttribute("href", "https://example.com/set");
  expect(setLink.querySelector("svg")).toBeNull();
  expect(
    screen.queryByText(track.appearances![0].event!),
  ).not.toBeInTheDocument();
  expect(screen.getByText("49 plays on 1001Tracklists")).toBeVisible();
  expect(within(setLink).getByText("10 Oct 2026")).toBeVisible();
  expect(
    screen.getByText(track.related_tracks![0].title).closest("a"),
  ).toBeNull();
  const card = container.querySelector<HTMLElement>(".related-track")!;
  expect(within(card).getByText("AC - DC, Friend")).toBeVisible();
  expect(within(card).getByText("Record - Extended Mix")).toBeVisible();
  expect(screen.queryByText("Chart curator")).not.toBeInTheDocument();
  const credits = container.querySelector<HTMLElement>(".track-credits")!;
  expect(within(credits).getAllByRole("link")).toHaveLength(3);
  expect(screen.getAllByRole("link", { name: "Selector" })).toHaveLength(1);
  const artist = within(credits).getByRole("link", {
    name: "Artist",
  }).parentElement!;
  expect(within(artist).getByText("artist")).toBeVisible();
  expect(within(artist).getByText("selector")).toBeVisible();
  expect(within(credits).getByText("remix")).toBeVisible();
});

it("shows each full set title and its date as one phone link", () => {
  vi.spyOn(device, "useMobile").mockReturnValue(true);
  const stops = [
    {
      kind: "set",
      title:
        "John Summit @ CTRL ESCAPE Tour, TD Garden Boston, United States 2026-10-29",
      recorded_at: "2026-10-29",
      url: "https://example.com/boston",
    },
    {
      kind: "set",
      title:
        "John Summit @ CTRL ESCAPE Tour, Scotiabank Arena Toronto, Canada 2026-10-25",
      recorded_at: "2026-10-25",
      url: "https://example.com/toronto",
    },
  ];
  showInspector({
    ...track,
    appearances: [...stops, { kind: "chart", title: "Chart" }],
  });
  const toggle = screen.getByRole("button", { name: /^Sets · 2/ });
  expect(toggle).toHaveTextContent("Sets · 2");
  expect(toggle).toHaveTextContent("49 plays on 1001Tracklists");
  for (const { title, url, recorded_at } of stops) {
    const link = screen.getByRole("link", { name: title });
    expect(link).toHaveAttribute("href", url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(
      within(link).getByText(title.replace(` ${recorded_at}`, "")),
    ).toBeVisible();
    expect(link).not.toHaveTextContent(recorded_at);
    expect(link.querySelector("svg")).toBeNull();
  }
  expect(screen.getByText("29 Oct 2026")).toBeVisible();
  expect(screen.getByText("25 Oct 2026")).toBeVisible();
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(toggle).toHaveTextContent("49 plays on 1001Tracklists");
  expect(screen.queryByRole("link", { name: stops[0].title })).toBeNull();
});

it("previews three sets and expands in source order, including unlinked titles", () => {
  vi.spyOn(device, "useMobile").mockReturnValue(true);
  const { container } = showInspector({
    ...track,
    appearances: [
      { kind: "set", title: "DJ One @ Club Night" },
      { kind: "set", title: "DJ One @ Festival" },
      {
        kind: "set",
        title: "An untitled recording",
        url: "http://example.com/set",
      },
      { kind: "set", title: "DJ One @ Encore" },
    ],
    facts: {
      signals: [
        { label: "1001tracklists plays", value: 0 },
        { label: "Unavailable", value: null },
        { label: "Mentions", value: 5 },
      ],
    },
  });
  const sets = container.querySelector<HTMLElement>(".fact-section")!;
  expect(sets).toHaveTextContent("Sets · 4");
  expect(sets).toHaveTextContent("0 plays on 1001Tracklists");
  expect(sets).toHaveTextContent("5 Mentions");
  expect(sets).not.toHaveTextContent("Unavailable");
  const panel = within(sets);
  expect(panel.getAllByRole("listitem")).toHaveLength(3);
  expect(panel.queryByText("DJ One @ Encore")).toBeNull();
  fireEvent.click(panel.getByRole("button", { name: "Show all 4" }));
  expect(panel.queryByRole("button", { name: /Show all/ })).toBeNull();
  expect(panel.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
    "DJ One @ Club Night",
    "DJ One @ Festival",
    "An untitled recording",
    "DJ One @ Encore",
  ]);
  expect(within(sets).queryByRole("link")).toBeNull();
  expect(sets.querySelector(".mobile-row-status")).toBeNull();
});

it("does not infer global plays from a single local set", () => {
  vi.spyOn(device, "useMobile").mockReturnValue(true);
  showInspector({
    ...track,
    facts: { sets: 1 },
    appearances: [{ kind: "set", title: "Late Night Radio" }],
  });
  const toggle = screen.getByRole("button", { name: "Sets · 1" });
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByText("Late Night Radio")).toBeVisible();
  expect(screen.queryByText(/plays on/i)).toBeNull();
});

it("previews related tracks without limiting the playback queue", () => {
  const related = Array.from({ length: 4 }, (_, i) => ({
    ...track.related_tracks![0],
    track_id: i + 2,
    title: `Track ${i + 1}`,
  }));
  const { play } = showInspector({ ...track, related_tracks: related });
  expect(
    screen.getByRole("button", { name: "Related tracks · 4" }),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Play Track 4" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Play Track 3" }));
  expect(play).toHaveBeenCalledWith(related[2], related);
  fireEvent.click(screen.getByRole("button", { name: "Show all 4" }));
  fireEvent.click(screen.getByRole("button", { name: "Play Track 4" }));
  expect(play).toHaveBeenLastCalledWith(related[3], related);
});

it("opens each person record without a preference dialog", () => {
  const { onPerson } = showInspector();
  for (const [name, id] of [
    ["Artist", 7],
    ["Maker", 8],
    ["Selector", 9],
  ] as const) {
    for (const link of screen.getAllByRole("link", { name })) {
      expect(link).toHaveAttribute("href", `?view=people&person=${id}`);
      fireEvent.click(link);
      expect(onPerson).toHaveBeenLastCalledWith(id);
    }
  }
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("collapses sections independently while keeping track identity and the related-tracks hint available", () => {
  showInspector();
  const sets = screen.getByRole("button", { name: /^Sets · 2/ });
  fireEvent.click(sets);
  expect(sets).toHaveAttribute("aria-expanded", "false");
  expect(
    screen.queryByRole("link", { name: track.appearances![0].title }),
  ).toBeNull();
  expect(sets).toHaveTextContent("49 plays on 1001Tracklists");
  expect(screen.getAllByRole("link", { name: "Artist" })).toHaveLength(2);

  for (const title of [
    "Credits · 3",
    "Related tracks · 1",
    "Charts and playlists · 1",
  ]) {
    const trigger = screen.getByRole("button", { name: title });
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(sets).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
  }
  const related = screen.getByRole("button", { name: "Related tracks · 1" });
  fireEvent.click(related);
  expect(
    screen.getByRole("button", { name: "About related tracks" }),
  ).toBeVisible();
  expect(screen.getByRole("heading", { name: track.title })).toBeVisible();
  expect(
    document.querySelector(".detail-identity .player-artist"),
  ).toHaveTextContent(track.artist);
  fireEvent.click(sets);
  expect(screen.getByText("49 plays on 1001Tracklists")).toBeVisible();
});
