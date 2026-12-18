import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { LibraryTrackRow } from "@/components/library-track-row";
import { TrackList, type LibraryState } from "./library";
import { PlaybackProvider, PlayerProviderLink } from "./playback";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each([
  { ready: 0, withheld: 120, judge_enabled: true },
  { ready: 0, withheld: 1, judge_enabled: false },
  { ready: 12, withheld: 0, not_recommended: 12, judge_enabled: true },
  {},
])(
  "keeps assessment and artwork failures out of empty recommendations %j",
  (assessment) => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const start = vi.fn();
    const library = {
      listView: "queue",
      tracks: [],
      search: "",
      queue: {
        items: [],
        total: 0,
        assessment,
        notes: ["assessment unavailable", "artwork lookup failed"],
      },
    } as unknown as LibraryState;
    const { container } = render(
      <TrackList
        library={library}
        reviewed={false}
        onOpen={vi.fn()}
        onStartDig={start}
        onPlay={vi.fn()}
        onPerson={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("heading", { name: "No new tracks" }),
    ).toBeVisible();
    expect(container.querySelector("#tracks p, #notice")).toBeNull();
    expect(container).not.toHaveTextContent(
      /assessment|artwork lookup failed/i,
    );
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Start a dig" }));
    expect(start).toHaveBeenCalledOnce();
  },
);

it.each([
  {
    facts: { latest_set: "Head Trip", sets: 2 },
    names: ["Head Trip"],
    overflow: null,
  },
  {
    facts: { latest_sets: ["Head Trip", "Club Night", "Radio Show"], sets: 5 },
    names: ["Head Trip", "Club Night", "Radio Show"],
    overflow: "+2",
  },
  { facts: { sets: 1 }, names: [], overflow: null },
])("renders set names and overflow for %j", ({ facts, names, overflow }) => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const { container } = render(
    <TooltipProvider>
      <PlaybackProvider track={null} autoplay={0}>
        <LibraryTrackRow
          track={{ track_id: 1, title: "Discovery", artist: "Producer", facts }}
          index={0}
          selected={false}
          onSelect={vi.fn()}
          onPlay={vi.fn()}
          onPerson={vi.fn()}
          actions={null}
          secondary={null}
        />
      </PlaybackProvider>
    </TooltipProvider>,
  );
  const cell = container.querySelector(".latest-set")!;
  expect(
    [...cell.querySelectorAll(".set-name")].map((el) => el.textContent),
  ).toEqual(names);
  expect(cell.querySelector(".set-count")?.textContent ?? null).toBe(overflow);
  if (!names.length) expect(cell).toHaveTextContent("—");
});

it("selects a row from plain cells while leaving controls and profile links independent", () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const select = vi.fn();
  const review = vi.fn();
  const person = vi.fn();
  const { container } = render(
    <TooltipProvider>
      <PlaybackProvider track={null} autoplay={0}>
        <LibraryTrackRow
          track={{
            track_id: 2,
            title: "Discovery",
            artist: "Producer",
            facts: { dj_people: [{ person_id: 7, name: "Selector" }] },
          }}
          index={1}
          selected={false}
          onSelect={select}
          onPlay={vi.fn()}
          onPerson={person}
          actions={<button onClick={review}>Like</button>}
          secondary={<span className="last-seen">Yesterday</span>}
        />
      </PlaybackProvider>
    </TooltipProvider>,
  );
  for (const cell of [
    ".track-facts",
    ".latest-set",
    ".last-seen",
    ".track-row",
  ]) {
    select.mockClear();
    fireEvent.click(container.querySelector(cell)!);
    expect(select).toHaveBeenCalledOnce();
  }
  select.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "Like" }));
  expect(review).toHaveBeenCalledOnce();
  const link = screen.getByRole("link", { name: "Open Selector profile" });
  expect(link).toHaveAttribute("href", "?view=people&person=7");
  fireEvent.click(link.firstElementChild!);
  expect(person).toHaveBeenCalledWith(7);
  link.setAttribute("href", "#profile");
  fireEvent.click(link.firstElementChild!, { ctrlKey: true });
  expect(person).toHaveBeenCalledOnce();
  expect(select).not.toHaveBeenCalled();
});

it("keeps playback and details independent on a compact track card", () => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  const select = vi.fn();
  const play = vi.fn();
  const { container } = render(
    <TooltipProvider>
      <PlaybackProvider track={null} autoplay={0}>
        <LibraryTrackRow
          mobile
          track={{
            track_id: 2,
            title: "Discovery",
            artist: "Producer",
            verdict: "up",
            links: [{ provider: "beatport", playback_mode: "preview" }],
            facts: { latest_set: "Club Night" },
          }}
          index={1}
          selected
          onSelect={select}
          onPlay={play}
          onPerson={vi.fn()}
          actions={null}
          secondary={<span>Yesterday</span>}
        />
      </PlaybackProvider>
    </TooltipProvider>,
  );
  const card = container.querySelector('[data-media-card="cover"]');
  const artwork = screen.getByRole("button", { name: "Play Discovery" });
  const details = screen.getByRole("button", {
    name: "Track details: Discovery",
  });
  expect(card).toContainElement(artwork);
  expect(card).toContainElement(details);
  expect(card).not.toHaveTextContent(/Club Night|Yesterday/);
  expect(artwork).toHaveAttribute("aria-current", "true");
  expect(artwork).toHaveTextContent("Producer");
  expect(artwork).not.toHaveTextContent(/Preview|·/);
  expect(artwork).toContainElement(screen.getByRole("img", { name: "Liked" }));
  fireEvent.click(artwork);
  expect(play).toHaveBeenCalledWith(2);
  expect(select).not.toHaveBeenCalled();
  fireEvent.click(details);
  expect(select).toHaveBeenCalledOnce();
  expect(play).toHaveBeenCalledOnce();
});

it("offers a safe external Tidal link without contacting the provider", () => {
  const open = vi.fn();
  const fetch = vi.fn();
  vi.stubGlobal("open", open);
  vi.stubGlobal("fetch", fetch);
  const url = "https://tidal.com/browse/track/123";
  const { container, rerender } = render(
    <PlayerProviderLink link={{ provider: "tidal", label: "Tidal", url }} />,
    { wrapper: TooltipProvider },
  );
  const link = screen.getByRole("link", { name: "Open in Tidal" });
  expect(link).toHaveAttribute("href", url);
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(container.querySelector("iframe")).toBeNull();
  expect(open).not.toHaveBeenCalled();
  expect(fetch).not.toHaveBeenCalled();
  rerender(<PlayerProviderLink />);
  expect(screen.queryByRole("link")).toBeNull();
});
