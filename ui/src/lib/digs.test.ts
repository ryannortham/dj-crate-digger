import { afterEach, expect, it, vi } from "vitest";
import { removeSelector, saveSelectorReview } from "./digs";

afterEach(() => vi.unstubAllGlobals());

it("reconciles a committed neutral removal after a lost response", async () => {
  const state = {
    selectors: [
      { person_id: 4, removed: true, included: false, verdict: null },
    ],
  };
  const fetch = vi
    .fn<typeof window.fetch>()
    .mockResolvedValueOnce(new Response("{}", { status: 500 }))
    .mockResolvedValueOnce(new Response(JSON.stringify(state)));
  vi.stubGlobal("fetch", fetch);
  expect(await removeSelector("test", 4)).toEqual(state);
  expect(fetch.mock.calls.map((call) => call[0])).toEqual([
    "/api/digs/selectors/4?source=test",
    "/api/digs?source=test",
  ]);
  expect(fetch.mock.calls[0][1]!.method).toBe("DELETE");
});

it("does not treat an unsaved neutral removal as successful", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof window.fetch>()
      .mockResolvedValueOnce(new Response("{}", { status: 500 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            selectors: [{ person_id: 4, removed: false, included: true }],
          }),
        ),
      ),
  );
  await expect(removeSelector("test", 4)).rejects.toThrow();
});

it.each(["down", "dismiss", "up", "clear"] as const)(
  "reconciles a committed selector %s after a lost response without repeating the write",
  async (verdict) => {
    const state = {
      selectors: [
        { person_id: 4, verdict: verdict === "clear" ? null : verdict },
      ],
    };
    const fetch = vi
      .fn<typeof window.fetch>()
      .mockResolvedValueOnce(new Response("{}", { status: 500 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(state)));
    vi.stubGlobal("fetch", fetch);
    expect(await saveSelectorReview("test", 4, verdict)).toEqual(state);
    expect(fetch.mock.calls.map((call) => call[0])).toEqual([
      "/api/digs/selectors/4/review?source=test",
      "/api/digs?source=test",
    ]);
  },
);

it("does not treat an unsaved dislike as successful", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn<typeof window.fetch>()
      .mockResolvedValueOnce(new Response("{}", { status: 500 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ selectors: [{ person_id: 4, verdict: null }] }),
        ),
      ),
  );
  await expect(saveSelectorReview("test", 4, "down")).rejects.toThrow();
});
