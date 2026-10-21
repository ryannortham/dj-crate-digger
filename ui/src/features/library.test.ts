import { afterEach, expect, it, vi } from "vitest";
import { saveReview } from "./library";
afterEach(() => vi.unstubAllGlobals());
it("does not re-read a successful review", async () => {
  const fetch = vi.fn().mockResolvedValue(new Response("{}"));
  vi.stubGlobal("fetch", fetch);
  expect(await saveReview(2, "up")).toEqual({
    verdict: "up",
    saved: true,
    unknown: false,
  });
  expect(fetch).toHaveBeenCalledTimes(1);
});
it.each([
  ["up", "up", true],
  ["up", "down", false],
  ["clear", null, true],
] as const)(
  "reconciles %s after a lost response",
  async (choice, stored, saved) => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response("{}", { status: 500 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ review: stored })));
    vi.stubGlobal("fetch", fetch);
    expect(await saveReview(2, choice)).toEqual({
      verdict: stored,
      saved,
      unknown: false,
    });
    expect(fetch.mock.calls[1][0]).toBe("/api/tracks/2");
  },
);
it("marks a review uncertain when both write and reconciliation fail", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(Error("offline")));
  expect(await saveReview(2, "up")).toMatchObject({
    saved: false,
    unknown: true,
  });
});
