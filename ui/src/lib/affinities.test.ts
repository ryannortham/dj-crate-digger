import { afterEach, expect, it, vi } from "vitest";
import { AffinityEditor, affinityEditor, affinityEditors } from "./affinities";
import { queryClient } from "./api";
import type { Affinities } from "./types";

const saved = (producer = 0, selector = 0): Affinities => ({
  person_id: 1,
  name: "Both",
  roles: {
    producer: { value: producer, automatic: 0, adjustment: producer },
    selector: { value: selector, automatic: 0, adjustment: selector },
  },
  collection_song_count: 2,
  average_plays_per_song: 1,
  applied: true,
});
afterEach(() => {
  vi.unstubAllGlobals();
  affinityEditors.clear();
  queryClient.clear();
});

it("optimistically changes one role and reconciles the saved decimal value", async () => {
  let resolve!: (value: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn(
      () =>
        new Promise<Response>((done) => {
          resolve = done;
        }),
    ),
  );
  const editor = new AffinityEditor(saved(0.3333333333333333, -0.2));
  const pending = editor.step("producer", 1);
  expect(editor.getSnapshot().saved.roles.selector.value).toBe(-0.2);
  expect(editor.getSnapshot().saving).toBe(true);
  editor.reconcile(saved());
  expect(editor.getSnapshot().saved.roles.producer.value).toBeCloseTo(
    0.4333333333333333,
  );
  resolve(Response.json(saved(0.4333333333333333, -0.2)));
  await pending;
  expect(editor.getSnapshot().saved.roles.producer.value).toBe(
    0.4333333333333333,
  );
});

it("confirms a saved step after an HTTP failure without applying it twice", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(Response.json({}, { status: 500 }))
    .mockResolvedValueOnce(Response.json(saved(0.1)));
  vi.stubGlobal("fetch", fetch);
  const editor = new AffinityEditor(saved());
  await editor.step("producer", 1);
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(fetch.mock.calls[1][0]).toContain("?operation_id=");
  expect(editor.getSnapshot().error).toBe("");
  expect(editor.getSnapshot().saved.roles.producer.value).toBe(0.1);
});

it("retains uncertain operation IDs across navigation and retries", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockRejectedValue(new Error("connection lost"));
  vi.stubGlobal("fetch", fetch);
  const editor = affinityEditor(saved());
  await editor.step("selector", -1);
  const firstBody: unknown = JSON.parse(fetch.mock.calls[0][1]!.body as string);
  expect(editor.getSnapshot().error).toBeTruthy();
  const remounted = affinityEditor(saved());
  expect(remounted).toBe(editor);
  fetch.mockResolvedValueOnce(Response.json(saved(0, -0.1)));
  await remounted.retry();
  expect(JSON.parse(fetch.mock.calls[2][1]!.body as string)).toEqual(firstBody);
  expect(remounted.getSnapshot().error).toBe("");
});

it("clamps boundaries without storing excess", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(Response.json(saved(1)))
    .mockResolvedValueOnce(Response.json(saved(0.9)));
  vi.stubGlobal("fetch", fetch);
  const editor = new AffinityEditor(saved(1));
  await editor.step("producer", 1);
  expect(editor.getSnapshot().saved.roles.producer.value).toBe(1);
  await editor.step("producer", -1);
  expect(editor.getSnapshot().saved.roles.producer.value).toBe(0.9);
});

it("nudges the overall display while retaining the underlying values until confirmation", async () => {
  const initial = saved();
  initial.display_roles = saved(0.6, 0.3).roles;
  let resolve!: (value: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn(
      () =>
        new Promise<Response>((done) => {
          resolve = done;
        }),
    ),
  );
  const editor = new AffinityEditor(initial);
  const pending = editor.step("producer", 1);
  expect(editor.getSnapshot().saved.display_roles?.producer.value).toBeCloseTo(
    0.7,
  );
  expect(editor.getSnapshot().saved.display_roles?.selector.value).toBe(0.3);
  expect(editor.getSnapshot().saved.roles.producer.value).toBe(0);
  const confirmed = saved(0.1);
  confirmed.display_roles = saved(0.7, 0.3).roles;
  resolve(Response.json(confirmed));
  await pending;
  expect(editor.getSnapshot().saved).toEqual(confirmed);
});
