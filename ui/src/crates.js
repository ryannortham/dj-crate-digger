import { dateLabel, labels } from "./core.js";

export function crateIdFromPath(path) {
  const match = /^\/crates\/([1-9]\d*)\/?$/.exec(path);
  const id = match ? Number(match[1]) : null;
  return Number.isSafeInteger(id) ? id : null;
}
export function requestParams(values) {
  const params = {};
  for (const key of ["name", "intent", "selector", "event", "genre"]) {
    if (values[key]?.trim()) params[key] = values[key].trim();
  }
  if (!["intent", "selector", "event", "genre"].some((key) => params[key]))
    throw new Error(
      "Add an ask, a DJ, an event or a set genre to make a crate.",
    );
  if (values.limit) {
    const limit = Number(values.limit);
    if (!Number.isSafeInteger(limit) || limit < 1 || limit > 500)
      throw new Error("Choose a whole number of tracks from 1 to 500.");
    params.limit = limit;
  }
  return params;
}
export function historyVerdict(value) {
  return labels[value] || (value === "clear" ? "Cleared" : "Unreviewed");
}
export function summaryText(summary) {
  return (
    [
      ["up", "liked"],
      ["dismiss", "skipped"],
      ["down", "disliked"],
      ["clear", "cleared"],
      ["unreviewed", "unreviewed"],
    ]
      .filter(([key]) => summary?.[key] > 0)
      .map(([key, label]) => `${summary[key]} ${label}`)
      .join(", ") || "No reviews"
  );
}
export function createCrates({ api, el, button, startRun, openCrate }) {
  let root = null,
    list = null,
    generation = 0,
    kind = "",
    offset = 0;
  function field(name, label, type = "text") {
    const wrapper = el("label", null, "field");
    const input = el("input");
    input.name = name;
    input.type = type;
    if (type === "number") {
      input.min = "1";
      input.max = "500";
      input.step = "1";
    }
    wrapper.append(el("span", label), input);
    return wrapper;
  }
  async function refresh() {
    const ticket = ++generation;
    list.replaceChildren(el("p", "Loading dig results…", "muted"));
    try {
      const data = await api(
        `/api/crates?${new URLSearchParams({ limit: "30", offset: String(offset), ...(kind ? { kind } : {}) })}`,
      );
      if (!root || generation !== ticket) return;
      list.replaceChildren();
      if (!data.items.length)
        list.append(
          el(
            "p",
            "No results yet. Start a New dig to search people, or make a selection from tracklists already stored.",
            "panel",
          ),
        );
      for (const crate of data.items) {
        const row = el("div", null, "list-row crate-row");
        const title = el("div");
        title.append(
          button(crate.name || "Untitled crate", () => openCrate(crate.id), "text-button"),
          el(
            "p",
            `${crate.kind === "regular" ? "Dig result" : "Saved selection"} · ${dateLabel(crate.created_at)}`,
            "muted",
          ),
        );
        row.append(title, el("span", `${crate.track_count} tracks`, "crate-count"));
        list.append(row);
      }
      const previous = button("Previous", () => {
        offset = Math.max(0, offset - 30);
        refresh();
      });
      const next = button("Next", () => {
        offset += 30;
        refresh();
      });
      previous.disabled = !offset;
      next.disabled = offset + 30 >= data.total;
      const paging = el("div", null, "paging");
      paging.append(el("span", `${data.total} saved ${data.total === 1 ? "result" : "results"}`));
      if (data.total > 30) paging.append(previous, next);
      list.append(paging);
    } catch (error) {
      if (root && generation === ticket)
        list.replaceChildren(
          el("p", error.message),
          button("Try again", refresh),
        );
    }
  }
  function mount(target) {
    unmount();
    root = target;
    const filter = el("select");
    filter.setAttribute("aria-label", "Crate kind");
    for (const [value, label] of [
      ["", "All results"],
      ["regular", "Dig results"],
      ["requested", "Saved selections"],
    ]) {
      const option = el("option", label);
      option.value = value;
      filter.append(option);
    }
    filter.value = kind;
    filter.onchange = () => {
      kind = filter.value;
      offset = 0;
      refresh();
    };
    const intro = el(
      "p",
      "Previous digs and saved selections keep their original tracks and order, with your latest reviews alongside.",
      "muted",
    );
    list = el("section");
    const panel = el("details", null, "panel crate-builder");
    panel.append(el("summary", "Make a crate"));
    const form = el("form", null, "crate-form");
    form.append(
      el(
        "p",
        "Uses tracklists already in your library. Filters work together. Add tracklists in People if a set is missing.",
        "muted",
      ),
      field("name", "Name (optional)"),
      field("intent", "Ask for a sound or mood (optional)"),
      field("selector", "DJ (optional)"),
      field("event", "Event or tracklist title (optional)"),
      field("genre", "Set genre (optional)"),
      field("limit", "Number of tracks (optional)", "number"),
    );
    const submit = el("button", "Make crate", "primary");
    submit.type = "submit";
    const status = el("p", null, "muted");
    status.setAttribute("role", "status");
    form.append(submit, status);
    form.onsubmit = async (event) => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = "Preparing your crate…";
      try {
        const run = await startRun(
          "crates-create",
          requestParams(Object.fromEntries(new FormData(form))),
        );
        if (!root) return;
        status.textContent =
          run?.status === "done"
            ? "Crate saved."
            : "No crate was saved. Open Dig activity for details.";
      } catch (error) {
        status.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    };
    panel.append(form);
    const toolbar = el("div", null, "crate-toolbar");
    toolbar.append(filter, panel);
    root.replaceChildren(intro, toolbar, list);
    refresh();
  }
  function unmount() {
    root = null;
    generation++;
  }
  return { mount, unmount };
}

