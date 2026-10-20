import test from "node:test";
import assert from "node:assert/strict";
import {
  createActivity,
  loginLink,
  runOutcome,
  readableMessage,
  runSummary,
} from "../src/activity.js";

function element(tag, text) {
  return {
    tag,
    text,
    children: [],
    hidden: false,
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value; },
    append(...nodes) {
      this.children.push(...nodes);
    },
    replaceChildren(...nodes) {
      this.children = nodes;
    },
  };
}
function fixture(api, onComplete = () => {}) {
  const messages = [],
    progressRoot = element("div");
  const activity = createActivity({
    api,
    el: element,
    button: (text, onclick) =>
      Object.assign(element("button", text), { onclick }),
    notify: (message) => messages.push(message),
    onComplete,
    progressRoot,
  });
  return { ...activity, messages, progressRoot };
}
const turn = () => new Promise((resolve) => setImmediate(resolve));
const all = node => [node, ...node.children.flatMap(all)];


test("past task progress is fetched on demand without starting a run", async () => {
  const calls = [];
  const activity = fixture(async (path) => {
    calls.push(path);
    if (path === "/api/runs") return [{ id: 7, kind: "sync", status: "failed", error: "Source unavailable" }];
    if (path === "/api/integrations") return [];
    if (path === "/api/runs/7") return { events_truncated: true, events: [
      { recorded_at: "2026-10-16T04:00:00Z", line: "Read 3 tracks from collection" },
    ] };
    assert.fail(`Unexpected request ${path}`);
  });
  const root = element("div");
  activity.mount(root);
  await turn();
  function all(node) { return [node, ...node.children.flatMap(all)]; }
  const control = all(root).find((node) => node.text === "Details");
  assert.ok(control);
  assert.deepEqual(calls.sort(), ["/api/integrations", "/api/runs"]);
  await control.onclick();
  assert.ok(all(root).some((node) => node.text?.includes("Read 3 tracks")));
  assert.ok(all(root).some((node) => node.text?.includes("Only recent progress is available")));
  await control.onclick();
  assert.equal(calls.filter((path) => path === "/api/runs/7").length, 1);
});

test("playlist mutation requires confirmation and cancellation makes no request", async (t) => {
  const original = globalThis.confirm;
  t.after(() => {
    globalThis.confirm = original;
  });
  globalThis.confirm = () => false;
  const activity = fixture(() =>
    assert.fail("Cancelled playlist must not run"),
  );
  assert.equal(await activity.startRun("playlist-sync"), null);
});

test("confirmed playlist submits once and returns terminal record", async (t) => {
  const original = globalThis.confirm;
  t.after(() => {
    globalThis.confirm = original;
  });
  globalThis.confirm = () => true;
  let calls = 0,
    completed;
  const activity = fixture(
    async (path, options) => {
      calls++;
      assert.equal(path, "/api/runs");
      assert.deepEqual(JSON.parse(options.body), {
        kind: "playlist-sync",
        params: {},
      });
      return { id: 3, kind: "playlist-sync", status: "done" };
    },
    (run) => {
      completed = run;
    },
  );
  assert.equal((await activity.startRun("playlist-sync")).status, "done");
  assert.equal(completed.id, 3);
  assert.equal(calls, 1);
});

