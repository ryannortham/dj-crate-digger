import test from "node:test";
import assert from "node:assert/strict";
import {
  settingFields,
  customSettingState,
  settingPreset,
  traitChoices,
  traitPreset,
  traitBody,
  saveSetting,
  createTuning,
} from "../src/tuning.js";

test("each setting preset round-trips exactly; other stored values stay custom", () => {
  for (const field of settingFields) {
    for (const [value] of field.values)
      assert.equal(Number(settingPreset(field, value)), value);
    assert.equal(settingPreset(field, 0.17391), "custom");
  }
  assert.equal(
    settingFields.find((field) => field.key === "queue_size").label,
    "Tracks per queue",
  );
});

test("all trait choices round-trip both strength and cut-offs", () => {
  for (const [key, value] of Object.entries(traitChoices)) {
    const body = traitBody({}, key, "Does it have vocals?");
    assert.equal(traitPreset(body), key);
    assert.equal(body.weight, value.weight);
    assert.equal(body.exclude_above, value.exclude_above);
    assert.equal(body.require_above, value.require_above);
  }
});

test("editing a custom trait question preserves every custom value", () => {
  const stored = {
    name: "vocals",
    question: "Old question",
    weight: -0.23,
    require_above: 0.17,
    exclude_above: 0.83,
  };
  assert.equal(traitPreset(stored), "custom");
  assert.deepEqual(traitBody(stored, "custom", "New question"), {
    question: "New question",
    weight: -0.23,
    require_above: 0.17,
    exclude_above: 0.83,
  });
  assert.equal(stored.question, "Old question");
  assert.deepEqual(traitBody(stored, "look", "New question"), {
    question: "New question",
    weight: 0.5,
    require_above: null,
    exclude_above: null,
  });
});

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

test("custom fractional settings accept full stored precision and presets disable hidden inputs", () => {
  for (const key of [
    "exploration_share",
    "freshness_weight",
    "search_target_exploration_share",
  ]) {
    const field = settingFields.find((field) => field.key === key);
    assert.equal(field.step, "any");
    assert.equal(settingPreset(field, 0.133), "custom");
  }
  assert.deepEqual(customSettingState("custom"), {
    hidden: false,
    disabled: false,
  });
  assert.deepEqual(customSettingState("0.1"), { hidden: true, disabled: true });
});
