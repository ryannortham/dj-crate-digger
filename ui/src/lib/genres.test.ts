import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Catalogue } from "./genres";

let store: typeof import("./genres");
let client: typeof import("./api").queryClient;
let requests: {
  url: string;
  body: { resource: string; values: Record<string, unknown> };
  reply: (data: Catalogue, status?: number) => void;
}[];
let initial: Catalogue;
const current = () => client.getQueryData<Catalogue>(["genres"])!;
const concept = (id: number, name: string, bucket_id: number | null) => ({
  id,
  name,
  bucket_id,
  excluded: false,
  recordings: 0,
  artists: 0,
  ready: false,
});

beforeEach(async () => {
  vi.resetModules();
  requests = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(
      (_url: string, options?: RequestInit) =>
        new Promise<Response>((resolve) => {
          requests.push({
            url: _url,
            body:
              typeof options?.body === "string"
                ? (JSON.parse(options.body) as {
                    resource: string;
                    values: Record<string, unknown>;
                  })
                : { resource: "", values: {} },
            reply: (data, status = 200) =>
              resolve(new Response(JSON.stringify(data), { status })),
          });
        }),
    ),
  );
  client = (await import("./api")).queryClient;
  client.setDefaultOptions({ queries: { retry: false, gcTime: Infinity } });
  store = await import("./genres");
  initial = {
    buckets: [
      { id: 1, name: "House", state: "active", kind: "musical", tracks: 3 },
    ],
    concepts: [concept(1, "House", 1)],
    aliases: [],
    parents: [],
  };
  client.setQueryData(["genres"], initial);
});
afterEach(() => {
  client.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("keeps genre edits queued while background enrichment is busy", async () => {
  vi.useFakeTimers();
  const saving = store.editGenres("bucket", { id: 1, name: "Disco" });
  requests[0].reply(initial, 409);
  await vi.advanceTimersByTimeAsync(0);
  expect(current().buckets[0].name).toBe("Disco");
  await vi.advanceTimersByTimeAsync(1200);
  expect(requests).toHaveLength(2);
  expect(requests[1].body).toEqual(requests[0].body);
  requests[1].reply({
    ...initial,
    buckets: [{ ...initial.buckets[0], name: "Disco" }],
  });
  await saving;
  expect(current().buckets[0].name).toBe("Disco");
});

it("queues dependent edits using real IDs while keeping new rows stable", async () => {
  const added = store.editGenres("bucket", { name: "Dance" });
  const temporary = current().buckets.find((b) => b.name === "Dance")!.id;
  const variant = store.editGenres("group", {
    name: "Deep Dance",
    bucket_id: temporary,
  });
  const renamed = store.editGenres("bucket", {
    id: temporary,
    name: "Dancefloor",
  });
  expect(requests).toHaveLength(1);
  expect(current().buckets.find((b) => b.id === temporary)?.name).toBe(
    "Dancefloor",
  );
  const created: Catalogue = {
    ...initial,
    buckets: [
      ...initial.buckets,
      { id: 40, name: "Dance", state: "active", kind: "musical", tracks: 0 },
    ],
    concepts: [...initial.concepts, concept(50, "Dance", 40)],
  };
  requests[0].reply(created);
  await added;
  await vi.waitFor(() => expect(requests).toHaveLength(2));
  expect(requests[1].body.values.bucket_id).toBe(40);
  expect(store.genreKey(40)).toBe(temporary);
  expect(store.genreKey(1)).toBe(1);
  expect(
    current().concepts.find((c) => c.name === "Deep Dance")?.bucket_id,
  ).toBe(40);
  const grouped = {
    ...created,
    concepts: [...created.concepts, concept(60, "Deep Dance", 40)],
  };
  requests[1].reply(grouped);
  await variant;
  await vi.waitFor(() => expect(requests).toHaveLength(3));
  expect(requests[2].body.values.id).toBe(40);
  requests[2].reply({
    ...grouped,
    buckets: grouped.buckets.map((b) =>
      b.id === 40 ? { ...b, name: "Dancefloor" } : b,
    ),
  });
  await renamed;
  expect(current().buckets.find((b) => b.id === 40)?.name).toBe("Dancefloor");
  expect(
    requests.every((request) => request.url === "/api/genres?details=false"),
  ).toBe(true);
});

it("rolls back a failed edit without discarding later edits to the same row", async () => {
  const failed = store.editGenres("bucket", { id: 1, name: "Garage" });
  const rejection = expect(failed).rejects.toThrow();
  const later = store.editGenres("bucket", { id: 1, name: "Disco" });
  requests[0].reply(initial, 500);
  await rejection;
  await vi.waitFor(() => expect(requests).toHaveLength(2));
  expect(current().buckets[0].name).toBe("Disco");
  expect(current().concepts.some((c) => c.name === "Garage")).toBe(false);
  const saved = {
    ...initial,
    buckets: [{ ...initial.buckets[0], name: "Disco" }],
    concepts: [...initial.concepts, concept(2, "Disco", 1)],
  };
  requests[1].reply(saved);
  await later;
  expect(current()).toEqual(saved);
});

it("rejects edits dependent on a failed creation and continues independent work", async () => {
  const failed = store.editGenres("bucket", { name: "Dance" });
  const rejection = expect(failed).rejects.toThrow();
  const temporary = current().buckets.find((b) => b.name === "Dance")!.id;
  const dependent = store.editGenres("group", {
    name: "Deep Dance",
    bucket_id: temporary,
  });
  const dependencyError = expect(dependent).rejects.toThrow("depends on");
  const independent = store.editGenres("bucket", { id: 1, name: "Disco" });
  requests[0].reply(initial, 500);
  await rejection;
  await dependencyError;
  await vi.waitFor(() => expect(requests).toHaveLength(2));
  expect(requests[1].body.values.id).toBe(1);
  expect(current().buckets.map((b) => b.name)).toEqual(["Disco"]);
  requests[1].reply({
    ...initial,
    buckets: [{ ...initial.buckets[0], name: "Disco" }],
  });
  await independent;
});

it.each([false, true])(
  "ignores late catalogue reads, including after saving finishes (%s)",
  async (finishFirst) => {
    const reading = store.loadGenres(new AbortController().signal);
    const saving = store.editGenres("bucket", { id: 1, name: "Disco" });
    const saved = {
      ...initial,
      buckets: [{ ...initial.buckets[0], name: "Disco" }],
    };
    if (finishFirst) {
      requests[1].reply(saved);
      await saving;
    }
    requests[0].reply(initial);
    expect((await reading).buckets[0].name).toBe("Disco");
    if (!finishFirst) {
      requests[1].reply(saved);
      await saving;
    }
    expect(current()).toEqual(saved);
  },
);

it("merges genres and their variants immediately, then restores them on failure", async () => {
  initial.buckets.push({
    id: 2,
    name: "Breaks",
    state: "active",
    kind: "musical",
    tracks: 5,
  });
  initial.concepts.push(concept(2, "Breaks", 2), concept(3, "Nu Breaks", 2));
  client.setQueryData(["genres"], initial);
  const saving = store.editGenres("group", { name: "Breaks", bucket_id: 1 });
  const failure = expect(saving).rejects.toThrow();
  expect(current().buckets[1].state).toBe("retired");
  expect(current().buckets[0].tracks).toBe(8);
  expect(current().concepts.map((c) => c.bucket_id)).toEqual([1, 1, 1]);
  requests[0].reply(initial, 500);
  await failure;
  expect(current()).toEqual(initial);
});
