import test from "node:test";
import assert from "node:assert/strict";
import { createOutcomeObserver } from "../src/outcomes.js";

test("only visible rows in a visible document count, with render and retry deduplication", async () => {
  let callback;
  const document = { visibilityState: "hidden", addEventListener(_, cb) { this.changed = cb; } };
  class Observer {
    constructor(cb) { callback = cb; }
    observe() {}
    disconnect() {}
  }
  const receipts = [];
  const observer = createOutcomeObserver({ document, Observer, send: async (...args) => receipts.push(args) });
  const row = {};
  observer.start("one");
  observer.observe(row, 3);
  callback([{ target: row, isIntersecting: true, intersectionRatio: 1 }]);
  assert.equal(receipts.length, 0);
  document.visibilityState = "visible";
  document.changed();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(receipts, [["one", [3]]]);
  observer.start("one");
  observer.observe(row, 3);
  callback([{ target: row, isIntersecting: true, intersectionRatio: 1 }]);
  assert.equal(receipts.length, 1);
  observer.start("two");
  observer.observe(row, 3);
  callback([{ target: row, isIntersecting: true, intersectionRatio: 0.1 }]);
  assert.equal(receipts.length, 1);
  callback([{ target: row, isIntersecting: true, intersectionRatio: 0.8 }]);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(receipts[1], ["two", [3]]);
});

test("a failed receipt retries on later visibility without blocking the interface", async () => {
  let callback;
  class Observer {
    constructor(cb) { callback = cb; }
    observe() {}
    disconnect() {}
  }
  let calls = 0;
  const observer = createOutcomeObserver({
    document: { visibilityState: "visible", addEventListener() {} }, Observer,
    send: async () => { if (++calls === 1) throw new Error("response lost"); },
  });
  const row = {};
  observer.start("one"); observer.observe(row, 5);
  const entry = [{ target: row, isIntersecting: true, intersectionRatio: 1 }];
  callback(entry);
  await new Promise(resolve => setImmediate(resolve));
  callback(entry);
  await new Promise(resolve => setImmediate(resolve));
  callback(entry);
  assert.equal(calls, 2);
});
