import { createOutcomeObserver } from "./outcomes.js";
import { cover, portrait, embedUrl } from "./media.js";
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
  for (const node of document.querySelectorAll("main,.sidebar,.player,.topbar"))
    node.inert = true;
  inspector.append($("#toast"));
  placeEmbed();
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
  if (wasOpen) document.body.append($("#toast"));
  if (wasOpen && restore)
    document.querySelector(`[data-track-id="${sheetOrigin}"]`)?.focus();
  placeEmbed();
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
  placeEmbed();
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
  $("#theme").textContent = value === "dark" ? "☼" : "☾";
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
    up: "M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z",
    dismiss: "m6 5 10 7L6 19Z M19 5v14",
    down: "M7 14V3H3v11h4Zm0-9h10a2 2 0 0 1 2 2l-1 7h-6l1 5c0 2-2 3-3 1l-3-6",
    queue: "M3 6h18M3 12h18M3 18h12",
    reviewed: "m5 12 4 4L19 6",
    crates: "M3 6h6l2 3h10v11H3Z M3 6V3h6l2 3h10v3",
    history: "M3 5v5h5 M3 10a9 9 0 1 1 1 8 M12 7v5l3 2",
    people: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M17 4a4 4 0 0 1 0 7 M22 21v-2a4 4 0 0 0-3-4",
    tuning: "M3 6h18M3 12h18M3 18h18 M7 3v6M16 9v6M10 15v6",
    activity: "m2 12 5 0 3-8 4 16 3-8h5",
  };
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "icon");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", paths[name] || paths.crates);
  svg.append(path);
  return svg;
}
$(".brand").firstChild.replaceWith(icon("activity"));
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
          : "The request could not be completed. Try again or check Sync status.",
    );
  return body;
}
function openAuth() {
  if (crateIdFromPath(location.pathname))
    remember("crate-digger-return-path", location.pathname);
  $("#token").value = token;
  if (!$("#auth").open) $("#auth").showModal();
}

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
    const symbol = icon(value);
    symbol.setAttribute("aria-hidden", "true");
    b.replaceChildren(symbol, el("span", label, "review-label"));
    b.title = label;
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
      el("span", String(index + 1), "row-number"),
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
    if (item.verdict) row.append(el("span", labels[item.verdict], `verdict verdict-${item.verdict}`));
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
  $("#detail-actions").replaceChildren(actions(item));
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
let activeEmbed = null;
let activeEmbedUrl = null;
function clearPlayer() {
  activeEmbed?.remove();
  activeEmbed = null;
  activeEmbedUrl = null;
  document.body.classList.remove("has-player");
  $("#playing").onclick = null;
}
function placeEmbed() {
  if (!activeEmbed) return;
  const target = phoneLayout.matches ? $("#sheet-embed") : $("#desktop-embed");
  if (target && (!phoneLayout.matches || sheetOpen)) {
    if (activeEmbed.parentElement !== target) target.append(activeEmbed);
  }
  else activeEmbed.remove();
}
function renderPlayer(item) {
  const url = (item.links || []).map(link => embedUrl(link.embed_url)).find(Boolean);
  if (url !== activeEmbedUrl) {
    activeEmbed?.remove();
    activeEmbed = null;
    activeEmbedUrl = url;
    if (url) {
      activeEmbed = document.createElement("iframe");
      activeEmbed.src = url;
      activeEmbed.title = `Play ${item.title} in Tidal`;
      activeEmbed.allow = "autoplay; encrypted-media; fullscreen; clipboard-write";
      activeEmbed.referrerPolicy = "strict-origin-when-cross-origin";
      activeEmbed.className = "tidal-embed";
    }
  }
  document.body.classList.toggle("has-player", Boolean(url));
  placeEmbed();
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
  $("#detail-actions").replaceChildren(actions(item));
  if (item.verdict || detail.review) {
    $("#detail-actions").append(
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
      el("span", appearance.event || appearance.title, "appearance-event"),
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
  const sheetEmbed = el("div");
  sheetEmbed.id = "sheet-embed";
  root.prepend(sheetEmbed);
  placeEmbed();
  if (activeEmbed) {
    const hint = el("p", "For full tracks, sign in using the Tidal player.", "muted player-hint");
    root.append(hint);
  }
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
    $("#sync-status").textContent = run.status === "running" ? "Sync status · Running" : run.status === "done" ? "Sync status · Complete" : "Sync status · Needs attention";
  },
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
const connections = {
  mount(target) {
    const device = el("section", null, "panel");
    device.append(el("h2", "This device", "section-heading"), el("p", "Manage this browser’s access to your library.", "muted"), button("Connection", openAuth));
    const providers = el("div");
    target.replaceChildren(device, providers);
    activity.mount(providers, { section: "connections" });
  },
  unmount() { activity.unmount(); },
};
const views = { people, tuning, connections, crates, history: lookingBack };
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
  const path = view === "crate" ? `/crates/${crateId}` : "/";
  if (push && location.pathname !== path) history.pushState(null, "", path);
  if (!push && location.pathname !== path) history.replaceState(null, "", path);
  if (view !== "crate") remember("crate-digger-return-path", "");
  clearPlayer();
  state.selected = null;
  state.items = [];
  state.total = 0;
  const listening = ["queue", "reviewed", "crate"].includes(view);
  const titles = {
    queue: ["Queue", "Find your next record"],
    reviewed: ["Reviewed", "Your recent listening"],
    people: ["People", "Selectors and producers"],
    tuning: ["Taste & settings", "Make room for your taste"],
    connections: ["Taste & settings", "Your connected services"],
    activity: ["Activity", "Your library at work"],
    crates: ["Crates", "Saved selections"],
    crate: ["Saved crate", "Your selection"],
    history: ["Review history", "Your listening over time"],
  };
  $("#heading").textContent = titles[view][0];
  $("#eyebrow").textContent = titles[view][1];
  $("#date-heading").textContent =
    view === "reviewed" ? "Reviewed" : "Last played";
  $("#ask-form").hidden = view !== "queue";
  $("#ask-help").hidden = view !== "queue";
  $("#listening-tabs").hidden = !["queue", "reviewed", "history"].includes(view);
  $('#listening-tabs [data-view="history"]').hidden = view === "queue";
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
    const parentView = ["reviewed", "history"].includes(view) ? "queue" : view === "crate" ? "crates" : view === "connections" ? "tuning" : view;
    const selected = b.dataset.view === (b.closest(".sidebar") ? parentView : view);
    b.classList.toggle("active", selected);
    b.setAttribute("aria-current", selected ? "page" : "false");
  });
  $("#inspector").classList.remove("open");
  showError("");
  load();

}
document.querySelectorAll("[data-view]").forEach((b) => {
  if (b.closest(".sidebar")) b.prepend(icon(b.dataset.view));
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
