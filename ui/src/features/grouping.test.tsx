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
  name === "Merge artists" ||
  name === "Merge genres" ||
  name === "Groups and duos"
    ? screen.getByText(name, { selector: "button" })
    : screen.getByLabelText(name, { selector: "button" });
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
