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

it("saves a target relative to the review value, ignoring the collection summary", async () => {
  const initial = saved(1 / 3, -0.2);
  initial.roles.producer = { value: 1 / 3, automatic: 1 / 3, adjustment: 0 };
  initial.display_roles = saved(0.6, 0.3).roles;
  const result = saved(0.5, -0.2);
  result.roles.producer = {
    value: 0.5,
    automatic: 1 / 3,
    adjustment: 0.5 - 1 / 3,
  };
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(Response.json(result));
  vi.stubGlobal("fetch", fetch);
  const editor = new AffinityEditor(initial);
  const pending = editor.setValue("producer", 0.5);
  editor.reconcile(saved());
  expect(editor.getSnapshot().saved.roles).toEqual(result.roles);
  expect(fetch).toHaveBeenCalledWith(
    "/api/affinities/1",
    expect.objectContaining({
      method: "PUT",
      body: JSON.stringify({ role: "producer", adjustment: 0.5 - 1 / 3 }),
    }),
  );
  await pending;
  expect(editor.getSnapshot().saved).toEqual(result);
});

it("confirms an adjustment after an HTTP failure without applying it twice", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(Response.json({}, { status: 500 }))
    .mockResolvedValueOnce(Response.json(saved(0.1)));
  vi.stubGlobal("fetch", fetch);
  const editor = new AffinityEditor(saved());
  await editor.setValue("producer", 0.1);
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(fetch.mock.calls[1][0]).toBe("/api/affinities/1");
  expect(editor.getSnapshot().error).toBe("");
  expect(editor.getSnapshot().saved.roles.producer.value).toBe(0.1);
});

it("retains the exact adjustment across navigation and retries", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockRejectedValue(new Error("connection lost"));
  vi.stubGlobal("fetch", fetch);
  const editor = affinityEditor(saved());
  await editor.setValue("selector", -0.1);
  const firstBody: unknown = JSON.parse(fetch.mock.calls[0][1]!.body as string);
  expect(editor.getSnapshot().error).toBeTruthy();
  const remounted = affinityEditor(saved());
  expect(remounted).toBe(editor);
  fetch.mockResolvedValueOnce(Response.json(saved(0, -0.1)));
  await remounted.retry();
  expect(JSON.parse(fetch.mock.calls[2][1]!.body as string)).toEqual(firstBody);
  expect(remounted.getSnapshot().error).toBe("");
});

it("does not accept a failed write when a read returns an older adjustment", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(Response.json({}, { status: 500 }))
    .mockResolvedValueOnce(Response.json(saved(0.3)));
  vi.stubGlobal("fetch", fetch);
  const editor = new AffinityEditor(saved(0.3));
  await editor.setValue("producer", -1);
  expect(editor.getSnapshot().error).toBeTruthy();
});

it("coalesces rapid edits and preserves the other role across slow saves", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(Response.json(saved(0.1)))
    .mockResolvedValueOnce(Response.json(saved(0.3)))
    .mockResolvedValueOnce(Response.json(saved(0.3, -1)));
  vi.stubGlobal("fetch", fetch);
  const editor = new AffinityEditor(saved());
  const pending = editor.setValue("producer", 0.1);
  void editor.setValue("producer", 0.2);
  void editor.setValue("producer", 0.3);
  void editor.setValue("selector", -1);
  expect(editor.getSnapshot().saved.roles).toEqual(saved(0.3, -1).roles);
  expect(fetch).toHaveBeenCalledTimes(1);
  await pending;
  expect(
    fetch.mock.calls.map(
      ([, options]) => JSON.parse(options!.body as string) as unknown,
    ),
  ).toEqual([
    { role: "producer", adjustment: 0.1 },
    { role: "producer", adjustment: 0.3 },
    { role: "selector", adjustment: -1 },
  ]);
  expect(editor.getSnapshot().saved.roles).toEqual(saved(0.3, -1).roles);
});
