import { expect, it } from "vitest";
import {
  conciseErrorMessage,
  dateLabel,
  readableMessage,
  runOutcome,
  runLabel,
  runTitle,
  safeUrl,
  sourceCheckMessage,
  runSummary,
  runToastMessage,
  connectionToastMessage,
} from "./format";

it("identifies supported and historical runs without hiding their kind", () => {
  for (const kind of [
    "identity-repair",
    "genres-enrich",
    "genres-recompute",
    "links-backfill",
  ])
    expect(runLabel(kind)).not.toBe(kind);
  expect(runLabel("historical-task")).toBe("historical-task");
  expect(
    runTitle({
      id: 1,
      kind: "integrations-login",
      status: "failed",
      params: { name: "catalogue" },
    }),
  ).toBe("Connect account · catalogue");
  expect(
    runTitle({
      id: 1,
      kind: "integrations-check",
      status: "done",
      result: { label: "Catalogue" },
    }),
  ).toBe("Test connection · Catalogue");
});

it("reports partial work without guessing that reconnecting will fix it", () => {
  const result = runOutcome({
    id: 1,
    kind: "links-match",
    status: "failed",
    result: { status: "partial", error: "Invalid parsing response" },
  });
  expect(result).toBe(
    "Find listening links incomplete. Invalid parsing response",
  );
  expect(result).not.toContain("Connections");
  expect(
    runSummary({
      id: 1,
      kind: "links-match",
      status: "done",
      result: { enrichment: { failed: 1 } },
    }),
  ).toBe("1 lookup failed.");
});

it("keeps an unknown recommendation count distinct from a recorded zero", () => {
  expect(
    runSummary({ id: 1, kind: "sync", status: "done", result: { queue: {} } }),
  ).toBe("");
  expect(
    runSummary({
      id: 1,
      kind: "sync",
      status: "done",
      result: { queue: { total: 0 } },
    }),
  ).toBe("0 current recommendations updated.");
});

it("labels a cancelled sign-in without claiming a successful connection", () => {
  const run = {
    id: 1,
    kind: "integrations-login",
    status: "done" as const,
    result: { cancelled: true, logged_in: false },
  };
  expect(runOutcome(run)).toBe("Sign-in cancelled.");
  expect(runSummary(run)).toBe("Sign-in cancelled.");
  expect(runToastMessage(run)).toBe("Sign-in cancelled.");
});

it("keeps pending assessment details in activity", () => {
  for (const count of [1, 200]) {
    const error = `${count} track assessments could not be refreshed. Earlier usable results were kept; retry assessments to finish.`;
    const run = {
      id: 1,
      kind: "digs-start",
      status: "failed" as const,
      result: { status: "partial", error },
    };
    expect(runToastMessage(run)).toBe("Dig incomplete.");
    expect(runOutcome(run)).toContain(error);
  }
});

it("announces completed digs with pending assessments without claiming failure", () => {
  expect(
    runToastMessage({
      id: 1,
      kind: "digs-start",
      status: "done",
      result: {
        queue: {
          assessment: {
            ready: 700,
            withheld: 0,
            judge_enabled: true,
            refresh: { refreshed: 699, failed: 1 },
          },
        },
      },
    }),
  ).toBe("Dig complete.");
});

it("keeps connection toasts short and leaves diagnostics out", () => {
  expect(
    connectionToastMessage(
      "Tidal",
      "done",
      "OAuth token and catalogue checks verified.",
      true,
    ),
  ).toBe("Tidal connected.");
  expect(
    connectionToastMessage(
      "SoundCloud",
      "failed",
      "HTTP 401: account token expired",
      true,
    ),
  ).toBe("Sign in to SoundCloud again.");
  expect(
    connectionToastMessage(
      "Beatport",
      "failed",
      "HTTP 429: rate limited",
      true,
    ),
  ).toBe("Beatport is busy. Try again shortly.");
  expect(
    connectionToastMessage(
      "Tidal",
      "failed",
      "Network timeout at https://example.test",
      true,
    ),
  ).toBe("Couldn’t reach Tidal. Try again shortly.");
  expect(
    connectionToastMessage(
      "rekordbox",
      "failed",
      "PermissionError: /private/library.db",
    ),
  ).toBe("Couldn’t connect to rekordbox. Check its settings.");
  expect(
    connectionToastMessage(
      "OpenAI Decisions",
      "failed",
      "Invalid API credential",
    ),
  ).toBe("Couldn’t connect to OpenAI Decisions. Check its settings.");
});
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
  ).toBe("Dig failed. Some track assessments are incomplete.");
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

it.each([
  "RuntimeError: upstream unavailable at /var/tmp/local.sqlite [SQL: SELECT 1]",
  "Connection failed: https://example.test/api",
  "Traceback (most recent call last)\nValueError",
  "C:\\Users\\owner\\library.db",
])("keeps technical details out of notifications: %s", (error) => {
  expect(conciseErrorMessage(error, "Couldn’t save")).toBe("Couldn’t save.");
  expect(
    runToastMessage({ id: 1, kind: "sync", status: "failed", error }),
  ).toBe("Dig failed.");
});