export function createHistory({ api, el, button, openCrate }) {
  let root = null,
    content = null,
    monthControl = null,
    generation = 0,
    month = "",
    verdict = "",
    offset = 0;
  async function refresh() {
    const ticket = ++generation;
    content.replaceChildren(
      el("p", "Loading your listening history…", "muted"),
    );
    try {
      const data = await api(
        `/api/tracks/history?${new URLSearchParams({ limit: "50", offset: String(offset), ...(month ? { month } : {}), ...(verdict ? { verdict } : {}) })}`,
      );
      if (!root || generation !== ticket) return;
      const options = [
        el("option", "All months"),
        ...(data.months || []).map((value) => {
          const option = el(
            "option",
            new Date(`${value}-01T12:00:00`).toLocaleDateString("en-GB", {
              month: "long",
              year: "numeric",
            }),
          );
          option.value = value;
          return option;
        }),
      ];
      options[0].value = "";
      monthControl.replaceChildren(...options);
      monthControl.value = month;
      content.replaceChildren();
      const summary = el("section", null, "history-summary");
      summary.append(
        el("div", `Then: ${summaryText(data.summary?.then)}`),
        el("div", `Now: ${summaryText(data.summary?.now)}`),
        el(
          "p",
          "One track per summary: its last matching review then, compared with its verdict today. The list keeps every change.",
          "muted",
        ),
      );
      content.append(summary);
      if (!data.items.length)
        content.append(
          el("p", "No reviews match this period and verdict.", "panel"),
        );
      for (const item of data.items) {
        const row = el("div", null, "list-row history-row");
        const title = el("div");
        title.append(
          el("strong", `${item.artist} — ${item.title}`),
          el("p", new Date(item.reviewed_at).toLocaleString("en-GB"), "muted"),
        );
        row.append(
          title,
          el(
            "span",
            `${historyVerdict(item.verdict)} then · ${historyVerdict(item.current_verdict)} now`,
            "muted",
          ),
        );
        if (item.crate_id)
          row.append(button("Open crate", () => openCrate(item.crate_id)));
        content.append(row);
      }
      const previous = button("Previous", () => {
        offset = Math.max(0, offset - 50);
        refresh();
      });
      const next = button("Next", () => {
        offset += 50;
        refresh();
      });
      previous.disabled = !offset;
      next.disabled = offset + 50 >= data.total;
      const paging = el("div", null, "paging");
      paging.append(el("span", `${data.total} review ${data.total === 1 ? "change" : "changes"}`));
      if (data.total > 50) paging.append(previous, next);
      content.append(paging);
    } catch (error) {
      if (root && generation === ticket)
        content.replaceChildren(
          el("p", error.message),
          button("Try again", refresh),
        );
    }
  }
  function mount(target) {
    unmount();
    root = target;
    const controls = el("div", null, "form-row history-filters");
    monthControl = el("select");
    monthControl.setAttribute("aria-label", "Review month");
    monthControl.append(el("option", "All months"));
    const verdictControl = el("select");
    verdictControl.setAttribute("aria-label", "Historical verdict");
    for (const [value, label] of [
      ["", "All verdicts"],
      ["up", "Liked"],
      ["dismiss", "Skipped"],
      ["down", "Disliked"],
      ["clear", "Cleared"],
    ]) {
      const option = el("option", label);
      option.value = value;
      verdictControl.append(option);
    }
    verdictControl.value = verdict;
    monthControl.onchange = () => {
      month = monthControl.value;
      offset = 0;
      refresh();
    };
    verdictControl.onchange = () => {
      verdict = verdictControl.value;
      offset = 0;
      refresh();
    };
    const monthField = el("label", null, "field");
    monthField.append(el("span", "Period"), monthControl);
    const verdictField = el("label", null, "field");
    verdictField.append(el("span", "Review"), verdictControl);
    const reset = button("Clear filters", () => {
      month = verdict = "";
      offset = 0;
      monthControl.value = verdictControl.value = "";
      refresh();
    }, "text-button");
    controls.append(monthField, verdictField, reset);
    content = el("section");
    root.replaceChildren(controls, content);
    refresh();
  }
  function unmount() {
    root = null;
    generation++;
  }
  return { mount, unmount };
}