test("another start is refused while the first submission is pending", async () => {
  let finish;
  const activity = fixture(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const first = activity.startRun("sync");
  assert.equal(await activity.startRun("links-match"), null);
  assert.match(activity.messages[0], /Another task is running/);
  finish({ id: 1, kind: "sync", status: "done" });
  await first;
});

test("completion refresh must finish before another task can start", async () => {
  let finish,
    calls = 0;
  const activity = fixture(
    async () => {
      calls++;
      return { id: 1, kind: "sync", status: "done" };
    },
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const first = activity.startRun("sync");
  await turn();
  assert.equal(await activity.startRun("links-match"), null);
  assert.equal(calls, 1);
  finish();
  await first;
});

test("poll failure stays busy and offers checking again rather than a duplicate run", async (t) => {
  const original = globalThis.setTimeout;
  globalThis.setTimeout = (callback) => queueMicrotask(callback);
  t.after(() => {
    globalThis.setTimeout = original;
  });
  let calls = 0;
  const activity = fixture(async () => {
    if (++calls === 1) return { id: 1, kind: "sync", status: "running" };
    throw new Error("Disconnected");
  });
  assert.equal(await activity.startRun("sync"), null);
  assert.ok(all(activity.progressRoot).some(node => /may still be running/.test(node.text)));
  assert.ok(all(activity.progressRoot).some(node => node.text === "Check again"));
  await activity.startRun("sync");
  assert.equal(calls, 2);
});

test("login instructions stay visible during connection and disappear on completion", async (t) => {
  const original = globalThis.setTimeout;
  globalThis.setTimeout = (callback) => { queueMicrotask(callback); };
  t.after(() => { globalThis.setTimeout = original; });
  let finish;
  let calls = 0;
  const activity = fixture(async () => {
    if (++calls === 1) return {
      id: 2, kind: "integrations-login", status: "running",
      events: [{ event: "login", message: "Open https://login.example/device to log in (code ABCD)" }],
    };
    return new Promise(resolve => { finish = resolve; });
  });
  const task = activity.startRun("integrations-login", { name: "example" });
  await turn();
  assert.ok(all(activity.progressRoot).some(node => node.text?.includes("ABCD")));
  assert.equal(activity.progressRoot.children.at(-1).href, "https://login.example/device");
  finish({ id: 2, kind: "integrations-login", status: "done" });
  await task;
  assert.ok(!all(activity.progressRoot).some(node => node.text?.includes("ABCD")));
  assert.equal(loginLink("javascript:alert(1)"), null);
});

test("mount reads history and connections without starting tasks", async () => {
  const calls = [];
  const activity = fixture(async (path, options) => {
    calls.push(path);
    assert.equal(options, undefined);
    return [];
  });
  activity.mount(element("main"));
  await turn();
  assert.deepEqual(calls.sort(), ["/api/integrations", "/api/runs"]);
  activity.unmount();
});

test("blocked and failed outcomes give recovery instructions", () => {
  assert.match(runOutcome({ kind: "sync", status: "blocked" }), /Connections.*setup instructions/);
  assert.match(
    runOutcome({ kind: "links-match", status: "failed" }),
    /try again/,
  );
});

test("technical progress is replaced but normal progress and useful failure reasons remain", () => {
  for (const word of [
    "judging",
    "model",
    "training",
    "fit",
    "score",
    "exploration",
    "weights",
    "probability",
  ]) {
    assert.equal(
      readableMessage(`Calculating ${word}`, true),
      "Updating recommendations…",
    );
  }
  assert.equal(
    readableMessage("Read 12 tracks from rekordbox", true),
    "Read 12 tracks from rekordbox",
  );
  assert.match(
    runOutcome({
      kind: "sync",
      status: "failed",
      error: "RuntimeError: Library folder missing",
    }),
    /Library folder missing/,
  );
  assert.equal(
    readableMessage("The judge is unavailable; check OPENAI_API_KEY."),
    "The music assessment is unavailable; check OPENAI_API_KEY.",
  );
});

test("refresh forgets detached connection buttons", async () => {
  const root = element("main");
  const activity = fixture(async (path, options) =>
    options?.method === "POST"
      ? { id: 1, kind: "collection-sync", status: "done" }
      : path === "/api/integrations"
        ? [
            {
              name: "test",
              label: "Example",
              enabled: true,
              capabilities: ["login"],
            },
          ]
        : path === "/api/runs"
          ? []
          : {},
  );
  activity.mount(root);
  await turn();
  const oldButton = all(root).find(node => node.text === "Connect Example");
  await activity.startRun("collection-sync");
  Object.defineProperty(oldButton, "disabled", {
    set() {
      assert.fail("Detached button retained");
    },
  });
  // A newly submitted task updates only the currently mounted controls.
  await activity.startRun("collection-sync");
});


test("completion has one dismissible receipt without a duplicate toast", async () => {
  const activity = fixture(async () => ({ id: 1, kind: "sync", status: "done", events: [{line: "Old log"}] }));
  await activity.startRun("sync");
  assert.deepEqual(activity.messages, []);
  assert.ok(!all(activity.progressRoot).some(node => node.text === "Old log"));
  const dismiss = all(activity.progressRoot).find(node => node.text === "Dismiss");
  assert.ok(dismiss);
  dismiss.onclick();
  assert.equal(activity.progressRoot.hidden, true);
});

test("successful receipts expire; failed receipts wait for dismissal", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const success = fixture(async () => ({ id: 1, kind: "sync", status: "done" }));
  await success.startRun("sync");
  assert.equal(success.progressRoot.hidden, false);
  t.mock.timers.tick(8000);
  assert.equal(success.progressRoot.hidden, true);
  const failed = fixture(async () => ({ id: 2, kind: "sync", status: "failed", error: "Missing library" }));
  await failed.startRun("sync");
  t.mock.timers.tick(8000);
  assert.equal(failed.progressRoot.hidden, false);
  assert.ok(all(failed.progressRoot).some(node => node.text?.includes("Missing library")));
  all(failed.progressRoot).find(node => node.text === "Dismiss").onclick();
  assert.equal(failed.progressRoot.hidden, true);
});

test("an earlier completion timer cannot hide a newer running task", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let calls = 0, finish;
  const activity = fixture(async () => {
    if (++calls === 1) return { id: 1, kind: "sync", status: "done" };
    return new Promise(resolve => { finish = resolve; });
  });
  await activity.startRun("sync");
  const second = activity.startRun("links-match");
  t.mock.timers.tick(8000);
  assert.equal(activity.progressRoot.hidden, false);
  finish({ id: 2, kind: "links-match", status: "done" });
  await second;
});

