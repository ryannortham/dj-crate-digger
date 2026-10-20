import test from "node:test";
import assert from "node:assert/strict";
import {
  saveSetting,
  createTuning,
} from "../src/tuning.js";

test("a save sends exactly one setting and returns the server values", async () => {
  const settings = { queue_size: 25, exploration_share: 0.17391 };
  const calls = [];
  const result = await saveSetting(
    async (path, options) => {
      calls.push([path, options]);
      return settings;
    },
    "queue_size",
    25,
  );
  assert.deepEqual(JSON.parse(calls[0][1].body), { queue_size: 25 });
  assert.equal(calls[0][1].method, "PATCH");
  assert.equal(result.settings.exploration_share, 0.17391);
  assert.equal(calls.length, 1);
});

test("validation failures retain the backend message and re-read stored settings", async () => {
  const calls = [];
  const error = Error("Input should be greater than or equal to 1");
  const result = await saveSetting(
    async (path, options) => {
      calls.push([path, options]);
      if (options) throw error;
      return { queue_size: 30 };
    },
    "queue_size",
    0,
  );
  assert.equal(result.error, error);
  assert.equal(result.settings.queue_size, 30);
  assert.equal(calls[1][0], "/api/settings");
  assert.equal(calls[1][1], undefined);
});

test("uncertain setting writes stay uncertain if the read also fails", async () => {
  const result = await saveSetting(
    async () => {
      throw Error("Offline");
    },
    "notes",
    "New note",
  );
  assert.equal(result.error.message, "Offline");
  assert.equal(result.settings, undefined);
});

test("unmount prevents late settings responses from touching the next view", async () => {
  let resolve;
  const waiting = new Promise((done) => {
    resolve = done;
  });
  let renders = 0;
  const tuning = createTuning({
    api: () => waiting,
    el: () => ({}),
    button: () => ({}),
    notify: () => {},
  });
  const pending = tuning.mount({
    replaceChildren() {
      renders++;
    },
  });
  tuning.unmount();
  resolve({});
  await pending;
  assert.equal(renders, 1);
});
