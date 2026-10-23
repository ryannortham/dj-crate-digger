import { afterEach, expect, it, vi } from "vitest";
import { saveSelectorReview } from "./digs";

afterEach(() => vi.unstubAllGlobals());

it.each(["down", "dismiss", "up", "clear"] as const)(
  "reconciles a committed selector %s after a lost response without repeating the write",
  async (verdict) => {
    const state = {
      selectors: [
        { person_id: 4, verdict: verdict === "clear" ? null : verdict },
      ],
    };
    const fetch = vi
      .fn()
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
      .fn()
      .mockResolvedValueOnce(new Response("{}", { status: 500 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ selectors: [{ person_id: 4, verdict: null }] }),
        ),
      ),
  );
  await expect(saveSelectorReview("test", 4, "down")).rejects.toThrow();
});
