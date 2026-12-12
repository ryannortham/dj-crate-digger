import { setAuth } from "./auth";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "./api";
afterEach(() => {
  vi.unstubAllGlobals();
  setAuth({ configured: true, authenticated: true, csrf: "fixture" });
});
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
it("expires owner authentication on 401 without retrying a mutation", async () => {
  const expired = vi.fn();
  window.addEventListener("owner-expired", expired);
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValue(new Response("", { status: 401 }));
  vi.stubGlobal("fetch", fetch);
  await expect(api("/api/queue")).rejects.toThrow("Sign in to continue");
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(expired).toHaveBeenCalledTimes(1);
  window.removeEventListener("owner-expired", expired);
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

it("discards late responses from a previous owner session", async () => {
  const { expireAuth, hasOwnerSession } = await import("./auth");
  let finish!: (response: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>().mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    ),
  );
  const pending = api("/api/queue");
  expireAuth();
  setAuth({ configured: true, authenticated: true, csrf: "new-session" });
  finish(new Response('{"private":"old session"}'));
  await expect(pending).rejects.toThrow("previous session");
  expect(hasOwnerSession()).toBe(true);
});

it("keeps malformed server responses out of user messages", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof window.fetch>()
      .mockResolvedValue(new Response("<html>upstream failure</html>")),
  );
  await expect(api("/api/queue")).rejects.toThrow("Invalid response.");
});
