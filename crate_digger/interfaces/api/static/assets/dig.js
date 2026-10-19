import { planReason } from "./people.js";

export function collectionSummary(person) {
  const total = person.collection_tracks ?? person.owned_tracks ?? 0;
  const parts = [`${total} collection ${total === 1 ? "track" : "tracks"}`];
  if (person.owned_productions) parts.push(`${person.owned_productions} original productions`);
  if (person.owned_remixes) parts.push(`${person.owned_remixes} remixes / edits`);
  return parts.join(" · ");
}

export function createDig({ api, el, button, startRun, notify, back }) {
  let root = null, generation = 0, preset = null, running = false;
  function prepare(names = null) { preset = names; }
  async function mount(target) {
    root = target;
    running = false;
    const ticket = ++generation;
    root.replaceChildren(el("p", "Preparing your search list…", "muted"));
    try {
      const data = await api("/api/tracklists/fetch?dry_run=true");
      if (!root || ticket !== generation) return;
      const sources = Object.entries(data.sources || {}).filter(([, details]) => details.can_search_people !== false);
      if (!sources.length) {
        root.replaceChildren(el("p", "Connect a source that searches people in Settings to start a dig."));
        return;
      }
      const sourceControl = el("select");
      sourceControl.setAttribute("aria-label", "Search source");
      for (const [key, details] of sources) {
        const option = el("option", details.label || key);
        option.value = key;
        sourceControl.append(option);
      }
      const editor = el("section", null, "dig-editor");
      const intro = el("div", null, "dig-intro");
      intro.append(
        el("h2", "Choose who to search"),
        el("p", "Add, remove or move people. We’ll update your collection, search this list in order and save your listening results.", "muted"),
        el("p", "Changes here apply to this dig only. Your preferences stay as they are.", "muted"),
      );
      root.replaceChildren(button("Back to people", back, "text-button"), intro);
      if (sources.length > 1) root.append(sourceControl);
      root.append(editor);
      const renderSource = () => {
        const source = sourceControl.value || sources[0][0];
        const details = data.sources[source];
        const suggestions = () => details.selection?.method === "judged"
          ? (details.plan || []).filter((p, index) => (p.position ?? index + 1) <= (details.stop_after || 10)).map(p => ({ ...p, suggested: true, reason: planReason(p) }))
          : [];
        let selected = preset
          ? preset.map(name => ({ name, reason: "Added by you." }))
          : suggestions();
        preset = null;
        let searchTicket = 0;
        const list = el("ol", null, "dig-list");
        const count = el("p", null, "muted");
        count.setAttribute("role", "status");
        const start = button("Start dig", async () => {
          if (running || !selected.length) return;
          running = true;
          controls.disabled = true;
          sourceControl.disabled = true;
          start.disabled = true;
          start.textContent = "Digging…";
          let run = null;
          try {
            run = await startRun("sync", { artists: selected.map(p => p.name), source });
          } catch (error) {
            notify(error.message);
          } finally {
            running = false;
            if (root && ticket === generation) {
              if (run) {
                root.replaceChildren(el("p", "Dig finished. Check Dig activity for results and any searches that could not finish."), button("Prepare another dig", () => mount(root)));
              } else {
                controls.disabled = false;
                sourceControl.disabled = false;
                start.textContent = "Start dig";
                render();
              }
            }
          }
        }, "primary");
        const assessment = el("p", null, "muted");
        const waiting = el("details", null, "dig-waiting");
        const suggest = button("Suggest people", async () => {
          if (running) return;
          running = true;
          controls.disabled = true;
          sourceControl.disabled = true;
          start.disabled = true;
          suggest.disabled = true;
          assessment.textContent = "Updating your collection and assessing people…";
          try {
            const run = await startRun("sync", { prepare_only: true, source });
            if (!root || ticket !== generation) return;
            const prepared = run?.result?.tracklists?.sources?.[source];
            if (prepared) {
              Object.assign(details, prepared);
              selected = selected.filter(p => !p.suggested);
              for (const person of suggestions()) {
                if (!selected.some(p => p.name.toLocaleLowerCase() === person.name.toLocaleLowerCase())) selected.push(person);
              }
            } else if (run) {
              notify("Suggestions could not be prepared. Your list is unchanged. See Dig activity for details.");
            }
          } catch (error) {
            notify(error.message);
          } finally {
            running = false;
            if (root && ticket === generation) {
              controls.disabled = false;
              sourceControl.disabled = false;
              render();
              if (!selected.length) waiting.open = true;
            }
          }
        });
        const render = (focusName, action) => {
          list.replaceChildren();
          count.textContent = `${selected.length} ${selected.length === 1 ? "person" : "people"} in this dig`;
          start.disabled = !selected.length || Boolean(details.blocked_until) || running;
          suggest.disabled = Boolean(details.blocked_until) || running;
          const judged = details.selection?.method === "judged";
          assessment.textContent = details.blocked_until
            ? `This source is paused until ${new Date(details.blocked_until).toLocaleString("en-GB")}.`
            : judged
              ? suggestions().length
                ? `Assessed ${details.selection.population ?? "all eligible"} people against your collection and taste. ${suggestions().length} suggested. Collection artists are worth exploring even when their sets are untested.`
                : "No suggestions are due with your current search settings. You can choose someone from Recently searched, add a name, or wait until more people are due."
              : "Suggestions need a current taste assessment. Use Suggest people, or add names yourself. Collection counts alone won’t fill this list.";
          if (!judged && details.selection?.fallback_reason) assessment.textContent += ` ${details.selection.fallback_reason.replace(/; using .*\.$/, ".")}`;
          waiting.replaceChildren(el("summary", `Recently searched (${(details.waiting || []).length})`));
          waiting.append(el("p", "These people are waiting before an automatic repeat. You can add one for this dig.", "muted"));
          const waitingList = el("div", null, "dig-waiting-list");
          waiting.append(waitingList);
          for (const person of details.waiting || []) {
            const row = el("div", null, "list-row");
            const summary = el("div");
            summary.append(el("strong", person.name), el("p", `Next eligible ${new Date(person.waiting_until).toLocaleString("en-GB")}`, "muted"));
            const pick = button("Add anyway", () => add(person));
            pick.setAttribute("aria-label", `Add ${person.name} despite recent search`);
            pick.disabled = selected.some(p => p.name.toLocaleLowerCase() === person.name.toLocaleLowerCase());
            row.append(summary, pick);
            waitingList.append(row);
          }
          waiting.hidden = !(details.waiting || []).length;
          for (const [index, person] of selected.entries()) {
            const row = el("li", null, "dig-row");
            const summary = el("div");
            summary.append(el("strong", person.name), el("p", person.reason, "muted"));
            const actions = el("div", null, "dig-row-actions");
            const move = (delta) => {
              [selected[index], selected[index + delta]] = [selected[index + delta], selected[index]];
              render(person.name, delta < 0 ? "up" : "down");
            };
            const up = button("↑", () => move(-1));
            up.setAttribute("aria-label", `Move ${person.name} up`);
            up.disabled = index === 0;
            const down = button("↓", () => move(1));
            down.setAttribute("aria-label", `Move ${person.name} down`);
            down.disabled = index === selected.length - 1;
            const remove = button("Remove", () => {
              selected.splice(index, 1);
              render();
              input.focus();
            });
            remove.setAttribute("aria-label", `Remove ${person.name} from this dig`);
            actions.append(up, down, remove);
            row.append(summary, actions);
            list.append(row);
            if (person.name === focusName) {
              const target = action === "up" ? up : down;
              (target.disabled ? remove : target).focus();
            }
          }
        };
        const add = (person) => {
          const name = person.name.trim();
          if (!name) return;
          if (!selected.some(p => p.name.toLocaleLowerCase() === name.toLocaleLowerCase())) {
            selected.push({ ...person, name, reason: person.collection_tracks ? collectionSummary(person) : "Added by you." });
            render();
          }
          input.value = "";
          results.replaceChildren();
          searchTicket++;
          input.focus();
        };
        const form = el("form", null, "dig-add");
        const label = el("label", null, "field");
        const input = el("input");
        input.type = "search";
        input.placeholder = "Search your collection or enter a name";
        label.append(el("span", "Add a person"), input);
        const find = el("button", "Find people");
        find.type = "submit";
        const addName = button("Add this name", () => add({ name: input.value }));
        addName.type = "button";
        form.append(label, find, addName);
        const results = el("div", null, "dig-matches");
        results.setAttribute("aria-live", "polite");
        form.onsubmit = async event => {
          event.preventDefault();
          const query = input.value.trim();
          const searchId = ++searchTicket;
          if (!query) return;
          results.replaceChildren(el("p", "Searching people…"));
          try {
            const found = await api(`/api/people?${new URLSearchParams({ role: "dj", search: query, limit: "20" })}`);
            if (!root || generation !== ticket || searchId !== searchTicket || sourceControl.value !== source) return;
            results.replaceChildren();
            for (const person of found.items) {
              const row = el("div", null, "list-row");
              const summary = el("div");
              summary.append(el("strong", person.name), el("p", collectionSummary(person), "muted"));
              const pick = button("Add", () => add(person));
              pick.setAttribute("aria-label", `Add ${person.name} to this dig`);
              pick.disabled = selected.some(p => p.name.toLocaleLowerCase() === person.name.toLocaleLowerCase());
              row.append(summary, pick);
              results.append(row);
            }
            if (!found.items.length) results.append(el("p", "No stored match. Use Add this name to search someone new."));
          } catch (error) {
            if (root && generation === ticket && searchId === searchTicket) results.replaceChildren(el("p", error.message));
          }
        };
        const controls = el("fieldset", null, "dig-controls");
        controls.append(suggest, el("p", "Update suggestions from your collection and reviews. This may use paid assessments. People you add stay in the list; no sets are searched.", "muted"), assessment, form, results, count, list, waiting);
        editor.replaceChildren();
        editor.append(controls, el("p", "We’ll use this exact order. A source error or challenge may stop the search early. Manually added people can be searched again even if they were searched recently.", "muted"), start);
        render();
        waiting.open = !selected.length;
      };
      sourceControl.onchange = renderSource;
      renderSource();
    } catch (error) {
      if (root && ticket === generation) root.replaceChildren(el("p", error.message), button("Try again", () => mount(root)));
    }
  }
  function unmount() { root = null; generation++; }
  return { mount, unmount, prepare };
}
