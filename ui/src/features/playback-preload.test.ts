import { afterEach, expect, it, vi } from "vitest";
import { preloadHls } from "./playback-preload";

const root = "/api/tracks/7/playback?provider=soundcloud";
const resource = (name: string) => `?provider=soundcloud&resource=${name}`;
const playlist = `#EXTM3U\n#EXT-X-MAP:URI="${resource("init")}"\n${[0, 1, 2, 3].map((index) => `#EXTINF:10,\n${resource(String(index))}`).join("\n")}\n#EXT-X-ENDLIST\n`;
afterEach(() => {
  vi.unstubAllGlobals();
});

it("warms initialisation and only three audio segments through the pinned relay", async () => {
  const fetch = vi.fn(
    async (url: string) =>
      new Response(url.includes("resource=") ? "audio" : playlist),
  );
  vi.stubGlobal("fetch", fetch);
  await preloadHls(root, new AbortController().signal);
  expect(
    fetch.mock.calls.map(([url]) =>
      new URL(url, location.href).searchParams.get("resource"),
    ),
  ).toEqual([null, "init", "0", "1", "2"]);
});

it.each([
  "https://evil.test/audio",
  "/api/tracks/8/playback?provider=soundcloud&resource=x",
  "?provider=other&resource=x",
])("rejects unpinned resource %s", async (target) => {
  const fetch = vi.fn(
    async () =>
      new Response(`#EXTM3U\n#EXTINF:10,\n${target}\n#EXT-X-ENDLIST\n`),
  );
  vi.stubGlobal("fetch", fetch);
  await expect(preloadHls(root, new AbortController().signal)).rejects.toThrow(
    "Invalid HLS resource",
  );
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("does not speculate on live audio", async () => {
  const fetch = vi.fn(
    async () => new Response(playlist.replace("#EXT-X-ENDLIST", "")),
  );
  vi.stubGlobal("fetch", fetch);
  await preloadHls(root, new AbortController().signal);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("cancels oversized responses within the preload byte allowance", async () => {
  const response = new Response(new Uint8Array(4 * 1024 * 1024 + 1));
  const cancel = vi.spyOn(response.body!, "cancel");
  // The reader owns cancellation while a response is being consumed.
  const fetch = vi.fn(async (url: string) =>
    url.includes("resource=") ? response : new Response(playlist),
  );
  vi.stubGlobal("fetch", fetch);
  await expect(preloadHls(root, new AbortController().signal)).rejects.toThrow(
    "limit reached",
  );
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(response.body!.locked).toBe(false);
  expect(cancel).not.toHaveBeenCalled();
});
