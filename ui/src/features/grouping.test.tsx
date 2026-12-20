import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { queryClient } from "@/lib/api";
import { toast } from "@/components/ui/toast";
import type { Catalogue } from "@/lib/genres";
import { Names } from "./names";
import { Genres } from "./genres";
import { TrackGenre } from "@/components/track-genre";

const artist = { name: "Main Artist", variants: ["Variant One"] };
const names = { items: [artist], people: [{ name: "Other Artist" }] };
const house = {
  id: 1,
  name: "House",
  kind: "musical",
  state: "active",
  tracks: 3,
};
const deep = { id: 2, name: "Deep House", bucket_id: 1, excluded: false };
const genres: Catalogue = {
  buckets: [house],
  concepts: [{ id: 1, name: "House", bucket_id: 1, excluded: false }],
  aliases: [],
  parents: [],
};
const grouped = { ...genres, concepts: [...genres.concepts, deep] };
const button = (name: string) =>
  screen.getByLabelText(name, { selector: "button" });
const click = (name: string) => fireEvent.click(button(name));
const field = (name: string) => screen.getByLabelText(name);
const fill = (name: string, value: string) =>
  fireEvent.change(field(name), { target: { value } });

// Hold each write at the HTTP boundary so an optimistic update can be checked
// independently of its response. Reads following invalidation use the last fixture.
const writes: {
  url: string;
  method: string;
  body: unknown;
  respond: (r: Response) => void;
}[] = [];
let catalogue: Catalogue;
let saved: typeof names;
function mount(section: string) {
  const view = render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        {section === "Merge genres" ? <Genres /> : <Names />}
      </TooltipProvider>
    </QueryClientProvider>,
  );
  click(section);
  return view;
}
async function settle(ms = 5) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}
async function reply(index: number, data: unknown, status = 200) {
  writes[index].respond(new Response(JSON.stringify(data), { status }));
  await settle();
}
function action(name: string) {
  const options = vi
    .mocked(toast.add)
    .mock.calls.slice()
    .reverse()
    .find(([o]) => o.actionProps?.children === name)?.[0];
  expect(options).toBeDefined();
  return () =>
    act(() => {
      options!.actionProps!.onClick!(new MouseEvent("click") as never);
    });
}
const scroll = HTMLElement.prototype.scrollIntoView;
beforeEach(() => {
  Object.defineProperty(document, "fonts", {
    configurable: true,
    value: { ready: Promise.resolve() },
  });
  HTMLElement.prototype.scrollIntoView = vi.fn();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  vi.useFakeTimers();
  saved = names;
  catalogue = grouped;
  writes.length = 0;
  queryClient.setQueryData(["names"], names);
  vi.spyOn(toast, "add").mockReturnValue("notification");
  vi.spyOn(toast, "close").mockImplementation(() => {});
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      if (!init.method || init.method === "GET") {
        const data = url.startsWith("/api/genres")
          ? catalogue
          : url === "/api/names"
            ? saved
            : { items: [] };
        return Promise.resolve(new Response(JSON.stringify(data)));
      }
      return new Promise<Response>((respond) =>
        writes.push({
          url,
          method: init.method!,
          body: typeof init.body === "string" ? JSON.parse(init.body) : null,
          respond,
        }),
      );
    }),
  );
});
afterEach(() => {
  Reflect.deleteProperty(document, "fonts");
  HTMLElement.prototype.scrollIntoView = scroll;
  cleanup();
  queryClient.clear();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("renders saved variants without track counts on older servers", () => {
  mount("Merge artists");
  const trigger = button("Other names for Main Artist");
  expect(trigger).toHaveTextContent("Other names: 1");
  expect(trigger).toHaveTextContent("Tracks: —");
  fireEvent.click(trigger);
  fill("Add another name", "Unfinished");
  fill("Search artists and aliases", "missing");
  expect(trigger).not.toBeVisible();
  expect(trigger).toBeDisabled();
  expect(screen.getByText("No matching groups.")).toBeVisible();
  fill("Search artists and aliases", " vArIaNt on ");
  expect(trigger).toBeVisible();
  expect(field("Add another name")).toHaveValue("Unfinished");
  expect(screen.getByText("Variant One")).toBeVisible();
});

it.each([false, true])(
  "restores an unsaved merge draft, navigation=%s",
  async (navigate) => {
    let view = mount("Merge artists");
    fill("Artist", "Draft Artist");
    click("Add name group");
    fill("Add another name", "Unfinished variant");
    click("Remove name group Draft Artist");
    await settle();
    expect(screen.queryByText("Draft Artist")).toBeNull();
    if (navigate) {
      view.unmount();
      view = mount("Merge artists");
    }
    action("Undo")();
    await settle();
    if (navigate) click("Other names for Draft Artist");
    expect(field("Add another name")).toHaveValue("Unfinished variant");
    view.unmount();
    queryClient.clear();
    mount("Merge artists");
    await settle();
    expect(field("Add another name")).toHaveValue("Unfinished variant");
    expect(writes).toHaveLength(0);
  },
);

it("preserves the merge draft while a group or duo is saved and removed", async () => {
  const view = mount("Merge artists");
  fill("Artist", "Hyperbeam");
  click("Add name group");
  fill("Add another name", "Another spelling");
  click("Groups and duos");
  fill("Artist name", "Truth x Lies");
  click("Add artist");
  await settle();
  expect(writes[0]).toMatchObject({
    method: "PUT",
    body: { name: "Truth x Lies", variants: [], dry_run: false },
  });
  saved = { ...names, items: [artist, { name: "Truth x Lies", variants: [] }] };
  await reply(0, {});
  expect(field("Artist name")).toHaveValue("");
  view.unmount();
  queryClient.clear();
  mount("Merge artists");
  await settle();
  expect(field("Add another name")).toHaveValue("Another spelling");
  click("Groups and duos");
  click("Remove Truth x Lies");
  await settle();
  expect(writes[1]).toMatchObject({
    method: "DELETE",
    url: "/api/names?name=Truth+x+Lies&dry_run=false",
  });
  expect(screen.queryByText("Truth x Lies")).toBeNull();
  saved = names;
  await reply(1, {});
  expect(queryClient.getQueryData(["names"])).toEqual(names);
});

it("keeps the entered variant and saved names when a merge conflicts", async () => {
  mount("Merge artists");
  click("Other names for Main Artist");
  fill("Add another name", "Other Artist");
  fireEvent.click(screen.getByRole("option", { name: "Other Artist" }));
  await settle();
  await reply(0, { detail: "different producer settings" }, 422);
  expect(toast.add).toHaveBeenCalledWith(
    expect.objectContaining({ type: "error" }),
  );
  expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
    "different producer settings",
  );
  expect(field("Add another name")).toHaveValue("Other Artist");
  expect(queryClient.getQueryData(["names"])).toEqual(names);
});

it("rolls back a refused group removal without a confirmation dialog", async () => {
  mount("Merge artists");
  click("Remove name group Main Artist");
  await settle();
  expect(screen.queryByRole("alertdialog")).toBeNull();
  await reply(0, {}, 500);
  expect(button("Other names for Main Artist")).toBeEnabled();
  expect(toast.close).toHaveBeenCalledWith("notification");
  expect(toast.add).toHaveBeenCalledWith(
    expect.objectContaining({ type: "error" }),
  );
});

it("offers a retry when restoring a removed name fails", async () => {
  mount("Merge artists");
  click("Remove name group Main Artist");
  await settle();
  saved = { ...names, items: [] };
  await reply(0, {});
  action("Undo")();
  await settle();
  await reply(1, {}, 500);
  expect(screen.queryByText("Main Artist")).toBeNull();
  action("Retry")();
  await settle();
  expect(writes[2]).toMatchObject({
    method: "PUT",
    body: { ...artist, dry_run: false },
  });
  saved = names;
  await reply(2, {});
  expect(button("Other names for Main Artist")).toBeEnabled();
});

const removals = [
  {
    section: "Merge artists",
    label: "Remove other name Variant One",
    expand: "Other names for Main Artist",
    restore: { ...artist, dry_run: false },
  },
  {
    section: "Merge artists",
    label: "Remove name group Main Artist",
    expand: null,
    restore: { ...artist, dry_run: false },
  },
  {
    section: "Merge genres",
    label: "Remove included genre Deep House",
    expand: "Included genres for House",
    restore: { resource: "group", values: { concept_id: 2, bucket_id: 1 } },
  },
  {
    section: "Merge genres",
    label: "Remove genre House",
    expand: null,
    restore: { resource: "bucket", values: { id: 1, state: "active" } },
  },
];
it.each(
  removals.flatMap((item) =>
    [true, false].map((fails) => ({ ...item, fails })),
  ),
)(
  "$label queues a single immediate undo, delete failure=$fails",
  async ({ section, label, expand, restore, fails }) => {
    const genre = section === "Merge genres";
    queryClient.setQueryData(["track", 1], { title: "Song" });
    mount(section);
    await settle();
    if (expand) click(expand);
    click(label);
    await settle();
    expect(screen.queryByRole("button", { name: label })).toBeNull();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    const undo = action("Undo");
    undo();
    undo();
    await settle();
    expect(button(label)).toBeEnabled();
    expect(writes.map((w) => w.method)).toEqual(["DELETE"]);
    await reply(
      0,
      genre ? (expand ? genres : { ...genres, buckets: [] }) : {},
      fails ? 500 : 200,
    );
    if (fails) {
      expect(toast.add).toHaveBeenCalledWith(
        expect.objectContaining({ type: "error" }),
      );
      expect(writes).toHaveLength(1);
    } else {
      expect(writes).toHaveLength(2);
      expect(writes[1]).toMatchObject({
        method: genre ? "PATCH" : "PUT",
        body: restore,
      });
      await reply(1, genre ? grouped : {});
    }
    expect(toast.close).toHaveBeenCalledWith("notification");
    expect(button(label)).toBeEnabled();
    expect(queryClient.getQueryData([genre ? "genres" : "names"])).toEqual(
      genre ? grouped : names,
    );
    if (genre)
      expect(queryClient.getQueryState(["track", 1])?.isInvalidated).toBe(true);
  },
);

it.each(["group", "bucket", "rename"])(
  "rolls back and retries a failed genre %s edit",
  async (kind) => {
    catalogue = genres;
    mount("Merge genres");
    await settle();
    const group = kind === "group",
      rename = kind === "rename";
    const input = group ? "Add a genre" : rename ? "Genre name" : "New genre";
    const submit = group
      ? "Add genre to House"
      : rename
        ? "Save genre name"
        : "Add genre";
    if (group) click("Included genres for House");
    function save() {
      if (rename) click("Rename genre House");
      fill(input, "Deep House");
      click(submit);
    }
    save();
    await settle();
    expect(screen.getByText("Deep House")).toBeVisible();
    expect(screen.queryByRole("status")).toBeNull();
    if (!rename) {
      expect(field(input)).toHaveValue("");
      expect(field(input)).toBeEnabled();
    }
    await reply(0, {}, 500);
    expect(screen.queryByText("Deep House")).toBeNull();
    expect(button("Included genres for House")).toBeEnabled();
    if (rename) save();
    else {
      expect(field(input)).toHaveValue("Deep House");
      click(submit);
    }
    await settle();
    expect(writes[1].body).toEqual(writes[0].body);
    const added = { ...house, id: rename ? 1 : 2, name: "Deep House" };
    await reply(
      1,
      group
        ? grouped
        : { ...genres, buckets: rename ? [added] : [house, added] },
    );
    expect(screen.getByText("Deep House")).toBeVisible();
    if (!rename) expect(field(input)).toHaveValue("");
  },
);

it("reads the compact catalogue once per visit without polling", async () => {
  const view = mount("Merge genres");
  await settle(16000);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch).toHaveBeenCalledWith(
    "/api/genres?details=false",
    expect.anything(),
  );
  view.unmount();
  mount("Merge genres");
  await settle();
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("keeps an unsaved name group editable when two producer settings conflict", async () => {
  saved = { ...names, items: [] };
  queryClient.setQueryData(["names"], saved);
  mount("Merge artists");
  fill("Artist", "Main Artist");
  click("Add name group");
  fill("Add another name", "Other Artist");
  fireEvent.click(screen.getByRole("option", { name: "Other Artist" }));
  await settle();
  await reply(0, { detail: "different producer settings" }, 422);
  expect(button("Other names for Main Artist")).toBeVisible();
  expect(field("Add another name")).toHaveValue("Other Artist");
  expect(queryClient.getQueryData(["names"])).toEqual(saved);
  expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
    "different producer settings",
  );
});

it("shows only effective genre mappings and removes dependent aliases", async () => {
  catalogue = {
    ...grouped,
    concepts: [
      ...grouped.concepts,
      { id: 3, name: "Pop", bucket_id: null, excluded: true },
    ],
    aliases: [
      { alias_key: "house music", scope: "", concept_id: 1 },
      { alias_key: "deep-house", scope: "store", concept_id: 2 },
    ],
    parents: [{ child_id: 3, parent_id: 1 }],
  };
  mount("Merge genres");
  await settle();
  const trigger = button("Included genres for House");
  expect(trigger).toHaveTextContent("Included genres: 3");
  fill("Search genres and aliases", "unknown");
  expect(trigger).not.toBeVisible();
  expect(trigger).toBeDisabled();
  fill("Search genres and aliases", "deep-ho");
  expect(trigger).toBeVisible();
  fill("Search genres and aliases", "");
  fireEvent.click(trigger);
  const mappings = screen.getByRole("list", {
    name: "Genres included in House",
  });
  expect(mappings).toHaveTextContent("Deep House");
  expect(mappings).toHaveTextContent("deep-house");
  expect(mappings).toHaveTextContent("house music");
  expect(mappings).not.toHaveTextContent("Pop");
  click("Remove included genre house music");
  await settle();
  expect(mappings).not.toHaveTextContent("house music");
  catalogue = { ...catalogue, aliases: catalogue.aliases.slice(1) };
  await reply(0, catalogue);
  click("Remove included genre Deep House");
  await settle();
  expect(trigger).toHaveTextContent("Included genres: 0");
  await reply(1, genres);
  expect(writes.map((w) => w.method)).toEqual(["DELETE", "DELETE"]);
});
it("moves an approved genre and its variants into the destination in a single edit", async () => {
  const source = { ...house, id: 2, name: "Breaks" };
  const variants = [
    { id: 2, name: "Breaks", bucket_id: 2, excluded: false },
    { id: 3, name: "Nu Breaks", bucket_id: 2, excluded: false },
  ];
  catalogue = {
    ...genres,
    buckets: [house, source],
    concepts: [...genres.concepts, ...variants],
  };
  mount("Merge genres");
  await settle();
  expect(button("Included genres for Breaks")).toBeVisible();
  click("Included genres for House");
  fill("Add a genre", "Breaks");
  click("Add genre to House");
  await settle();
  expect(screen.queryByLabelText("Included genres for Breaks")).toBeNull();
  const list = screen.getByRole("list", { name: "Genres included in House" });
  expect(list).toHaveTextContent("Breaks");
  expect(list).toHaveTextContent("Nu Breaks");
  expect(screen.queryByLabelText("Restore Breaks")).toBeNull();
  expect(writes).toHaveLength(1);
  expect(writes[0].body).toMatchObject({
    resource: "group",
    values: { name: "Breaks", bucket_id: 1 },
  });
  catalogue = {
    ...genres,
    concepts: [
      ...genres.concepts,
      ...variants.map((c) => ({ ...c, bucket_id: 1 })),
    ],
  };
  await reply(0, catalogue);
  expect(list).toHaveTextContent("Nu Breaks");
});

const inferred = { id: 1, label: "House", basis: "contextual_inference" };
it("keeps collection genres and owned tracks read-only even when the genre changes", async () => {
  const view = render(<TrackGenre trackId={1} owned genre={inferred} />, {
    wrapper: TooltipProvider,
  });
  expect(
    screen.getByText("House").closest("[data-slot=badge][data-genre-tag]"),
  ).toHaveAttribute("data-variant", "secondary");
  expect(screen.queryByRole("combobox")).toBeNull();
  view.rerender(<TrackGenre trackId={1} owned genre={null} />);
  await settle();
  expect(screen.queryByText("House")).toBeNull();
  view.rerender(
    <TrackGenre
      trackId={2}
      owned={false}
      genre={{ ...inferred, label: "Garage", basis: "collection" }}
    />,
  );
  expect(screen.getByText("Garage")).toBeVisible();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
});

it("omits retired genres and keeps the current badge after a busy response", async () => {
  catalogue = {
    ...genres,
    buckets: [
      house,
      { ...house, id: 2, name: "Techno" },
      { ...house, id: 3, name: "Retired", state: "retired" },
    ],
  };
  render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <TrackGenre trackId={1} owned={false} genre={inferred} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  const badge = screen.getByRole("combobox", { name: "Edit genre: House" });
  fireEvent.keyDown(badge, { key: "Enter" });
  await settle(100);
  expect(screen.queryByRole("option", { name: "Retired" })).toBeNull();
  const option = screen.getByRole("option", { name: "Techno" });
  expect(option.querySelector("[data-genre-tag]")).toHaveTextContent("Techno");
  fireEvent.keyDown(option, { key: "Enter" });
  await settle();
  expect(writes[0]).toMatchObject({
    url: "/api/tracks/1/genre",
    method: "PATCH",
    body: { bucket_id: 2 },
  });
  await reply(0, {}, 409);
  expect(vi.mocked(toast.add).mock.calls.at(-1)?.[0].description).toContain(
    "Another task is running",
  );
  expect(badge).toBeEnabled();
  expect(badge).toHaveTextContent("House");
});

it("reuses catalogue portraits and selects the full artist name with Enter", async () => {
  const portrait = "https://resources.tidal.com/images/artist/320x320.jpg";
  vi.stubGlobal("fetch", async (path: string) =>
    Response.json({
      items: path.includes("catalogue=false")
        ? []
        : [
            {
              name: "Alice Artist",
              provider_label: "Catalogue",
              artwork: [{ provider: "tidal", url: portrait }],
            },
          ],
    }),
  );
  mount("Merge artists");
  fill("Artist", "Alice");
  await settle(400);
  await settle();
  const option = screen.getByRole("option", { name: "Alice Artist" });
  expect(option.querySelector(".portrait img")).toHaveAttribute(
    "src",
    portrait,
  );
  expect(option).toHaveTextContent("Catalogue");
  fireEvent.keyDown(field("Artist"), { key: "Enter" });
  await settle();
  expect(button("Other names for Alice Artist")).toBeVisible();
  expect(screen.queryByLabelText("Other names for Alice")).toBeNull();
  expect(field("Artist")).toHaveValue("");
});

it("rejects hidden characters without writing and treats artist markup as text", async () => {
  mount("Groups and duos");
  fill("Artist name", "Hidden\u202ename");
  click("Add artist");
  await settle();
  expect(field("Artist name")).toHaveValue("Hidden\u202ename");
  expect(button("Add artist")).toHaveAttribute("aria-invalid", "true");
  expect(toast.add).toHaveBeenCalledTimes(1);
  const [warning] = vi.mocked(toast.add).mock.calls[0];
  expect(warning).toMatchObject({
    type: "warning",
    description:
      "Artist name cannot contain control or hidden formatting characters.",
  });
  expect(warning.actionProps).toBeUndefined();
  expect(writes).toHaveLength(0);

  vi.mocked(toast.close).mockClear();
  fill("Artist name", "Chase & Status");
  expect(button("Add artist")).not.toHaveAttribute("aria-invalid", "true");
  expect(toast.close).toHaveBeenCalledWith(warning.id);

  click("Merge artists");
  fill("Artist", "Hidden\u200bname");
  fireEvent.keyDown(field("Artist"), { key: "Enter" });
  await settle();
  expect(field("Artist")).toHaveValue("Hidden\u200bname");
  expect(
    screen.queryByLabelText("Other names for Hidden\u200bname"),
  ).toBeNull();
  expect(writes).toHaveLength(0);

  const literal = '<img src=x onerror="window.nameExecuted=true">';
  fill("Artist name", literal);
  click("Add artist");
  await settle();
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({
    method: "PUT",
    body: { name: literal, variants: [], dry_run: false },
  });
  saved = { ...names, items: [artist, { name: literal, variants: [] }] };
  await reply(0, {});
  expect(field("Artist name")).toHaveValue("");
  const rows = screen.getByRole("list", { name: "Groups and duos" });
  expect(rows).toHaveTextContent(literal);
  expect(rows.querySelector("img")).toBeNull();
});
