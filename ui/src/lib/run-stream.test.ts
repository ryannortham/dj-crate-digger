// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { mergeRun, streamRun } from "./run-stream";
import type { Run } from "./types";

afterEach(() => vi.unstubAllGlobals());
const initial: Run = {
  id: 1,
  kind: "digs-start",
  status: "running",
  progress: { version: 1, sequence: 1, state: "running", stages: [] },
  events: [{ sequence: 1, line: "Started" }],
};

it("merges replay idempotently and replaces an expired event tail", () => {
  const next = {
    ...initial,
    events: [
      { sequence: 1, line: "Started" },
      { sequence: 2, line: "Imported" },
    ],
  };
  expect(mergeRun(initial, next, false).events).toHaveLength(2);
  expect(
    mergeRun(initial, { ...next, events: [{ sequence: 99 }] }, true).events,
  ).toEqual([{ sequence: 99 }]);
});

it("reads chunked SSE, comments, CRLF and Unicode with cookie authentication", async () => {
  const terminal: Run = {
    ...initial,
    status: "done",
    events: [{ sequence: 2, line: "DJ ✓" }],
  };
  const wire = `: heartbeat\r\n\r\nid: 2\r\nevent: complete\r\ndata: ${JSON.stringify({ run: terminal, reset: false })}\r\n\r\n`;
  const bytes = new TextEncoder().encode(wire);
  const body = new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    },
  });
  const fetch = vi
    .fn()
    .mockResolvedValue(
      new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
    );
  vi.stubGlobal("fetch", fetch);
  const update = vi.fn();
  const result = await streamRun(initial, new AbortController().signal, update);
  expect(result.status).toBe("done");
  expect(result.events?.map((event) => event.sequence)).toEqual([1, 2]);
  expect(result.events?.at(-1)?.line).toBe("DJ ✓");
  expect(update).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toBe("/api/runs/1/events?after=1");
  expect(fetch.mock.calls[0][1]).toMatchObject({
    credentials: "same-origin",
    headers: { "X-Crate-Digger-Web": "1", Accept: "text/event-stream" },
  });
});

it("rejects a dropped stream and an unavailable streaming endpoint", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      new Response("", { headers: { "Content-Type": "text/event-stream" } }),
    )
    .mockResolvedValueOnce(
      new Response("{}", { headers: { "Content-Type": "application/json" } }),
    );
  vi.stubGlobal("fetch", fetch);
  await expect(
    streamRun(initial, new AbortController().signal, vi.fn()),
  ).rejects.toThrow("disconnected");
  await expect(
    streamRun(initial, new AbortController().signal, vi.fn()),
  ).rejects.toThrow("unavailable");
});
