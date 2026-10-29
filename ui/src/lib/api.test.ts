import { afterEach, expect, it, vi } from "vitest";
import { api } from "./api";
afterEach(() => vi.unstubAllGlobals());
it("uses cookie authentication and marks web mutations", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValue(new Response('{"ok":true}'));
  vi.stubGlobal("fetch", fetch);
  expect(
    await api("/api/settings", {
      method: "PATCH",
      body: '{"popularity_preference":0.5}',
    }),
  ).toEqual({ ok: true });
  expect(fetch.mock.calls[0][1]).toMatchObject({
    credentials: "same-origin",
    method: "PATCH",
  });
  expect(
    new Headers(fetch.mock.calls[0][1]!.headers).get("X-Crate-Digger-Web"),
  ).toBe("1");
});
it("re-establishes a cookie once after a 401", async () => {
  const fetch = vi
    .fn<typeof window.fetch>()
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
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValue(new Response("", { status: 401 }));
  vi.stubGlobal("fetch", fetch);
  await expect(api("/api/queue")).rejects.toThrow("Allow cookies");
  expect(fetch).toHaveBeenCalledTimes(3);
});
it("preserves validation messages", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof window.fetch>()
      .mockResolvedValue(
        new Response('{"detail":"Use a readable folder"}', { status: 422 }),
      ),
  );
  await expect(api("/api/integrations/collection/rekordbox")).rejects.toThrow(
    "Use a readable folder",
  );
});

it.each([null, 42, { detail: 42 }, { detail: [null, {}, { msg: 42 }] }])(
  "handles unexpected validation response shapes: %j",
  async (body) => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn<typeof window.fetch>()
        .mockResolvedValue(Response.json(body, { status: 422 })),
    );
    await expect(api("/api/settings")).rejects.toThrow(
      "Check the values and try again.",
    );
  },
);

it("preserves structured validation messages", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof window.fetch>().mockResolvedValue(
      Response.json(
        {
          detail: [
            { msg: "Use a positive number" },
            { msg: "Choose a source" },
          ],
        },
        { status: 422 },
      ),
    ),
  );
  await expect(api("/api/settings")).rejects.toThrow(
    "Use a positive number; Choose a source",
  );
});
