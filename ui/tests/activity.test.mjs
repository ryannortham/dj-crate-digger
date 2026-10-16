import test from "node:test";
import assert from "node:assert/strict";
import {
  createActivity,
  loginLink,
  runOutcome,
  readableMessage,
} from "../src/activity.js";

function element(tag, text) {
  return {
    tag,
    text,
    children: [],
    hidden: false,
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
  const control = all(root).find((node) => node.text === "Show saved progress");
  assert.ok(control);
  assert.deepEqual(calls.sort(), ["/api/integrations", "/api/runs"]);
  await control.onclick();
  assert.ok(all(root).some((node) => node.text?.includes("Read 3 tracks")));
  assert.ok(all(root).some((node) => node.text?.includes("Earlier progress expired")));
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
  assert.match(activity.messages[0], /may still be running/);
  assert.equal(activity.progressRoot.children[1].text, "Check again");
  await activity.startRun("sync");
  assert.equal(calls, 2);
});

test("login progress exposes its HTTPS link and device code", async () => {
  const activity = fixture(async () => ({
    id: 2,
    kind: "integrations-login",
    status: "done",
    events: [
      {
        event: "login",
        message: "Open https://login.example/device to log in (code ABCD)",
      },
    ],
  }));
  await activity.startRun("integrations-login", { name: "example" });
  assert.ok(
    activity.progressRoot.children.some((node) => node.text?.includes("ABCD")),
  );
  assert.equal(
    activity.progressRoot.children.at(-1).href,
    "https://login.example/device",
  );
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
  assert.match(runOutcome({ kind: "sync", status: "blocked" }), /--headed/);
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
  const oldButton = root.children[2].children[1].children.at(-1);
  await activity.startRun("collection-sync");
  Object.defineProperty(oldButton, "disabled", {
    set() {
      assert.fail("Detached button retained");
    },
  });
  // A newly submitted task updates only the currently mounted controls.
  await activity.startRun("collection-sync");
});