test("receipts summarise current recommendations and retain artwork problems", () => {
  const text = runSummary({ kind: "sync", result: { queue: { items: [1,2] }, enrichment: { failed: 1, deferred: 4 } } });
  assert.match(text, /2 current recommendations updated/);
  assert.match(text, /1 artwork lookup failed/);
  assert.match(text, /4 artwork lookups deferred/);
});


test("success expiry waits while the receipt is being used", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const activity = fixture(async () => ({ id: 1, kind: "sync", status: "done" }));
  let hovering = true;
  activity.progressRoot.matches = () => hovering;
  await activity.startRun("sync");
  t.mock.timers.tick(8000);
  assert.equal(activity.progressRoot.hidden, false);
  hovering = false;
  t.mock.timers.tick(8000);
  assert.equal(activity.progressRoot.hidden, true);
});

test("optional artwork warnings stay in activity and do not hold a success receipt open", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const run = { id: 1, kind: "sync", status: "done",
    result: { queue: { total: 1504 }, enrichment: { failed: 1, deferred: 4 } } };
  const activity = fixture(async (path, options) => options?.method === "POST" ? run : path === "/api/runs" ? [run] : path === "/api/integrations" ? [] : run);
  await activity.startRun("sync");
  const receipt = all(activity.progressRoot).map(node => node.text || "").join(" ");
  assert.match(receipt, /1504 current recommendations updated/);
  assert.doesNotMatch(receipt, /artwork|failed|deferred/);
  t.mock.timers.tick(8000);
  assert.equal(activity.progressRoot.hidden, true);
  const root = element("main");
  activity.mount(root);
  await turn();
  const history = all(root).map(node => node.text || "").join(" ");
  assert.match(history, /1 artwork lookup failed/);
  assert.match(history, /4 artwork lookups deferred/);
});
