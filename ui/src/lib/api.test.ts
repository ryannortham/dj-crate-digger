import { afterEach, expect, it, vi } from "vitest";
import { api } from "./api";
afterEach(() => vi.unstubAllGlobals());
it("uses cookie authentication and marks web mutations", async () => {
  const fetch = vi.fn().mockResolvedValue(new Response('{"ok":true}'));
  vi.stubGlobal("fetch", fetch);
  expect(
    await api("/api/settings", {
      method: "PATCH",
      body: '{"more_of":"house"}',
    }),
  ).toEqual({ ok: true });
  expect(fetch.mock.calls[0][1]).toMatchObject({
    credentials: "same-origin",
    method: "PATCH",
  });
  expect(
    new Headers(fetch.mock.calls[0][1].headers).get("X-Crate-Digger-Web"),
  ).toBe("1");
});
it("re-establishes a cookie once after a 401", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(new Response("", { status: 401 }))
    .mockResolvedValueOnce(new Response(""))
    .mockResolvedValueOnce(new Response('{"ok":true}'));
  vi.stubGlobal("fetch", fetch);
  await expect(api("/api/queue")).resolves.toEqual({ ok: true });
  expect(fetch.mock.calls.map((call) => call[0])).toEqual([
    "/api/queue",
    "/",
    "/api/queue",
  ]);
});
it("explains cookie problems without an infinite retry", async () => {
  const fetch = vi.fn().mockResolvedValue(new Response("", { status: 401 }));
  vi.stubGlobal("fetch", fetch);
  await expect(api("/api/queue")).rejects.toThrow("Allow cookies");
  expect(fetch).toHaveBeenCalledTimes(3);
});
it("preserves validation messages", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        new Response('{"detail":"Use a readable folder"}', { status: 422 }),
      ),
  );
  await expect(api("/api/integrations/collection/rekordbox")).rejects.toThrow(
    "Use a readable folder",
  );
});
