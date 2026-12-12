// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { streamDownloads } from "./download-stream";
vi.mock("./api", () => ({ apiResponse: vi.fn() }));
import { apiResponse } from "./api";

afterEach(() => vi.clearAllMocks());
it("parses split UTF-8 and CRLF frames, resumes by cursor and closes a disabled stream", async () => {
  const message = { cursor: "epoch:7", jobs: [], enabled: false };
  const bytes = new TextEncoder().encode(
    `: heartbeat\r\n\r\nid: epoch:7\r\nevent: snapshot\r\ndata: ${JSON.stringify(message)}\r\n\r\n`,
  );
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    },
  });
  vi.mocked(apiResponse).mockResolvedValue(
    new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
  );
  const update = vi.fn();
  const signal = new AbortController().signal;
  await streamDownloads("epoch:5", signal, update);
  expect(update).toHaveBeenCalledExactlyOnceWith(message);
  expect(apiResponse).toHaveBeenCalledWith(
    "/api/downloads/events?after=epoch%3A5",
    {
      signal,
      headers: { Accept: "text/event-stream" },
    },
  );
});
it("reports transport loss without fabricating a job failure", async () => {
  vi.mocked(apiResponse).mockResolvedValue(
    new Response("", { headers: { "Content-Type": "text/event-stream" } }),
  );
  const update = vi.fn();
  await expect(
    streamDownloads("", new AbortController().signal, update),
  ).rejects.toThrow("disconnected");
  expect(update).not.toHaveBeenCalled();
});
