import { expect, it } from "vitest";
import {
  dateLabel,
  queueNotice,
  readableMessage,
  runOutcome,
  safeUrl,
  sourceCheckMessage,
} from "./format";
it("distinguishes hard source limits from retryable failures", () => {
  expect(sourceCheckMessage("blocked", "IP limited due to overuse")).toContain(
    "Restore access before retrying",
  );
  expect(sourceCheckMessage("blocked", "verification challenge")).toContain(
    "requires verification",
  );
  expect(sourceCheckMessage("failed", "timeout")).toBe(
    "Couldn’t check sets. Please try again.",
  );
});
it.each([
  "javascript:alert(1)" /* eslint-disable-line no-script-url -- Verifies unsafe links are rejected. */,
  "http://example.test",
  "/api/private",
])("rejects unsafe external URL %s", (url) => expect(safeUrl(url)).toBeNull());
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

it("shows the actual dig failure rather than mixed historical model diagnostics", () => {
  expect(
    runOutcome({
      id: 273,
      kind: "digs-start",
      status: "failed",
      error: "no_reliable_improvement; Some track assessments are incomplete.",
      result: { error: "Some track assessments are incomplete." },
    }),
  ).toBe(
    "Dig failed. Some track assessments are incomplete. Check Connections in Settings and try again.",
  );
});

it("preserves failures from runs without a structured top-level error", () => {
  expect(
    runOutcome({
      id: 1,
      kind: "sync",
      status: "failed",
      error: "Source unavailable",
    }),
  ).toContain("Source unavailable");
});

it("reports a completed import with withheld assessments as retryable", () => {
  expect(
    runOutcome({
      id: 1,
      kind: "digs-start",
      status: "done",
      result: {
        queue: {
          assessment: {
            withheld: 1,
            ready: 2,
            judge_enabled: true,
          },
        },
      },
    }),
  ).toBe(
    "Dig complete. 1 track awaits assessment and can be retried separately.",
  );
});

it("keeps server action diagnostics out of user-facing errors", () => {
  expect(
    readableMessage(
      "Unknown run kind 'assessments-retry'; choose from sync, model-train",
    ),
  ).toBe(
    "This action is not available on the server yet. Refresh the app and try again.",
  );
});
