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
test("background warnings do not interrupt the queue", () => {
  for (const assessment of [undefined, { ready: 1504, withheld: 1, judge_enabled: true }, { ready: 10, withheld: 20, judge_enabled: false }]) {
    assert.equal(queueNotice(["assessment failed", "artwork deferred"], false,
      { errors: 1, unavailable: true }, assessment), "");
  }
});

test("missing assessments explain why recommendations are withheld", () => {
  const blocked = queueNotice([], false, null, {
    ready: 0, withheld: 120, judge_enabled: true,
  });
  assert.match(blocked, /No assessed recommendations are available yet/);
  assert.match(blocked, /120 tracks are hidden/);
  assert.match(blocked, /hidden/);
  const partial = queueNotice([], false, null, {
    ready: 100, withheld: 1, judge_enabled: true,
  });
  assert.equal(partial, "");
  assert.match(queueNotice([], false, null, {
    ready: 0, withheld: 1, judge_enabled: false,
  }), /Taste assessments are switched off/);
});

test("notice dismissal survives refresh and navigation but allows a changed notice", async () => {
  const { runInNewContext } = await import("node:vm");
  const source = await readFile(new URL("../src/app.js", import.meta.url), "utf8");
  const setup = source.slice(source.indexOf('let dismissedNotice ='), source.indexOf('function presentationSessionId'));
  const storage = new Map();
  const nodes = {
    "#notice": { hidden: false },
    "#notice-message": { textContent: "One missing assessment" },
    "#dismiss-notice": {},
    "#refresh": { focus() {} },
  };
  const context = {
    $: key => nodes[key],
    sessionStorage: {
      getItem: key => storage.get(key),
      setItem: (key, value) => storage.set(key, value),
    },
  };
  runInNewContext(setup, context);
  nodes["#dismiss-notice"].onclick();
  assert.equal(nodes["#notice"].hidden, true);
  const render = source.match(/\$\("#notice"\)\.hidden = !message \|\| message === dismissedNotice;/)[0];
  const reload = { ...context, message: "One missing assessment" };
  runInNewContext(setup + render, reload);
  assert.equal(nodes["#notice"].hidden, true);
  runInNewContext(render, { ...reload, dismissedNotice: "One missing assessment", message: "Two missing assessments" });
  assert.equal(nodes["#notice"].hidden, false);
});
