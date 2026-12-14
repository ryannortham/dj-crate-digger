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
  expect(screen.getByRole("heading", { name: "Related sets" })).toBeVisible();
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
  expect(container.querySelector(".profile-metadata")).toHaveTextContent(
    "1001tracklists plays:49",
  );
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

it("groups neighbouring tour stops on phones and keeps each source link and date", () => {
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
  const toggle = screen.getByRole("button", { name: /^Related sets/ });
  expect(toggle).toHaveTextContent("Related sets · 2");
  expect(toggle).toHaveTextContent("49 plays on 1001Tracklists");
  expect(screen.getByRole("heading", { name: "John Summit" })).toBeVisible();
  expect(
    screen.getByRole("heading", { name: "CTRL ESCAPE Tour" }),
  ).toBeVisible();
  const links = stops.map(({ title, url }) => {
    const link = screen.getByRole("link", { name: title });
    expect(link).toHaveAttribute("href", url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).not.toHaveTextContent("CTRL ESCAPE Tour");
    return link;
  });
  expect(links[0]).toHaveTextContent(
    /TD Garden Boston.*29 Oct 2026.*United States/,
  );
  expect(links[1]).toHaveTextContent(
    /Scotiabank Arena Toronto.*25 Oct 2026.*Canada/,
  );
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(toggle).toHaveTextContent("49 plays on 1001Tracklists");
  expect(screen.queryByRole("link", { name: stops[0].title })).toBeNull();
});

it("keeps festival names in the row when adjacent titles have different parts", () => {
  vi.spyOn(device, "useMobile").mockReturnValue(true);
  const titles = [
    "Warehouse, Portola Music Festival, United States",
    "Portola Music Festival, United States",
  ];
  showInspector({
    ...track,
    appearances: titles.map((event) => ({
      kind: "set",
      title: `Max Styler @ ${event} 2026-09-26`,
      recorded_at: "2026-09-26",
    })),
  });
  expect(screen.getByRole("heading", { name: "Max Styler" })).toBeVisible();
  expect(screen.getByText("Warehouse, Portola Music Festival")).toBeVisible();
  expect(
    screen.getByText("Portola Music Festival, United States"),
  ).toBeVisible();
  expect(
    screen.queryByRole("heading", { name: /Portola|Warehouse/ }),
  ).toBeNull();
});

it("keeps unlinked sets readable and separates selectors across unrelated entries", () => {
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
  expect(sets).toHaveTextContent("Related sets · 4");
  expect(sets).toHaveTextContent("0 plays on 1001Tracklists");
  expect(sets).toHaveTextContent("5 Mentions");
  expect(sets).not.toHaveTextContent("Unavailable");
  expect(sets).toHaveTextContent(
    /DJ One.*Club Night.*Festival.*An untitled recording.*DJ One.*Encore/,
  );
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
  const toggle = screen.getByRole("button", { name: "Related set" });
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByText("Late Night Radio")).toBeVisible();
  expect(screen.queryByText(/plays on/i)).toBeNull();
});

it("plays related recordings through the shared player", () => {
  const { play } = showInspector();
  fireEvent.click(
    screen.getByRole("button", { name: "Play Record - Extended Mix" }),
  );
  expect(play).toHaveBeenCalledWith(
    track.related_tracks![0],
    track.related_tracks,
  );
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
  const sets = screen.getByRole("button", { name: "Related sets" });
  fireEvent.click(sets);
  expect(sets).toHaveAttribute("aria-expanded", "false");
  expect(
    screen.queryByRole("link", { name: track.appearances![0].title }),
  ).toBeNull();
  expect(screen.queryByText("1001tracklists plays:")).toBeNull();
  expect(screen.getAllByRole("link", { name: "Artist" })).toHaveLength(2);

  for (const title of ["Credits", "Related tracks", "Charts and playlists"]) {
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
  expect(
    document.querySelector(".detail-identity .player-artist"),
  ).toHaveTextContent(track.artist);
  fireEvent.click(sets);
  expect(screen.getByText("1001tracklists plays:")).toBeVisible();
});
