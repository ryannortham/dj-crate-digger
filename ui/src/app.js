import { createDig } from "./dig.js";
import { createPlayback } from "./playback.js";
import "./layout.js";
import { createOutcomeObserver } from "./outcomes.js";
import { cover, portrait } from "./media.js";
import { safeUrl, dateLabel, queueNotice, saveReview } from "./core.js";
import { createPeople } from "./people.js";
import { createTuning } from "./tuning.js";
import { createActivity } from "./activity.js";
import { createCrates, crateIdFromPath } from "./crates.js";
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
  for (const node of document.querySelectorAll("main,.sidebar,.player,.topbar"))
    node.inert = true;
  inspector.append($("#toast"));
  $("#close-detail").after($("#undo"));
  placePlayer();
  $("#close-detail").focus();
}
function closeSheet(restore = true) {
  const wasOpen = sheetOpen;
  sheetOpen = false;
  const inspector = $("#inspector");
  inspector.classList.remove("open");
  inspector.removeAttribute("role");
  inspector.removeAttribute("aria-modal");
  for (const node of document.querySelectorAll("main,.sidebar,.player,.topbar"))
    node.inert = false;
  if (wasOpen) {
    document.body.append($("#toast"));
    $(".header-actions").prepend($("#undo"));
  }
  if (wasOpen && restore)
    (document.querySelector(`[data-track-id="${sheetOrigin}"]`) ||
      document.querySelector(`[data-track-id="${state.selected}"]`) ||
      $("#refresh"))?.focus();
  placePlayer();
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
  placePlayer();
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
        'button,a[href],input,select,textarea,iframe,[tabindex="0"]',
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
  view: "dig",
  items: [],
  selected: null,
  details: new Map(),
  pending: new Set(),
  uncertain: new Set(),
  total: 0,
  assessment: null,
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
// Remove credentials saved by older versions; browser access is now automatic.
if (new URLSearchParams(location.hash.slice(1)).has("token"))
  history.replaceState(null, "", location.pathname + location.search);
try {
  localStorage.removeItem("crate-digger-token");
  localStorage.removeItem("crate-digger-return-path");
} catch {
  /* Browser access also works without local storage. */
}
function resumeRoute() {
  const id = crateIdFromPath(location.pathname);
  const requested = new URLSearchParams(location.search).get("view");
  const view = ["queue", "reviewed", "people", "tuning", "connections", "crates"].includes(requested) ? requested : "dig";
  changeView(id ? "crate" : view, id, false);
}
function theme(value) {
  document.documentElement.dataset.theme = value;
  remember("crate-digger-theme", value);
  $("#theme").replaceChildren(icon(value === "dark" ? "sun" : "moon"));
  $("#theme").setAttribute("aria-label", value === "dark" ? "Light theme" : "Dark theme");
  $("#theme").title = value === "dark" ? "Light theme" : "Dark theme";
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
function icon(name) {
  const paths = {
    tidal: "M2.6667 2.40002L0 5.06646L2.6667 7.7329L5.33341 5.06646L2.6667 2.40002Z M5.33354 5.06849L8.00024 2.40206L10.6668 5.06832L13.3333 2.40206L16 5.06849L13.3333 7.73493L10.6668 5.06832L8.00036 7.73482L10.6661 10.4003L7.99939 13.0667L5.33268 10.4003L7.99928 7.73396L5.33354 5.06849Z",
    up: "M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z",
    dismiss: "m6 5 10 7L6 19Z M19 5v14",
    down: "M7 14V3H3v11h4Zm0-9h10a2 2 0 0 1 2 2l-1 7h-6l1 5c0 2-2 3-3 1l-3-6",
    dig: "M10 18a8 8 0 1 1 0-16 8 8 0 0 1 0 16m6-2 6 6",
    queue: "M3 6h18M3 12h18M3 18h12",
    reviewed: "m5 12 4 4L19 6",
    crates: "M3 6h6l2 3h10v11H3Z M3 6V3h6l2 3h10v3",
    sun: "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5 19 19 M5 19l1.5-1.5 M17.5 6.5 19 5",
    moon: "M20.9 13a9 9 0 0 1-9.9-9.9A9 9 0 1 0 20.9 13Z",
    help: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3 M12 17h.01",
    people: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M17 4a4 4 0 0 1 0 7 M22 21v-2a4 4 0 0 0-3-4",
    tuning: "M3 6h18M3 12h18M3 18h18 M7 3v6M16 9v6M10 15v6",
    activity: "m2 12 5 0 3-8 4 16 3-8h5",
  };
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", name === "tidal" ? "0 0 16 16" : "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", name === "tidal" ? "tidal-logo" : "icon");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", paths[name] || paths.crates);
  svg.append(path);
  return svg;
}
$(".brand").firstChild.replaceWith(icon("activity"));
$(".shortcut-symbol").replaceWith(icon("help"));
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
  const request = () => fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: {
      "X-Crate-Digger-Web": "1",
      "Content-Type": "application/json",
      ...options.headers,
    },
  });
  let response = await request();
  if (response.status === 401) {
    // Reconnect automatically after the server restarts or the cookie expires.
    await fetch("/", { credentials: "same-origin", cache: "no-store" });
    response = await request();
  }
  if (response.status === 401)
    throw new Error("Could not connect to your library. Allow cookies, then try again.");
  const body = await response.json().catch(() => ({}));
  if (response.status === 422 && Array.isArray(body.detail) &&
      /^\/api\/people\/(history|search)\?/.test(path) &&
      body.detail.some(issue => issue.loc?.[0] === "path" && issue.loc?.[1] === "person_id"))
    throw new Error("Restart Crate Digger to finish this update, then refresh the page.");
  if (!response.ok)
    throw new Error(
      response.status === 409
        ? "Another task is running. Wait for it to finish, then try again."
        : response.status === 422 || response.status === 502
          ? (typeof body.detail === "string"
              ? body.detail
              : (body.detail || []).map((issue) => issue.msg).join("; ")) ||
            "Check the values and try again."
          : "The request could not be completed. Try again or check Dig activity.",
    );
  return body;
}
function toast(message) {
  $("#toast span").textContent = message;
  $("#toast").hidden = false;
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
    ["down", "Dislike"],
    ["dismiss", "Skip"],
    ["up", "Like"],
  ]) {
    const b = button(
      label,
      (event) => {
        event.stopPropagation();
        review(item, value);
      },
      `review-${value}`,
    );
    const symbol = icon(value);
    symbol.setAttribute("aria-hidden", "true");
    b.replaceChildren(symbol);
    b.title = label;
    b.setAttribute("aria-pressed", String(item.verdict === value));
    b.disabled =
      state.pending.has(item.track_id) || state.uncertain.has(item.track_id);
    b.setAttribute("aria-label", `${label} ${item.title}`);
    group.append(b);
  }
  return group;
}
function renderReviewControls(item) {
  const root = $("#detail-actions");
  const controls = actions(item);
  root.replaceChildren(controls);

}
function renderList() {
  outcomeObserver.start(state.presentationId);
  const container = $("#tracks");
  container.replaceChildren();
  $("#count").textContent =
    `${state.total} ${state.view === "reviewed" ? "reviewed tracks" : state.view === "crate" ? "tracks in this crate" : "tracks to discover"}`;
  $("#more").hidden =
    !["queue", "reviewed"].includes(state.view) || state.items.length >= state.total;
  if (!state.items.length) {
    const empty = el("div", null, "empty");
    empty.append(
      el(
        "h2",
        state.view === "reviewed"
          ? "No reviews here yet"
          : state.view === "queue" && state.assessment?.status === "blocked"
            ? "Waiting for taste assessments"
          : "No current recommendations",
      ),
      el(
        "p",
        state.view === "reviewed"
          ? "Reviews will appear here as you listen."
          : state.view === "queue" && state.assessment?.status === "blocked"
            ? "Your tracks are still here. Recommendations will appear when their taste assessments are ready."
          : "Start a new dig to find more music.",
      ),
    );
    container.append(empty);
    return;
  }
  for (const [index, item] of state.items.entries()) {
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
    const djs = item.facts?.dj_people || [];
    const names = item.facts?.djs || djs.map(person => person.name);
    facts.title = names.join(", ") || "No DJ credits";
    facts.setAttribute("aria-label", facts.title);
    for (const person of djs.slice(0, 3)) facts.append(portrait(person));
    if (!djs.length) facts.append(el("span", names.join(", ") || "—"));
    if (djs.length > 3) facts.append(el("span", `+${djs.length - 3}`, "portrait-count"));
    const latestSet = el("span", item.facts?.latest_set || "—", "track-set");
    latestSet.title = item.facts?.latest_set || "";
    select.append(
      el("span", String(item.rank ?? index + 1), "row-number"),
      cover(item, "row-cover"),
      title,
      facts,
      latestSet,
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
    row.append(actions(item));
    container.append(row);
    outcomeObserver.observe(row, item.track_id);
  }
  $("#count").textContent =
    `${state.total} ${state.view === "reviewed" ? "reviewed tracks" : state.view === "crate" ? "tracks in this crate" : "tracks to discover"}`;
  $("#more").hidden =
    !["queue", "reviewed"].includes(state.view) || state.items.length >= state.total;
}
async function selectTrack(id, mobile = false) {
  const generation = state.generation;
  const request = ++state.detailRequest;
  const current = () =>
    generation === state.generation &&
    request === state.detailRequest &&
    state.selected === id;
  const changed = state.selected !== id;
  state.selected = id;
  for (const row of document.querySelectorAll(".track-select")) {
    const selected = row.dataset.trackId === String(id);
    row.setAttribute("aria-current", selected ? "true" : "false");
    row.parentElement.classList.toggle("selected", selected);
  }
  if (mobile) openSheet(id);
  const item = currentItem();
  if (!item) return;
  renderPlayer(item);
  if (changed) $("#inspector").scrollTop = 0;
  renderTrackHeading(item);
  renderReviewControls(item);
  if (!state.details.has(id)) {
    const content = $("#detail-content");
    content.style.minHeight = `${content.getBoundingClientRect().height}px`;
    content.setAttribute("aria-busy", "true");
    content.replaceChildren(el("p", "Loading track details…", "detail-loading muted"));
  }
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
      $("#detail-content").replaceChildren(
        el("p", error.message),
        button("Try again", () => selectTrack(id)),
      );
  } finally {
    if (current()) {
      $("#detail-content").style.minHeight = "";
      $("#detail-content").removeAttribute("aria-busy");
    }
  }
}
async function navigatePlayback(direction) {
  const index = state.items.findIndex(item => item.track_id === state.selected);
  const next = state.items[index + direction];
  if (!next) return;
  if (state.view === "dig") return playHistoryTrack(next, state.items);
  await selectTrack(next.track_id);
  if (state.selected === next.track_id && activePlayer) await playback.play();
}
const playback = createPlayback(api, {
  previous: () => navigatePlayback(-1), next: () => navigatePlayback(1),
});
let activePlayer = null;
function clearPlayer() {
  playback.clear();
  activePlayer = null;
  document.body.classList.remove("has-player", "has-dig-track");
  $("#playback-links").replaceChildren();
  $("#playing").onclick = null;
}
function placePlayer() {
  if (!activePlayer) return;
  const target = phoneLayout.matches && sheetOpen ? $("#sheet-embed") : $("#compact-playback");
  if (target && activePlayer.parentElement !== target) target.append(activePlayer);
}
function renderPlayer(item) {
  const available = (item.links || []).some(link => link.provider === "tidal");
  if (available) {
    playback.select(item);
    activePlayer = playback.root;
  } else {
    playback.clear();
    activePlayer = null;
  }
  document.body.classList.toggle("has-player", available);
  placePlayer();
  const index = state.items.findIndex(track => track.track_id === item.track_id);
  playback.navigation(index > 0, index >= 0 && index < state.items.length - 1);
  const artwork = $("#player-artwork");
  if (artwork.dataset.track !== String(item.track_id)) {
    artwork.replaceChildren(cover(item, "player-cover"));
    artwork.dataset.track = String(item.track_id);
  }
  $("#playing").onclick = () => { if (phoneLayout.matches) selectTrack(item.track_id, true); };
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
      if (link.provider === "tidal") {
        a.setAttribute("aria-label", "Open in Tidal");
        a.title = "Open in Tidal";
        a.replaceChildren(icon("tidal"));
      }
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
      {
        const person = appearance.curator_people?.find(p => p.name === name);
        if (person) names.append(portrait(person));
        names.append(people.preferenceControl(name, "dj"));
      }
  } else
    names.append(
      el("strong", appearance.curators?.join(", ") || appearance.title),
    );
  return names;
}
function renderTrackHeading(item) {
  const root = $("#detail-heading");
  const signature = JSON.stringify([item.track_id, item.title, item.artist, item.links]);
  if (root.dataset.signature === signature) return;
  root.dataset.signature = signature;
  root.replaceChildren(cover(item, "hero-cover"), el("h2", item.title), el("p", item.artist, "artist"));
}
function renderDetail(item, detail) {
  const facts = (state.view === "crate" ? item.facts : detail.facts) || {};
  const root = $("#detail-content");
  root.replaceChildren();
  renderTrackHeading(item);
  renderReviewControls(item);
  const played = el("section", null, "fact-section");
  const appearances = detail.appearances || [];
  played.append(el("h3", appearances.length && appearances.every(entry => entry.kind === "set")
    ? `Played in ${appearances.length} ${appearances.length === 1 ? "set" : "sets"}` : "Where it’s been played"));
  if (!appearances.length)
    played.append(el("p", "No set details available yet.", "muted"));
  for (const appearance of appearances) {
    const entry = el("div", null, "appearance");
    const event = el(safeUrl(appearance.url) ? "a" : "span", appearance.event || appearance.title, "appearance-event");
    if (safeUrl(appearance.url)) {
      event.href = safeUrl(appearance.url);
      event.target = "_blank";
      event.rel = "noopener noreferrer";
      event.title = "View tracklist";
    }
    entry.append(curatorNames(appearance), event, el("time", dateLabel(appearance.recorded_at)));
    played.append(entry);
  }
  root.append(played);
  const signals = (facts.signals || [])
    .filter((signal) => signal.value != null)
    .map((signal) => `${signal.value} ${signal.label}`);
  if (signals.length) root.append(section("Around the scene", signals));
  if (facts.co_played_owned?.length) {
    const related = el("details", null, "fact-section related-records");
    related.append(el("summary", `Alongside your records (${facts.co_played_owned.length})`),
      ...facts.co_played_owned.map(name => el("p", name)));
    root.append(related);
  }
  if (facts.credits?.length) {
    const credits = el("section", null, "fact-section");
    credits.append(el("h3", "Credits"));
    for (const credit of facts.credits) {
      const line = el("div", null, "credit-line");
      line.append(
        portrait(credit),
        people.preferenceControl(credit.name, credit.role === "artist" ? "producer" : "remixer"),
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
  placePlayer();
  const playbackLinks = $("#playback-links");
  playbackLinks.replaceChildren();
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
  if (listening.children.length) playbackLinks.append(listening);
  keepSheetFocus();
}
async function review(item, verdict) {
  const id = item.track_id;
  if (state.pending.has(id) || state.uncertain.has(id)) return;
  if (item.verdict === verdict) verdict = "clear";
  state.pending.add(id);
  $("#undo").disabled = true;
  const previous = item.verdict;
  item.verdict = verdict === "clear" ? null : verdict;
  const sameOrigin =
    (item.crate_id || null) === (state.view === "crate" ? state.crateId : null);
  const next = state.items
    .slice(state.items.findIndex((track) => track.track_id === id) + 1)
    .find((track) => !track.verdict && !state.pending.has(track.track_id));
  renderList();
  if (next && sameOrigin && state.selected === id && !previous && verdict !== "clear" && ["queue", "crate"].includes(state.view))
    selectTrack(next.track_id);
  else if (state.selected === id)
    renderDetail(item, state.details.get(id) || {});
  const result = await saveReview(api, id, verdict, item.crate_id);
  state.pending.delete(id);
  $("#undo").disabled = state.pending.size > 0;
  state.details.delete(id);
  if (result.unknown) {
    state.uncertain.add(id);
    item.verdict = previous;
    toast(
      "Could not confirm the review. Refresh to check before trying again.",
    );
  } else {
    item.verdict = result.verdict;
    if (result.saved) {
      state.undo = verdict !== "clear" ? { ...item } : null;
      $("#undo").hidden = !state.undo;
      if (result.reconciled)
        toast("Review saved, but recommendations could not refresh.");
    } else {
      toast("Review was not saved. Please try again.");
    }
  }
  const visibleItem = state.items.find((track) => track.track_id === id);
  if (visibleItem) visibleItem.verdict = item.verdict;
  if (state.view === "queue" && result.saved) {
    await load(false, Math.max(50, state.items.length));
    return;
  }
  if (["queue", "reviewed", "crate"].includes(state.view)) {
    renderList();
    if (state.selected === id) selectTrack(id);
  }
}
async function load(append = false, count = 50) {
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
          : `/api/queue?limit=50&offset=${append ? state.items.length : 0}`;
    const data = await api(query, state.view === "reviewed" ? {} : {
      headers: { "X-Presentation-Session": outcomeSession },
    });
    if (generation !== state.generation) return;
    // A review can reorder the list. Reload the visible prefix before paging further.
    if (state.view === "queue" && !append) {
      while (data.items.length < Math.min(count, data.total ?? data.items.length)) {
        const next = await api(`/api/queue?limit=50&offset=${data.items.length}`, {
          headers: { "X-Presentation-Session": outcomeSession },
        });
        if (generation !== state.generation) return;
        if (!next.items.length) break;
        data.items.push(...next.items);
        data.total = next.total;
      }
    }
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
    }
    state.presentationId = data.presentation_id || null;
    state.total = data.total ?? state.items.length;
    state.assessment = data.assessment || null;
    state.details.clear();
    state.uncertain.clear();
    const message = queueNotice(data.notes, false, data.spend, data.assessment);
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
      clearPlayer();
      $("#playing").replaceChildren(el("strong", "Select a track"));
      $("#player-link").replaceChildren();
      $("#detail-heading").replaceChildren();
      delete $("#detail-heading").dataset.signature;
      $("#detail-actions").replaceChildren();
      $("#detail-content").replaceChildren(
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
  onOpenActivity: () => changeView("activity"),
  onDismiss: () => ($("#activity-panel").open ? $("#close-activity") : $("#sync")).focus(),
  onStatus: (run) => {
    const syncLabel = run.status === "running" ? "Dig activity · Running" : run.status === "done" ? "Dig activity · Complete" : "Dig activity · Needs attention";
    $("#sync-status .nav-label").textContent = syncLabel;
    $("#sync-status").title = syncLabel;
    $("#sync-status").setAttribute("aria-description", syncLabel);
  },
  onComplete: async (run) => {
    state.details.clear();

    if (run.kind === "sync" && run.status === "done" && run.result?.queue) {
      dig.reset();
      if (state.view === "queue") await load();
      else changeView("queue");
      return;
    }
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
  onDig: (names) => openDig(names),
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
  openCrate,
});
const connections = {
  mount(target) {
    const providers = el("div");
    target.replaceChildren(providers);
    activity.mount(providers, { section: "connections" });
  },
  unmount() { activity.unmount(); },
};
async function playHistoryTrack(item, items) {
  document.body.classList.add("has-dig-track");
  state.items = items; state.selected = item.track_id;
  renderPlayer(item);
  $("#playing").onclick = null;
  if (activePlayer) await playback.play();
  else toast((item.links || []).length ? "Open this track using its provider link." : "No playback link is available for this track yet.");
}
const dig = createDig({ api, el, button, startRun: activity.startRun, notify: toast,
  actions: $(".header-actions"), icon,
  playTrack: playHistoryTrack,
});
function openDig(names = null) {
  dig.prepare(names);
  if (state.view === "dig") dig.mount($("#workspace"));
  else changeView("dig");
}
const views = { people, tuning, connections, crates, dig };
function openActivity() {
  if ($("#activity-panel").open) return;
  $("#activity-progress").append($("#run"));
  activity.mount($("#activity-content"), { section: "activity" });
  $("#activity-panel").showModal();
}
$("#sync-status").onclick = openActivity;
$("#close-activity").onclick = () => $("#activity-panel").close();
$("#activity-panel").onclose = () => {
  $("#run-home").append($("#run"));
  activity.unmount();
  if (state.view === "connections") connections.mount($("#workspace"));
};
$("#refresh-activity").onclick = () => activity.refresh();
$("#activity-connections").onclick = () => {
  $("#activity-panel").close();
  changeView("connections");
};
$("#mobile-settings").onclick = () => changeView("tuning");
$("#shortcuts").onclick = () => $("#shortcut-panel").showModal();
$("#close-shortcuts").onclick = () => $("#shortcut-panel").close();
function changeView(view, crateId = null, push = true) {
  if (view === "activity") { openActivity(); return; }
  if (push && state.view === view && state.crateId === crateId) return;
  outcomeObserver.start(null);
  closeSheet(false);
  for (const module of Object.values(views)) module.unmount();
  state.generation++;
  state.view = view;
  state.crateId = crateId;
  const path = view === "crate" ? `/crates/${crateId}` : view === "dig" ? "/" : `/?view=${view}`;
  if (push && location.pathname + location.search !== path) history.pushState(null, "", path);
  if (!push && location.pathname + location.search !== path) history.replaceState(null, "", path);
  clearPlayer();
  state.selected = null;
  state.items = [];
  state.total = 0;
  const listening = ["queue", "reviewed", "crate"].includes(view);
  const titles = {
    queue: ["Recommendations", "Ranked by relevance and freshness"],
    reviewed: ["Reviewed", "Your recent listening"],
    people: ["People", "Selectors and producers"],
    tuning: ["Taste & settings", "Make room for your taste"],
    connections: ["Taste & settings", "Your connected services"],
    activity: ["Activity", "Your library at work"],
    crates: ["Saved history", "Earlier saved selections"],
    dig: ["New dig", "Your next search is ready."],
    crate: ["Saved crate", "Your selection"],
  };
  $("main").classList.toggle("dig-view", view === "dig");
  $("#refresh").hidden = view === "dig";
  $("#heading").textContent = titles[view][0];
  $("#eyebrow").textContent = titles[view][1];
  $("#date-heading").textContent =
    view === "reviewed" ? "Reviewed" : "Last played";
  $("#listening-tabs").hidden = !["queue", "reviewed"].includes(view);
  $("#settings-tabs").hidden = !["tuning", "connections"].includes(view);
  $("#review-filter").hidden = view !== "reviewed";
  $("#crate-info").hidden = view !== "crate";
  $("#crate-info").replaceChildren();
  for (const selector of [".list-heading", "#tracks", "#inspector"])
    $(selector).hidden = !listening;
  $("#count").hidden = !listening;
  $("#workspace").hidden = listening;
  $("#workspace").dataset.view = view;
  $("main").scrollTop = 0;
  $("#more").hidden = true;
  $("#notice").hidden = true;
  $(".shell").classList.toggle("wide", !listening);
  document.querySelectorAll("[data-view]").forEach((b) => {
    const parentView = view === "reviewed" ? "queue" : view === "crate" ? "crates" : view === "connections" ? "tuning" : view;
    const selected = b.dataset.view === (b.closest(".sidebar") ? parentView : view);
    b.classList.toggle("active", selected);
    b.setAttribute("aria-current", selected ? "page" : "false");
  });
  $("#inspector").classList.remove("open");
  showError("");
  load();

}
for (const b of document.querySelectorAll(".sidebar button:not(.panel-toggle)")) {
  b.setAttribute("aria-label", b.textContent.trim());
  b.title = b.textContent.trim();
}
$("#sync-status").prepend(icon("activity"));
document.querySelectorAll("[data-view]").forEach((b) => {
  if (b.closest(".sidebar")) b.prepend(icon(b.dataset.view));
  b.onclick = () => changeView(b.dataset.view);
});
$("#refresh").onclick = () => load();
$("#more").onclick = () => load(true);
$("#verdict-filter").onchange = () => load();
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
    event.ctrlKey ||
    event.metaKey ||
    event.altKey
  )
    return;
  const key = event.key.toLowerCase();
  if (key === "escape") closeSheet();
  if (key === "u" && state.undo && !state.pending.size) {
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
$("#sync").onclick = () => openDig();
window.addEventListener("popstate", resumeRoute);
resumeRoute();
