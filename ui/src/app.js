import { createOutcomeObserver } from "./outcomes.js";
import { labels, safeUrl, dateLabel, queueNotice, saveReview } from "./core.js";
import { createPeople } from "./people.js";
import { createTuning } from "./tuning.js";
import { createActivity } from "./activity.js";
import { createCrates, createHistory, crateIdFromPath } from "./crates.js";
const $ = (s) => document.querySelector(s);
const phoneLayout = matchMedia("(max-width: 850px)");
let sheetOpen = false;
let sheetOrigin = null;
function openSheet(trackId) {
  if (!phoneLayout.matches) return;
  if (!sheetOpen) sheetOrigin = trackId;
  sheetOpen = true;
  const inspector = $("#inspector");
  inspector.classList.add("open");
  inspector.setAttribute("role", "dialog");
  inspector.setAttribute("aria-modal", "true");
  for (const node of document.querySelectorAll("main,.sidebar,.player"))
    node.inert = true;
  inspector.append($("#toast"));
  $("#close-detail").focus();
}
function closeSheet(restore = true) {
  const wasOpen = sheetOpen;
  sheetOpen = false;
  const inspector = $("#inspector");
  inspector.classList.remove("open");
  inspector.removeAttribute("role");
  inspector.removeAttribute("aria-modal");
  for (const node of document.querySelectorAll("main,.sidebar,.player"))
    node.inert = false;
  if (wasOpen) document.body.append($("#toast"));
  if (wasOpen && restore)
    document.querySelector(`[data-track-id="${sheetOrigin}"]`)?.focus();
  sheetOrigin = null;
}
function keepSheetFocus() {
  if (
    sheetOpen &&
    !document.querySelector("dialog[open]") &&
    !$("#inspector").contains(document.activeElement)
  )
    $("#close-detail").focus();
}
phoneLayout.addEventListener("change", () => {
  if (!phoneLayout.matches) closeSheet();
});
document.addEventListener("focusin", keepSheetFocus);
document.addEventListener(
  "keydown",
  (event) => {
    if (!sheetOpen || document.querySelector("dialog[open]")) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      closeSheet();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = [
      ...$("#inspector").querySelectorAll(
        'button,a[href],input,select,textarea,[tabindex="0"]',
      ),
    ].filter(
      (node) =>
        !node.disabled &&
        node.getClientRects().length &&
        !node.closest("[hidden]"),
    );
    const first = focusable[0],
      last = focusable.at(-1);
    if (
      event.shiftKey &&
      (document.activeElement === first ||
        !$("#inspector").contains(document.activeElement))
    ) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  },
  true,
);

const state = {
  view: "queue",
  items: [],
  selected: null,
  details: new Map(),
  pending: new Set(),
  uncertain: new Set(),
  total: 0,
  generation: 0,
  detailRequest: 0,
  crateId: null,
  undo: null,
};
const stored = (key) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const remember = (key, value) => {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* Session still works without storage. */
  }
};
const linkedToken = new URLSearchParams(location.hash.slice(1)).get("token");
let token =
  new URLSearchParams(location.hash.slice(1)).get("token") ||
  stored("crate-digger-token") ||
  "";
if (location.hash.includes("token=")) {
  remember("crate-digger-token", token);
  history.replaceState(null, "", location.pathname + location.search);
}
let enrolledCrate = linkedToken
  ? crateIdFromPath(stored("crate-digger-return-path") || "")
  : null;
if (!token && crateIdFromPath(location.pathname))
  remember("crate-digger-return-path", location.pathname);
