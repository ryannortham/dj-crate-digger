import test from "node:test";
import assert from "node:assert/strict";
import { addParams, planReason, preferenceRequest } from "../src/people.js";

test("preference updates keep DJ and producer roles independent", () => {
  for (const role of ["dj", "producer"]) {
    const [path, request] = preferenceRequest("Same Name", role, "favourite");
    assert.equal(path, "/api/prefs");
    assert.deepEqual(JSON.parse(request.body), {
      name: "Same Name",
      role,
      preference: "favourite",
    });
  }
});
test("Normal removes only the selected role and encodes the name", () => {
  const [path, request] = preferenceRequest("A & B", "dj", "");
  assert.equal(request.method, "DELETE");
  const params = new URL(path, "https://local.test").searchParams;
  assert.equal(params.get("role"), "dj");
  assert.equal(params.get("name"), "A & B");
});
test("invalid preference levels cannot be sent", () => {
  assert.throws(() => preferenceRequest("Name", "dj", "rank-first"));
  assert.throws(() => preferenceRequest("Name", "artist", "more"));
});
test("search reasons use evidence without model terminology", () => {
  const reason = planReason({
    pool: "yield",
    score: 9,
    yield: 7,
    tracklists: 12,
    good_finds: 3,
    preference: "favourite",
    collection: 2,
  });
  assert.match(reason, /favourites/);
  assert.match(reason, /collection and listening evidence/);
  assert.doesNotMatch(reason, /yield|score|model|explor|fit/i);
  assert.match(
    planReason({ pool: "explore", tracklists: 0 }),
    /credited in your collection/,
  );
});
test("tracklist add accepts a link or pasted tracks without ambiguous payloads", () => {
  assert.deepEqual(addParams(" https://example.com/set ", "", ""), {
    url: "https://example.com/set",
  });
  assert.deepEqual(addParams("", " Artist - Title ", " My set "), {
    text: "Artist - Title",
    title: "My set",
  });
  assert.deepEqual(addParams("", "Artist - Title", ""), {
    text: "Artist - Title",
  });
  assert.throws(() => addParams("", "", ""));
  assert.throws(() =>
    addParams("https://example.com/set", "Artist - Title", ""),
  );
  assert.throws(() => addParams("javascript:alert(1)", "", ""));
});

import { createPeople } from "../src/people.js";
function fixtureDom() {
  const el = (tag, text = null) => ({
    tag,
    textContent: text,
    children: [],
    attributes: {},
    append(...nodes) {
      this.children.push(...nodes);
    },
    replaceChildren(...nodes) {
      this.children = nodes;
    },
    setAttribute(name, value) {
      this.attributes[name] = value;
    },
  });
  const button = (text, onclick) =>
    Object.assign(el("button", text), { onclick });
  return { el, button };
}
const settle = () => new Promise((resolve) => setImmediate(resolve));
const emptyDirectory = { items: [], limit: 30, offset: 0, total: 0 };
test("late directory response cannot render after unmount", async () => {
  const dom = fixtureDom();
  let resolve;
  const people = createPeople({
    ...dom,
    api: () =>
      new Promise((done) => {
        resolve = done;
      }),
    notify() {},
  });
  const root = dom.el("main");
  people.mount(root);
  const content = root.children.at(-1);
  people.unmount();
  resolve(emptyDirectory);
  await settle();
  assert.equal(content.children[0].textContent, "Loading…");
});
test("preference response after navigation does not reload the new view", async () => {
  const dom = fixtureDom();
  let resolveSave;
  let reads = 0;
  const people = createPeople({
    ...dom,
    notify() {},
    api: async (_, options) => {
      if (options)
        return new Promise((resolve) => {
          resolveSave = resolve;
        });
      reads++;
      return emptyDirectory;
    },
  });
  people.mount(dom.el("main"));
  await settle();
  const control = people.preferenceControl("Name", "dj", null);
  control.value = "favourite";
  const save = control.onchange();
  people.unmount();
  people.mount(dom.el("main"));
  await settle();
  resolveSave([]);
  await save;
  assert.equal(reads, 2);
});


test("search coverage explains fallback without numeric scores or internal fields", async () => {
  const { planCoverage } = await import("../src/people.js");
  assert.match(planCoverage({ method: "deterministic", population: 20, cache_coverage: 8 }), /Provisional search order.*8 of 20/);
  assert.match(planCoverage({ method: "judged", population: 20, cache_coverage: 20 }), /uses those assessments.*20 of 20/);
  assert.equal(planCoverage(null), "");
});
