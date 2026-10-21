import { expect, it } from "vitest";
import { dateLabel, queueNotice, readableMessage, safeUrl } from "./format";
it.each(["javascript:alert(1)", "http://example.test", "/api/private"])(
  "rejects unsafe external URL %s",
  (url) => expect(safeUrl(url)).toBeNull(),
);
it("preserves secure provider URLs", () =>
  expect(safeUrl("https://tidal.com/track/1")).toBe(
    "https://tidal.com/track/1",
  ));
it.each([undefined, "", "invalid"])("does not invent a date for %s", (date) =>
  expect(dateLabel(date)).toBe("Date unknown"),
);
it("explains withheld recommendations without interrupting a usable queue", () => {
  expect(
    queueNotice({ ready: 0, withheld: 120, judge_enabled: true }),
  ).toContain("120 tracks are hidden");
  expect(queueNotice({ ready: 120, withheld: 1, judge_enabled: true })).toBe(
    "",
  );
});
it("keeps useful ordinary progress", () =>
  expect(readableMessage("Found 12 tracklists.", true)).toBe(
    "Found 12 tracklists.",
  ));
