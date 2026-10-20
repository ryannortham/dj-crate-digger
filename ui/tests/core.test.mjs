import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { safeUrl, dateLabel, queueNotice, saveReview } from "../src/core.js";
test("only secure provider URLs can become links", () => {
  assert.equal(safeUrl("javascript:alert(1)"), null);
  assert.equal(safeUrl("http://example.org"), null);
  assert.equal(safeUrl("/api/secret"), null);
  assert.equal(
    safeUrl("https://tidal.com/browse/track/123"),
    "https://tidal.com/browse/track/123",
  );
});
test("missing dates do not appear as the Unix epoch", () => {
  assert.equal(dateLabel(null), "Date unknown");
  assert.equal(dateLabel("not a date"), "Date unknown");
});
test("backend notes never expose internal terminology", () => {
  const message = queueNotice(["judge model score exploration"], true);
  assert.match(message, /could not be applied/);
  assert.doesNotMatch(message, /judge|model|score|exploration/);
});
test("review succeeds normally without rereading", async () => {
  let calls = 0;
  const result = await saveReview(
    async () => {
      calls++;
    },
    2,
    "up",
  );
  assert.equal(calls, 1);
  assert.deepEqual(result, { verdict: "up", saved: true });
});
test("review saved before training fails is reconciled", async () => {
  const paths = [];
  const result = await saveReview(
    async (path, options) => {
      paths.push(path);
      if (options) throw Error("training failed");
      return { review: "up" };
    },
    2,
    "up",
  );
  assert.equal(result.saved, true);
  assert.equal(result.reconciled, true);
  assert.deepEqual(paths, ["/api/tracks/2/review", "/api/tracks/2"]);
});
test("failed review restores server verdict", async () => {
  const result = await saveReview(
    async (_, options) => {
      if (options) throw Error();
      return { review: "down" };
    },
    2,
    "up",
  );
  assert.equal(result.saved, false);
  assert.equal(result.verdict, "down");
});
test("clear is reconciled with null", async () => {
  const result = await saveReview(
    async (_, options) => {
      if (options) throw Error();
      return { review: null };
    },
    2,
    "clear",
  );
  assert.equal(result.saved, true);
  assert.equal(result.verdict, null);
});
test("uncertain saves are not presented as successful or offered undo", async () => {
  const result = await saveReview(
    async () => {
      throw Error("offline");
    },
    2,
    "up",
  );
  assert.equal(result.unknown, true);
  assert.equal(result.saved, undefined);
});
test("checked-in assets match sources", async () => {
  for (const name of [
    "index.html",
    "app.js",
    "core.js",
    "crates.js",
    "style.css",
    "people.js",
    "tuning.js",
    "activity.js",
  ]) {
    const target = name === "index.html" ? name : `assets/${name}`;
    assert.equal(
      await readFile(new URL(`../src/${name}`, import.meta.url), "utf8"),
      await readFile(
        new URL(
          `../../crate_digger/interfaces/api/static/${target}`,
          import.meta.url,
        ),
        "utf8",
      ),
    );
  }
});

test("successful ask informational notes do not show a failure", () => {
  assert.equal(
    queueNotice(["intent scored 30 tracks; no crate saved"], true),
    "",
  );
});
test("unavailable recommendations surface even with no notes", () => {
  assert.match(
    queueNotice([], false, { errors: 1, unavailable: true }),
    /could not be refreshed/,
  );
});

test("missing assessments explain why recommendations are withheld", () => {
  const blocked = queueNotice([], false, null, {
    ready: 0, withheld: 120, judge_enabled: true,
  });
  assert.match(blocked, /Recommendations are not ready/);
  assert.match(blocked, /120 tracks are waiting/);
  assert.match(blocked, /hidden/);
  const partial = queueNotice([], false, null, {
    ready: 100, withheld: 1, judge_enabled: true,
  });
  assert.match(partial, /Showing assessed recommendations only/);
  assert.match(partial, /1 track is waiting/);
  assert.match(queueNotice([], false, null, {
    ready: 0, withheld: 1, judge_enabled: false,
  }), /Enable and configure/);
});