function resumeRoute() {
  const id = crateIdFromPath(location.pathname) || enrolledCrate;
  changeView(id ? "crate" : "queue", id, false);
}
function theme(value) {
  document.documentElement.dataset.theme = value;
  remember("crate-digger-theme", value);
  $("#theme").textContent = value === "dark" ? "Light theme" : "Dark theme";
}
theme(stored("crate-digger-theme") || "dark");
$("#theme").onclick = () =>
  theme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(text, action, cls) {
  const b = el("button", text, cls);
  b.onclick = action;
  return b;
}
function showError(message) {
  $("#error").textContent = message;
  $("#error").hidden = !message;
}
function presentationSessionId() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),
    value => value.toString(16).padStart(2, "0")).join("");
}
const outcomeSession = (() => {
  try {
    const key = "crate-digger-presentation-session";
    const value = sessionStorage.getItem(key) || presentationSessionId();
    sessionStorage.setItem(key, value);
    return value;
  } catch {
    return presentationSessionId();
  }
})();
const outcomeObserver = createOutcomeObserver({
  document,
  Observer: IntersectionObserver,
  send: (presentation_id, track_ids) => api("/api/outcomes/display", {
    method: "POST", body: JSON.stringify({ presentation_id, track_ids }),
  }),
});

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      ...options.headers,
    },
  });
  if (response.status === 401) {
    openAuth();
    throw new Error("Connection refused. Check your API token.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new Error(
      response.status === 409
        ? "Another task is running. Wait for it to finish, then try again."
        : response.status === 422
          ? (typeof body.detail === "string"
              ? body.detail
              : (body.detail || []).map((issue) => issue.msg).join("; ")) ||
            "Check the values and try again."
          : "The request could not be completed. Try again or check Activity.",
    );
  return body;
}
function openAuth() {
  if (crateIdFromPath(location.pathname))
    remember("crate-digger-return-path", location.pathname);
  $("#token").value = token;
  if (!$("#auth").open) $("#auth").showModal();
}
$("#connect").onclick = openAuth;
$("#cancel-auth").onclick = () => $("#auth").close();
$("#auth-form").onsubmit = async (event) => {
  event.preventDefault();
  token = $("#token").value.trim();
  try {
    await api("/api/status");
    remember("crate-digger-token", token);
    $("#auth").close();
    resumeRoute();
  } catch (error) {
    $("#auth-error").textContent = error.message;
  }
};
function toast(message, undo = null) {
  state.undo = undo;
  $("#toast span").textContent = message;
  $("#toast").hidden = false;
  $("#undo").hidden = !undo;
}
$("#dismiss-toast").onclick = () => {
  $("#toast").hidden = true;
};
$("#undo").onclick = () => {
  const item = state.undo;
  if (item) review(item, "clear");
};
function currentItem() {
  return state.items.find((item) => item.track_id === state.selected);
}
function actions(item) {
  const group = el("div", null, "review-actions");
  for (const [value, label] of [
    ["up", "Like"],
    ["dismiss", "Skip"],
    ["down", "Dislike"],
  ]) {
    const b = button(
      label,
      (event) => {
        event.stopPropagation();
        review(item, value);
      },
      value === "up" ? "like" : "",
    );
    b.disabled =
      state.pending.has(item.track_id) || state.uncertain.has(item.track_id);
    b.setAttribute("aria-label", `${label} ${item.title}`);
    group.append(b);
  }
  return group;
}
function renderList() {
  outcomeObserver.start(state.presentationId);
  const container = $("#tracks");
  container.replaceChildren();
  $("#count").textContent =
    `${state.total} ${state.view === "reviewed" ? "reviewed tracks" : state.view === "crate" ? "tracks in this crate" : "tracks to discover"}`;
  $("#more").hidden =
    state.view !== "reviewed" || state.items.length >= state.total;
  if (!state.items.length) {
    const empty = el("div", null, "empty");
    empty.append(
      el(
        "h2",
        state.view === "reviewed"
          ? "No reviews here yet"
          : "Your queue is clear",
      ),
      el(
        "p",
        state.view === "reviewed"
          ? "Reviews will appear here as you listen."
          : "Sync your collection and tracklists to find more music.",
      ),
    );
    container.append(empty);
    return;
  }
  for (const item of state.items) {
    const row = el(
      "div",
      null,
      `track-row${state.selected === item.track_id ? " selected" : ""}`,
    );
    const select = button(
      "",
      () => selectTrack(item.track_id, true),
      "track-select",
    );
    const title = el("div", null, "track-title");
    title.append(el("strong", item.title), el("span", item.artist));
    const facts = el("div", null, "track-facts");
    facts.append(
      el("span", item.facts?.djs?.join(", ") || "No DJ credits"),
      el("span", item.facts?.events?.join(", ") || ""),
    );
    select.append(
      el("span", "◉", "record small"),
      title,
      facts,
      el(
        "time",
        dateLabel(
          state.view === "reviewed" ? item.reviewed_at : item.facts?.last_seen,
        ),
        "last-seen",
      ),
    );
    select.dataset.trackId = String(item.track_id);
    select.setAttribute(
      "aria-current",
      state.selected === item.track_id ? "true" : "false",
    );
    row.append(select);
    if (item.verdict) row.append(el("span", labels[item.verdict], "verdict"));
    else row.append(actions(item));
    container.append(row);
    outcomeObserver.observe(row, item.track_id);
  }
  $("#count").textContent =
    `${state.total} ${state.view === "reviewed" ? "reviewed tracks" : state.view === "crate" ? "tracks in this crate" : "tracks to discover"}`;
  $("#more").hidden =
    state.view !== "reviewed" || state.items.length >= state.total;
}
async function selectTrack(id, mobile = false) {
  const generation = state.generation;
  const request = ++state.detailRequest;
  const current = () =>
    generation === state.generation &&
    request === state.detailRequest &&
    state.selected === id;
  state.selected = id;
  renderList();
  if (mobile) openSheet(id);
  const item = currentItem();
  if (!item) return;
  renderPlayer(item);
  $("#detail").replaceChildren(el("p", "Loading track details…", "muted"));
  try {
    let detail = state.details.get(id);
    if (!detail) {
      detail = await api(`/api/tracks/${id}`);
      if (!current()) return;
      state.details.set(id, detail);
    }
    if (current()) renderDetail(item, detail);
  } catch (error) {
    if (current())
      $("#detail").replaceChildren(
        el("p", error.message),
        button("Try again", () => selectTrack(id)),
      );
  }
}
function renderPlayer(item) {
  $("#playing").replaceChildren(
    el("strong", item.title),
    el("span", item.artist),
  );
  const links = (item.links || []).filter((link) => safeUrl(link.url));
  $("#player-link").replaceChildren(
    ...links.map((link) => {
      const a = el(
        "a",
        `Open in ${link.label || link.provider}`,
        "provider-link",
      );
      a.href = safeUrl(link.url);
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      return a;
    }),
  );
  if (!links.length)
    $("#player-link").append(el("span", "No listening link yet", "muted"));
}
function section(title, lines) {
  const section = el("section", null, "fact-section");
  section.append(el("h3", title), ...lines.map((line) => el("p", line)));
  return section;
}
function curatorNames(appearance) {
  const names = el("div", null, "curator-names");
  if (appearance.kind === "set" && appearance.curators?.length) {
    for (const name of appearance.curators)
      names.append(people.preferenceControl(name, "dj"));
  } else
    names.append(
      el("strong", appearance.curators?.join(", ") || appearance.title),
    );
  return names;
}
function renderDetail(item, detail) {
  const facts = (state.view === "crate" ? item.facts : detail.facts) || {};
  const root = $("#detail");
  root.replaceChildren();
  root.append(
    el("div", "◉", "record hero-record"),
    el("h2", item.title),
    el("p", item.artist, "artist"),
    actions(item),
  );
  if (item.verdict || detail.review) {
    root.append(
      el("p", labels[item.verdict || detail.review], "verdict"),
      button("Clear review", () => review(item, "clear")),
    );
  }
  const played = el("section", null, "fact-section");
  played.append(el("h3", "Where it’s been played"));
  const appearances = detail.appearances || [];
  if (!appearances.length)
    played.append(el("p", "No set details available yet.", "muted"));
  for (const appearance of appearances) {
    const entry = el("div", null, "appearance");
    entry.append(
      curatorNames(appearance),
      el("span", appearance.event || appearance.title),
      el("time", dateLabel(appearance.recorded_at)),
    );
    if (safeUrl(appearance.url)) {
      const link = el("a", "View tracklist");
      link.href = safeUrl(appearance.url);
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      entry.append(link);
    }
    played.append(entry);
  }
  root.append(played);
  const signals = (facts.signals || [])
    .filter((signal) => signal.value != null)
    .map((signal) => `${signal.value} ${signal.label}`);
  if (signals.length) root.append(section("Around the scene", signals));
  if (facts.co_played_owned?.length)
    root.append(section("Alongside your records", facts.co_played_owned));
  if (facts.credits?.length) {
    const credits = el("section", null, "fact-section");
    credits.append(el("h3", "Credits"));
    for (const credit of facts.credits) {
      const line = el("div", null, "credit-line");
      line.append(
        people.preferenceControl(credit.name, "producer"),
        el("span", credit.role, "muted"),
      );
      credits.append(line);
    }
    root.append(credits);
  }
  if (facts.genres?.length)
    root.append(section("Set genres", [facts.genres.join(", ")]));
  if (facts.charts?.length)
    root.append(section("Charts and playlists", facts.charts));
  const listening = el("div", null, "mobile-listening");
  for (const provider of item.links || []) {
    if (!safeUrl(provider.url)) continue;
    const link = el(
      "a",
      `Open in ${provider.label || provider.provider}`,
      "provider-link",
    );
    link.href = safeUrl(provider.url);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    listening.append(link);
  }
  if (listening.children.length) root.append(listening);
  keepSheetFocus();
}
async function review(item, verdict) {
  const id = item.track_id;
  if (state.pending.has(id) || state.uncertain.has(id)) return;
  state.pending.add(id);
  const previous = item.verdict;
  item.verdict = verdict === "clear" ? null : verdict;
  const sameOrigin =
    (item.crate_id || null) === (state.view === "crate" ? state.crateId : null);
  const next = state.items
    .slice(state.items.findIndex((track) => track.track_id === id) + 1)
    .find((track) => !track.verdict && !state.pending.has(track.track_id));
  renderList();
  if (next && sameOrigin && ["queue", "crate"].includes(state.view))
    selectTrack(next.track_id);
  else if (state.selected === id)
    renderDetail(item, state.details.get(id) || {});
  toast(
    verdict === "clear" ? "Clearing review…" : `${labels[verdict]} — saving…`,
  );
  const result = await saveReview(api, id, verdict, item.crate_id);
  state.pending.delete(id);
  state.details.delete(id);
  if (result.unknown) {
    state.uncertain.add(id);
    item.verdict = previous;
    toast(
      "Could not confirm the review. Refresh to check before trying again.",
    );
  } else {
    item.verdict = result.verdict;
    toast(
      result.saved
        ? verdict === "clear"
          ? "Review cleared"
          : `${labels[verdict]}${result.reconciled ? ". Saved, but recommendations could not refresh." : ""}`
        : "Review was not saved. Please try again.",
      result.saved && verdict !== "clear" ? { ...item } : null,
    );
  }
  const visibleItem = state.items.find((track) => track.track_id === id);
  if (visibleItem) visibleItem.verdict = item.verdict;
  if (["queue", "reviewed", "crate"].includes(state.view)) {
    renderList();
    if (state.selected === id) selectTrack(id);
  }
}
async function load(append = false) {
  outcomeObserver.start(null);
  if (views[state.view]) {
    $("#refresh").disabled = false;
    return views[state.view].mount($("#workspace"));
  }
  const generation = ++state.generation;
  showError("");
  $("#refresh").disabled = true;
  if (!append) {
    $("#tracks").replaceChildren(
      el(
        "p",
        "Preparing your tracks… The first load may take a little longer.",
        "empty",
      ),
    );
    $("#more").hidden = true;
  }
  try {
    const query =
      state.view === "reviewed"
        ? `/api/tracks/reviewed?limit=50&offset=${append ? state.items.length : 0}&${new URLSearchParams($("#verdict-filter").value ? { verdict: $("#verdict-filter").value } : {})}`
        : state.view === "crate"
          ? `/api/crates/${state.crateId}`
          : "/api/queue";
    const data = await api(query, state.view === "reviewed" ? {} : {
      headers: { "X-Presentation-Session": outcomeSession },
    });
    if (generation !== state.generation) return;
    const incoming =
      state.view === "crate"
        ? data.items.map((item) => ({ ...item, crate_id: data.id }))
        : data.items;
    state.items = append ? [...state.items, ...incoming] : incoming;
    if (state.view === "crate") {
      $("#heading").textContent = data.name || "Saved crate";
      $("#eyebrow").textContent =
        `${data.kind === "regular" ? "Regular" : "Requested"} crate · ${dateLabel(data.created_at)}`;
      $("#crate-info").replaceChildren(
        el("p", "Original order, with your latest verdicts.", "muted"),
      );
      const request = data.request || {};
      const description = [
        ["intent", "Ask"],
        ["selector", "DJ"],
        ["event", "Event or title"],
        ["genre", "Set genre"],
      ]
        .filter(([key]) => request[key])
        .map(([key, label]) => `${label}: ${request[key]}`)
        .join(" · ");
      if (description) $("#crate-info").append(el("p", description, "muted"));
      const link = el("a", "Link to this crate");
      link.href = `/crates/${data.id}`;
      $("#crate-info").append(
        link,
        button("All crates", () => changeView("crates")),
      );
      remember("crate-digger-return-path", "");
      enrolledCrate = null;
    }
    state.presentationId = data.presentation_id || null;
    state.total = data.total ?? state.items.length;
    state.details.clear();
    state.uncertain.clear();
    const message = queueNotice(data.notes, false, data.spend);
    $("#notice").textContent = message;
    $("#notice").hidden = !message;
    renderList();
    if (state.items.length)
      selectTrack(
        state.items.some((item) => item.track_id === state.selected)
          ? state.selected
          : state.items[0].track_id,
      );
    else {
      state.selected = null;
      $("#playing").replaceChildren(el("strong", "Select a track"));
      $("#player-link").replaceChildren();
      $("#detail").replaceChildren(
        el("p", "Choose a track when your list is ready.", "empty"),
      );
      const status = await api("/api/status");
      if (generation !== state.generation) return;
      const steps = (status.next_steps || []).filter(
        (step) => !/judge|model|weights/i.test(step),
      );
      $("#tracks").append(...steps.map((step) => el("p", step, "setup-step")));
    }
  } catch (error) {
    if (generation === state.generation) {
      showError(error.message);
      if (!append)
        $("#tracks").replaceChildren(
          button("Try again", () => load(), "retry"),
        );
    }
  } finally {
    if (generation === state.generation) $("#refresh").disabled = false;
  }
}
const activity = createActivity({
  api,
  el,
  button,
  notify: toast,
  progressRoot: $("#run"),
  onComplete: async (run) => {
    state.details.clear();
    if (run.kind === "crates-create") {
      if (run.status === "done" && run.result?.id)
        changeView("crate", run.result.id);
      return;
    }
    if (["queue", "reviewed", "crate"].includes(state.view)) await load();
  },
});
const people = createPeople({
  api,
  el,
  button,
  startRun: activity.startRun,
  notify: toast,
  onPreferenceChange: () => {
    state.details.clear();
    if (
      ["queue", "reviewed", "crate"].includes(state.view) &&
      state.selected !== null
    ) {
      selectTrack(state.selected);
    }
  },
});
const tuning = createTuning({ api, el, button, notify: toast });
const openCrate = (id) => changeView("crate", id);
const crates = createCrates({
  api,
  el,
  button,
  startRun: activity.startRun,
  openCrate,
});
const lookingBack = createHistory({ api, el, button, openCrate });
const views = { people, tuning, activity, crates, history: lookingBack };
function changeView(view, crateId = null, push = true) {
  outcomeObserver.start(null);
  closeSheet(false);
  for (const module of Object.values(views)) module.unmount();
  state.generation++;
  state.view = view;
  state.crateId = crateId;
  const path = view === "crate" ? `/crates/${crateId}` : "/";
  if (push && location.pathname !== path) history.pushState(null, "", path);
  if (!push && location.pathname !== path) history.replaceState(null, "", path);
  if (view !== "crate") remember("crate-digger-return-path", "");
  state.selected = null;
  state.items = [];
  state.total = 0;
  const listening = ["queue", "reviewed", "crate"].includes(view);
  const titles = {
    queue: ["Queue", "Find your next record"],
    reviewed: ["Reviewed", "Your recent listening"],
    people: ["People", "Selectors and producers"],
    tuning: ["Tuning", "Make room for your taste"],
    activity: ["Activity", "Your library at work"],
    crates: ["Crates", "Saved selections"],
    crate: ["Saved crate", "Your selection"],
    history: ["Looking back", "Your listening over time"],
  };
  $("#heading").textContent = titles[view][0];
  $("#eyebrow").textContent = titles[view][1];
  $(".list-heading span:last-child").textContent =
    view === "reviewed" ? "Reviewed" : "Last played";
  $("#ask-form").hidden = view !== "queue";
  $("#ask-help").hidden = view !== "queue";
  $("#review-filter").hidden = view !== "reviewed";
  $("#crate-info").hidden = view !== "crate";
  $("#crate-info").replaceChildren();
  for (const selector of [".list-heading", "#tracks", "#inspector"])
    $(selector).hidden = !listening;
  $("#workspace").hidden = listening;
  $("#more").hidden = true;
  $("#notice").hidden = true;
  $(".shell").classList.toggle("wide", !listening);
  document.querySelectorAll("[data-view]").forEach((b) => {
    b.classList.toggle(
      "active",
      b.dataset.view === view ||
        (view === "crate" && b.dataset.view === "crates"),
    );
    b.setAttribute(
      "aria-current",
      b.dataset.view === view ||
        (view === "crate" && b.dataset.view === "crates")
        ? "page"
        : "false",
    );
  });
  $("#inspector").classList.remove("open");
  showError("");
  load();
}
document.querySelectorAll("[data-view]").forEach((b) => {
  b.onclick = () => changeView(b.dataset.view);
});
$("#refresh").onclick = () => load();
$("#more").onclick = () => load(true);
$("#verdict-filter").onchange = () => load();
$("#ask-form").onsubmit = async (event) => {
  event.preventDefault();
  const intent = $("#ask").value.trim();
  if (!intent) {
    $("#ask").focus();
    return;
  }
  const submit = $("#ask-form button");
  submit.disabled = true;
  try {
    await activity.startRun("crates-create", { intent });
  } finally {
    submit.disabled = false;
  }
};
$("#close-detail").onclick = () => closeSheet();
let touch = null;
$("#detail").addEventListener(
  "touchstart",
  (event) => {
    if (!event.target.closest("button,a"))
      touch = {
        x: event.changedTouches[0].clientX,
        y: event.changedTouches[0].clientY,
      };
  },
  { passive: true },
);
$("#detail").addEventListener(
  "touchend",
  (event) => {
    if (!touch) return;
    const dx = event.changedTouches[0].clientX - touch.x;
    const dy = event.changedTouches[0].clientY - touch.y;
    touch = null;
    if (Math.abs(dx) > 100 && Math.abs(dy) < 50 && currentItem())
      review(currentItem(), dx > 0 ? "up" : "dismiss");
  },
  { passive: true },
);
document.addEventListener("keydown", (event) => {
  if (
    !["queue", "reviewed", "crate"].includes(state.view) ||
    document.querySelector("dialog[open]") ||
    event.target.closest("input,textarea,select,[contenteditable]") ||
    $("#auth").open ||
    event.ctrlKey ||
    event.metaKey ||
    event.altKey
  )
    return;
  const key = event.key.toLowerCase();
  if (key === "escape") closeSheet();
  if (key === "u" && state.undo) {
    event.preventDefault();
    review(state.undo, "clear");
  }
  if (["l", "s", "d"].includes(key) && currentItem()) {
    event.preventDefault();
    review(currentItem(), { l: "up", s: "dismiss", d: "down" }[key]);
  }
  if (["arrowdown", "arrowup"].includes(key)) {
    event.preventDefault();
    const index = state.items.findIndex(
      (item) => item.track_id === state.selected,
    );
    const item =
      state.items[
        Math.max(
          0,
          Math.min(
            state.items.length - 1,
            index + (key === "arrowdown" ? 1 : -1),
          ),
        )
      ];
    if (item) {
      selectTrack(item.track_id);
      document
        .querySelector(".track-row.selected")
        ?.scrollIntoView({ block: "nearest" });
    }
  }
});
$("#sync").onclick = async () => {
  $("#sync").disabled = true;
  try {
    await activity.startRun("sync");
  } finally {
    $("#sync").disabled = false;
  }
};
window.addEventListener("popstate", () => {
  const id = crateIdFromPath(location.pathname);
  changeView(id ? "crate" : "queue", id, false);
});
if (token) resumeRoute();
else openAuth();
