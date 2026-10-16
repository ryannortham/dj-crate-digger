import test from "node:test";
import assert from "node:assert/strict";
import {
  crateIdFromPath,
  requestParams,
  historyVerdict,
  summaryText,
} from "../src/crates.js";
import { saveReview } from "../src/core.js";

test("crate deep links only accept positive safe integer IDs", () => {
  assert.equal(crateIdFromPath("/crates/12"), 12);
  assert.equal(crateIdFromPath("/crates/12/"), 12);
  for (const path of [
    "/crates/0",
    "/crates/-1",
    "/crates/1/secret",
    "https://bad.test/crates/1",
    "//bad.test/crates/1",
    "/crates/9007199254740992",
  ])
    assert.equal(crateIdFromPath(path), null);
});
test("crate requests retain independent intersecting filters and optional limit", () => {
  assert.deepEqual(
    requestParams({
      name: " Set ",
      intent: " rolling ",
      selector: " DJ ",
      event: " Festival ",
      genre: " Jungle ",
      limit: "12",
    }),
    {
      name: "Set",
      intent: "rolling",
      selector: "DJ",
      event: "Festival",
      genre: "Jungle",
      limit: 12,
    },
  );
  assert.deepEqual(requestParams({ selector: "DJ", limit: "" }), {
    selector: "DJ",
  });
  assert.throws(() => requestParams({ name: "empty" }), /Add an ask/);
  for (const limit of ["0", "1.2", "nope", "-1", "501"])
    assert.throws(() => requestParams({ intent: "music", limit }));
});
test("history distinguishes an explicit clear from current unreviewed state", () => {
  assert.equal(historyVerdict("clear"), "Cleared");
  assert.equal(historyVerdict(null), "Unreviewed");
  assert.equal(summaryText({ up: 2, down: 0, clear: 1 }), "2 liked, 1 cleared");
});
test("review and later undo preserve the crate origin", async () => {
  const bodies = [];
  const api = async (_, request) => bodies.push(JSON.parse(request.body));
  await saveReview(api, 1, "up", 42);
  await saveReview(api, 1, "clear", 42);
  assert.deepEqual(bodies, [
    { verdict: "up", crate_id: 42 },
    { verdict: "clear", crate_id: 42 },
  ]);
});
test("normal queue reviews send no crate origin", async () => {
  let payload;
  await saveReview(
    async (_, request) => {
      payload = JSON.parse(request.body);
    },
    1,
    "up",
  );
  assert.deepEqual(payload, { verdict: "up" });
});
