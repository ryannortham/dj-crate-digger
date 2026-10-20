import { portrait } from "./media.js";
import { safeUrl } from "./core.js";
import { createHistoryRenderer } from "./dig-history.js";

export const personKey = person => person.name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
export function nextPeople(details) {
  return (details.plan || []).slice(0, details.stop_after ?? 10);
}

export function createDig({ api, el, button, startRun, notify, actions, icon, playTrack }) {
  let root = null, generation = 0, preset = null, running = false, timer = null, historyTimer = null;
  const drafts = new Map();
  let header = null, updateControls = null;
  function prepare(names = null) { if (names) preset = names; }
  function reset() { drafts.clear(); }
  function link(text, url, cls = "") {
    const href = safeUrl(url);
    const node = el(href ? "a" : "span", text, cls);
    if (href) {
      node.href = href; node.target = "_blank"; node.rel = "noopener noreferrer";
      node.append(el("span", " ↗", "external-mark"));
    }
    return node;
  }
  const profile = person => person.profile_url || (person.artwork || []).find(a => a.profile_url)?.profile_url;
  const renderHistoryPerson = createHistoryRenderer({ el, button, icon, link, profile, playTrack });
  async function mount(target) {
    root = target;
    header?.remove();
    const ticket = ++generation;
    const current = () => root && ticket === generation;
    root.replaceChildren(el("p", "Preparing your next search…", "muted"));
    try {
      const data = await api("/api/tracklists/fetch?dry_run=true");
      if (!current()) return;
      const sources = Object.entries(data.sources || {}).filter(([, details]) => details.can_search_people !== false);
      if (!sources.length) {
        root.replaceChildren(el("p", "Connect a tracklist source in Settings to start a dig."));
        return;
      }
      const sourceControl = el("select");
      sourceControl.setAttribute("aria-label", "Search source");
      for (const [key, details] of sources) {
        const option = el("option", details.label || key); option.value = key; sourceControl.append(option);
      }
      const editor = el("section", null, "dig-editor");
      root.replaceChildren(editor);
      if (sources.length > 1) root.prepend(sourceControl);
      let sourceTicket = 0;
      function renderSource() {
        const sourceVersion = ++sourceTicket;
        const valid = () => current() && sourceVersion === sourceTicket;
        const source = sourceControl.value || sources[0][0], details = data.sources[source];
        let selected = preset ? preset.map(name => ({ name })) : drafts.get(source) ?? nextPeople(details);
        preset = null;
        let searchTicket = 0, historyTicket = 0, historyRows = [], historyTotal = 0;
        const remember = () => drafts.set(source, selected);
        const existingPerson = person => selected.find(p => personKey(p) === personKey(person));
        const has = person => Boolean(existingPerson(person));
        const canChoose = person => {
          const existing = existingPerson(person);
          return !existing || Boolean(profile(person) && profile(person) !== profile(existing));
        };
        const controls = el("fieldset", null, "dig-controls");
        controls.disabled = running;
        const list = el("div", null, "dig-grid");
        list.setAttribute("aria-label", "People in this dig");
        const count = el("span", null, "muted dig-count");
        count.setAttribute("role", "status");
        const start = button("Start dig", async () => {
          if (running || !selected.length) return;
          running = true; controls.disabled = true; sourceControl.disabled = true; start.disabled = true;
          start.textContent = "Digging…";
          try {
            const run = await startRun("sync", { artists: selected.map(p => p.name), source });
            if (run?.status === "done") reset();
          } catch (error) { notify(error.message); }
          finally {
            running = false;
            updateControls?.();
          }
        }, "dig-start");
        header?.remove(); header = el("div", null, "dig-header-actions"); header.append(count, start); actions.append(header);
        const form = el("form", null, "dig-add");
        const input = el("input"); input.type = "search"; input.placeholder = "Add an artist or DJ…";
        input.setAttribute("aria-label", "Add an artist or DJ");
        input.setAttribute("role", "combobox"); input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-expanded", "false"); input.setAttribute("aria-controls", "dig-matches");
        input.autocomplete = "off"; input.maxLength = 200;
        const results = el("div", null, "dig-matches"); results.id = "dig-matches"; results.hidden = true;
        results.setAttribute("role", "listbox"); results.setAttribute("aria-label", "Matching people");
        const searchStatus = el("p", null, "sr-only"); searchStatus.setAttribute("role", "status");
        const searchIcon = icon("dig"); searchIcon.setAttribute("aria-hidden", "true");
        form.append(searchIcon, input, results, searchStatus);
        function closeResults() {
          results.hidden = true; input.setAttribute("aria-expanded", "false");
          searchStatus.textContent = "";
        }
        function add(person) {
          if (!person.name.trim()) return;
          if (canChoose(person)) {
            const existing = existingPerson(person);
            selected = existing ? selected.map(p => p === existing ? person : p) : [...selected, person];
            remember(); render();
          }
          input.value = ""; ++searchTicket; closeResults(); input.focus();
        }
        function option(person, manual = false) {
          const row = el("div", null, "dig-match");
          const pick = button("", () => add(person), "dig-match-pick");
          pick.type = "button";
          const chosen = !canChoose(person), replacing = has(person) && !chosen;
          pick.setAttribute("role", "option"); pick.setAttribute("aria-selected", String(chosen));
          pick.disabled = chosen;
          pick.setAttribute("aria-label", manual ? `Add “${person.name}” anyway` : replacing ? `Use this profile for ${person.name}` : `Add ${person.name} to this dig`);
          if (!manual) pick.append(portrait(person));
          const name = el("span", manual ? `Add “${person.name}” anyway` : person.name);
          if (!manual && person.provider_label) name.append(el("small", person.provider_label, "muted"));
          pick.append(name);
          if (!chosen) pick.append(el("span", replacing ? "Use profile" : "+", "dig-match-plus"));
          row.append(pick);
          if (!manual && profile(person)) {
            const a = link("", profile(person), "dig-profile-link");
            a.setAttribute("aria-label", `Open ${person.name} profile`); row.append(a);
          }
          return row;
        }
        async function search() {
          const query = input.value.trim(), searchId = ++searchTicket;
          if (!query) { closeResults(); return; }
          const pending = el("p", "Searching…", "muted dig-search-status");
          results.replaceChildren(pending, option({ name: query }, true)); results.hidden = false;
          results.setAttribute("aria-busy", "true");
          input.setAttribute("aria-expanded", "true"); searchStatus.textContent = "Searching people…";
          try {
            const found = await api(`/api/people/search?${new URLSearchParams({ query, limit: "10" })}`);
            if (!valid() || searchId !== searchTicket) return;
            const matches = found.items || [];
            const localMatch = matches.some(p => p.person_id != null && personKey(p) === personKey({ name: query }));
            results.replaceChildren(...matches.map(p => option(p)), ...(localMatch ? [] : [option({ name: query }, true)]));
            for (const error of found.errors || []) results.append(el("p", error.message, "muted dig-search-error"));
            searchStatus.textContent = `${matches.length} matching people`;
          } catch (error) {
            if (valid() && searchId === searchTicket) {
              searchStatus.textContent = error.message;
              results.append(el("p", error.message, "muted dig-search-error"));
            }
          } finally {
            pending.remove();
            if (valid() && searchId === searchTicket) results.setAttribute("aria-busy", "false");
          }
        }
        input.oninput = () => {
          ++searchTicket; clearTimeout(timer); closeResults();
          timer = setTimeout(search, 250);
        };
        form.onsubmit = event => { event.preventDefault(); clearTimeout(timer); search(); };
        form.onkeydown = event => {
          if (event.key === "Escape") { ++searchTicket; clearTimeout(timer); closeResults(); input.focus(); return; }
          if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
          const options = [...results.querySelectorAll('[role="option"]:not(:disabled)')];
          if (!options.length || results.hidden) return;
          event.preventDefault();
          const index = options.indexOf(document.activeElement);
          options[(index + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length].focus();
        };
        form.onfocusout = event => { if (!form.contains(event.relatedTarget)) closeResults(); };
        const empty = el("p", "No people are due yet. Add someone above or choose from your recent searches.", "muted dig-empty");
        const waiting = el("details", null, "dig-history");
        const summary = el("summary", "Recently searched");
        waiting.append(summary);
        const filter = el("input"); filter.type = "search"; filter.placeholder = "Find a person";
        filter.setAttribute("aria-label", "Filter recently searched people");
        const rows = el("div", null, "dig-history-rows");
        const more = button("Show more", () => loadHistory(true), "text-button"); more.hidden = true;
        waiting.append(filter, rows, more);
        const historyActions = [];
        function renderHistory() {
          rows.replaceChildren(); historyActions.length = 0;
          for (const person of historyRows) {
            const { entry, pick } = renderHistoryPerson(person, add, has(person));
            rows.append(entry);
            historyActions.push([pick, person]);
          }
          if (!historyRows.length) rows.append(el("p", "No recent searches found.", "muted"));
          more.hidden = historyRows.length >= historyTotal;
        }
        async function loadHistory(append = false) {
          const request = ++historyTicket;
          more.disabled = true;
          if (!append) rows.replaceChildren(el("p", "Loading recent searches…", "muted"));
          try {
            const found = await api(`/api/people/history?${new URLSearchParams({ source, search: filter.value.trim(), limit: "30", offset: String(append ? historyRows.length : 0) })}`);
            if (!valid() || request !== historyTicket) return;
            historyRows = append ? [...historyRows, ...(found.items || [])] : found.items || [];
            historyTotal = found.total || 0;
            renderHistory();
          } catch (error) {
            if (valid() && request === historyTicket) rows.replaceChildren(el("p", error.message), button("Try again", () => loadHistory()));
          } finally { if (valid() && request === historyTicket) more.disabled = false; }
        }
        waiting.ontoggle = () => { if (waiting.open) loadHistory(); };
        filter.oninput = () => { ++historyTicket; clearTimeout(historyTimer); historyTimer = setTimeout(() => loadHistory(), 250); };
        function render() {
          list.replaceChildren();
          count.textContent = `${selected.length} ${selected.length === 1 ? "person" : "people"} selected`;
          start.disabled = !selected.length || Boolean(details.blocked_until) || running;
          empty.hidden = Boolean(selected.length);
          for (const person of selected) {
            const tile = el("article", null, "dig-person");
            tile.append(portrait(person, "dig-portrait"));
            const remove = button("×", () => {
              const index = selected.indexOf(person);
              selected = selected.filter(p => p !== person); remember(); render();
              (list.querySelectorAll("button")[Math.min(index, selected.length - 1)] || input).focus();
            }, "dig-remove");
            remove.setAttribute("aria-label", `Remove ${person.name} from this dig`);
            tile.append(remove, link(person.name, profile(person), "dig-person-name")); list.append(tile);
          }
          for (const [pick, person] of historyActions) pick.hidden = has(person);
        }
        controls.append(form, el("h2", "Next on deck"), list, empty, waiting);
        editor.replaceChildren(controls);
        if (details.blocked_until) editor.prepend(el("p", `Searching is paused until ${new Date(details.blocked_until).toLocaleString("en-GB")}. You can still prepare your selection.`, "dig-pause muted"));
        updateControls = () => {
          controls.disabled = running; sourceControl.disabled = running;
          start.textContent = running ? "Digging…" : "Start dig";
          render();
        };
        updateControls();
      }
      sourceControl.onchange = renderSource;
      renderSource();
    } catch (error) {
      if (current()) root.replaceChildren(el("p", error.message), button("Try again", () => mount(root)));
    }
  }
  function unmount() {
    root = null; updateControls = null; generation++; clearTimeout(timer); clearTimeout(historyTimer); header?.remove(); header = null;
  }
  return { mount, unmount, prepare, reset };
}
