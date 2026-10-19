import { portrait, cover } from "./media.js";
import { dateLabel, labels, safeUrl } from "./core.js";

export const preferenceLevels = [
  ["block", "Block"],
  ["less", "Less"],
  ["", "Normal"],
  ["more", "More"],
  ["favourite", "Favourite"],
];
export function planReason(person) {
  const reasons = [];
  if (person.preference === "favourite") reasons.push("One of your favourites");
  else if (person.preference === "more")
    reasons.push("You asked for more from this DJ");
  else if (person.preference === "less")
    reasons.push("You asked for less from this DJ");
  if (person.pool === "explore" || !person.tracklists)
    reasons.push("A chance to discover someone new");
  else if (person.good_finds)
    reasons.push("Their sets have brought tracks you liked or may enjoy");
  else reasons.push("More sets to discover");
  if (person.collection) reasons.push("Their music is in your collection");
  return reasons.join(". ") + ".";
}
export function planCoverage(selection) {
  if (!selection || !Number.isInteger(selection.population)) return "";
  const coverage = `${selection.cache_coverage} of ${selection.population} people have current discovery assessments.`;
  return selection.method === "judged"
    ? `Search order uses those assessments. ${coverage}`
    : `Provisional search order from your collection and stored finds. ${coverage} The next permitted search refreshes assessments; use Search guidance in Taste & settings to steer them.`;
}
export function addParams(url, text, title) {
  url = url.trim();
  text = text.trim();
  title = title.trim();
  if (Boolean(url) === Boolean(text))
    throw new Error("Enter a tracklist link or pasted tracks, not both.");
  if (url && !safeUrl(url))
    throw new Error("Enter a full HTTPS tracklist link.");
  return url ? { url } : { text, ...(title ? { title } : {}) };
}
export function preferenceRequest(name, role, value) {
  if (
    !["dj", "producer", "remixer"].includes(role) ||
    !preferenceLevels.some(([key]) => key === value)
  )
    throw new Error("Choose a valid preference.");
  return value
    ? [
        "/api/prefs",
        {
          method: "PUT",
          body: JSON.stringify({ name, role, preference: value }),
        },
      ]
    : [
        `/api/prefs?${new URLSearchParams({ name, role })}`,
        { method: "DELETE" },
      ];
}

export function createPeople({
  api,
  el,
  button,
  startRun,
  notify,
  onPreferenceChange = () => {},
}) {
  let root = null,
    content = null,
    generation = 0,
    role = "dj",
    search = "",
    preference = "",
    offset = 0;
  let prefsPromise = null;
  let refreshView = () => {};
  const prefs = () =>
    (prefsPromise ||= api("/api/prefs").catch((error) => {
      prefsPromise = null;
      throw error;
    }));
  const field = (label, control) => {
    const wrapper = el("label", null, "field");
    wrapper.append(el("span", label), control);
    return wrapper;
  };
  const select = (options) => {
    const control = el("select");
    for (const [value, label] of options) {
      const option = el("option", label);
      option.value = value;
      control.append(option);
    }
    return control;
  };
  const fail = (error) =>
    notify(error.message || "Could not complete the request. Try again.");
  function preferenceControl(name, personRole, initial, initialScope) {
    const control = select(preferenceLevels);
    let dialog = null;
    control.setAttribute(
      "aria-label",
      `${name}: ${personRole === "dj" ? "DJ" : personRole} preference`,
    );
    control.disabled = true;
    const setScope = (scope) => {
      control.title = scope === "all_credits"
        ? "Legacy preference applies to all production credits. Changing it scopes it to original productions."
        : "";
    };
    setScope(initialScope);
    const set = (rows) => {
      const row = rows.find((row) => row.name === name && row.role === personRole);
      control.value = row?.preference || "";
      setScope(row?.scope);
      control.disabled = false;
    };
    if (initial !== undefined) {
      control.value = initial || "";
      control.disabled = false;
    }

    control.onchange = async () => {
      const savedGeneration = generation;
      const savedRoot = root;
      const refresh = refreshView;
      control.disabled = true;
      try {
        await api(...preferenceRequest(name, personRole, control.value));
        setScope(null);
        prefsPromise = null;
        if (dialog?.open) dialog.close();
        notify(
          `${name}: ${personRole === "dj" ? "DJ" : personRole} preference saved.`,
        );
        await onPreferenceChange();
        if (root && root === savedRoot && generation === savedGeneration) {
          refresh();
        }
      } catch (error) {
        prefsPromise = null;
        try {
          set(await prefs());
        } catch {
          control.disabled = true;
          control.title =
            "Could not confirm preference. Reload this view before trying again.";
        }
        fail(error);
      } finally {
        if (!control.title) control.disabled = false;
      }
    };
    if (initial !== undefined) return control;
    const wrapper = el("span");
    dialog = el("dialog");
    dialog.setAttribute(
      "aria-label",
      `${name}: ${personRole === "dj" ? "DJ" : personRole} preference`,
    );
    const heading = el("h2", name);
    const close = button("Close", () => dialog.close());
    const open = button(name, async () => {
      dialog.showModal();
      control.disabled = true;
      control.title = "";
      prefsPromise = null;
      try {
        set(await prefs());
      } catch (error) {
        control.title = "Could not load preference. Close and reopen to retry.";
        fail(error);
      }
    });
    open.setAttribute(
      "aria-label",
      `Adjust ${name}: ${personRole === "dj" ? "DJ" : personRole} preference`,
    );
    dialog.append(
      heading,
      el(
        "p",
        `${personRole === "dj" ? "DJ" : personRole} preference. Changes apply only to this role.`,
        "muted",
      ),
      control,
      close,
    );
    wrapper.append(open, dialog);
    return wrapper;
  }
  async function run(kind, params, trigger) {
    trigger.disabled = true;
    try {
      await startRun(kind, params);
    } catch (error) {
      fail(error);
    } finally {
      trigger.disabled = false;
    }
  }
  function dig(name, source) {
    const b = button("Dig now", () =>
      run(
        "tracklists-fetch",
        { artists: [name], ...(source ? { source } : {}) },
        b,
      ),
    );
    b.setAttribute("aria-label", `Dig ${name} now`);
    return b;
  }
  function paging(data, loadPage) {
    const controls = el("div", null, "paging");
    const previous = button("Previous", () =>
      loadPage(Math.max(0, data.offset - data.limit)),
    );
    const next = button("Next", () => loadPage(data.offset + data.limit));
    previous.disabled = data.offset === 0;
    next.disabled = data.offset + data.limit >= data.total;
    controls.append(
      previous,
      el(
        "span",
        data.total
          ? `${data.offset + 1}–${Math.min(data.offset + data.limit, data.total)} of ${data.total}`
          : "No results",
      ),
      next,
    );
    return controls;
  }
  function begin() {
    const ticket = ++generation;
    content.replaceChildren(el("p", "Loading…", "muted"));
    return ticket;
  }
  function valid(ticket) {
    return root && ticket === generation;
  }
  function evidence(person) {
    return `${person.liked_tracks} liked tracks · ${person.owned_tracks} in your collection · ${typeof person.tracklists === "number" ? person.tracklists : person.tracklists.total} tracklists`;
  }
  async function loadDirectory() {
    if (!root) return;
    refreshView = loadDirectory;
    const ticket = begin();
    try {
      const query = new URLSearchParams({
        role,
        search,
        limit: "30",
        offset: String(offset),
        ...(preference ? { preference } : {}),
      });
      const data = await api(`/api/people?${query}`);
      if (!valid(ticket)) return;
      content.replaceChildren(
        el(
          "p",
          "Ordered by tracks you liked, music you own and tracklists we know.",
          "muted",
        ),
      );
      if (!data.items.length)
        content.append(
          el(
            "p",
            "No people match these filters. Try another name or preference.",
            "panel",
          ),
        );
      for (const person of data.items) {
        const row = el("div", null, "list-row person-row");
        const summary = el("div");
        summary.append(
          button(person.name, () => loadPerson(person, 0), "text-button"),
          el("p", evidence(person), "muted"),
        );
        row.append(
          portrait(person),
          summary,
          preferenceControl(person.name, person.role, person.preference, person.preference_scope),
        );
        if (person.role === "dj") row.append(dig(person.name));
        content.append(row);
      }
      content.append(
        paging(data, (value) => {
          offset = value;
          loadDirectory();
        }),
      );
    } catch (error) {
      if (valid(ticket))
        content.replaceChildren(
          el("p", error.message),
          button("Try again", loadDirectory),
        );
    }
  }
  async function loadPerson(person, pageOffset) {
    refreshView = () => loadPerson(person, pageOffset);
    const ticket = begin();
    try {
      const data = await api(
        `/api/people/${person.person_id}?${new URLSearchParams({ role: person.role, limit: "20", offset: String(pageOffset) })}`,
      );
      if (!valid(ticket)) return;
      const profile = el("section", null, "person-profile");
      const identity = el("div");
      identity.append(el("h2", data.name), el("p", evidence(data), "muted"));
      const controls = el("div", null, "profile-controls");
      controls.append(preferenceControl(data.name, data.role, data.preference, data.preference_scope));
      if (data.role === "dj") controls.append(dig(data.name));
      profile.append(portrait(data, "hero-portrait"), identity, controls,
        el("p", `${person.role === "dj" ? "DJ" : "Producer"} preferences apply only to this role.`, "muted"));
      content.replaceChildren(button("Back to people", loadDirectory), profile);
      const sets = el("section", null, "panel");
      sets.append(el("h3", "Recent tracklists", "section-heading"));
      if (!data.tracklists.items.length)
        sets.append(el("p", "No tracklists on this page.", "muted"));
      for (const item of data.tracklists.items) {
        const row = el("div", null, "list-row");
        const text = el("div");
        text.append(
          el("strong", item.title),
          el(
            "p",
            [item.curators?.join(", "), item.event, dateLabel(item.recorded_at)]
              .filter(Boolean)
              .join(" · "),
            "muted",
          ),
        );
        row.append(text);
        if (safeUrl(item.url)) {
          const link = el("a", "Open tracklist");
          link.href = safeUrl(item.url);
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          row.append(link);
        }
        sets.append(row);
      }
      const reviews = el("section", null, "panel");
      reviews.append(el("h3", "Tracks you reviewed", "section-heading"));
      if (!data.reviews.items.length)
        reviews.append(el("p", "No reviews on this page.", "muted"));
      for (const item of data.reviews.items) {
        const row = el("div", null, "list-row");
        row.append(
          cover(item),
          el("strong", `${item.artist} — ${item.title}`),
          el(
            "span",
            `${labels[item.verdict]} · ${dateLabel(item.reviewed_at)}`,
            "muted",
          ),
        );
        reviews.append(row);
      }
      content.append(
        sets,
        reviews,
        paging(
          {
            ...data.tracklists,
            total: Math.max(data.tracklists.total, data.reviews.total),
          },
          (value) => loadPerson(person, value),
        ),
      );
    } catch (error) {
      if (valid(ticket))
        content.replaceChildren(
          el("p", error.message),
          button("Back to people", loadDirectory),
        );
    }
  }
  async function loadPlan() {
    if (!root) return;
    refreshView = loadPlan;
    const ticket = begin();
    try {
      const data = await api("/api/tracklists/fetch?dry_run=true");
      if (!valid(ticket)) return;
      content.replaceChildren(
        button("Back to people", loadDirectory, "text-button"),
        el("h2", "Who we’ll search next"),
        el(
          "p",
          "Search order changes as you review tracks and adjust DJ preferences. Recently searched DJs wait before their next turn.",
          "muted",
        ),
      );
      const sources = Object.entries(data.sources || {});
      if (!sources.length)
        content.append(
          el(
            "p",
            "Connect a tracklist source in Settings to discover more sets.",
            "panel",
          ),
        );
      for (const [source, details] of sources) {
        const section = el("section", null, "panel");
        section.append(el("h3", details.label || source, "section-heading"));
        const coverage = planCoverage(details.selection);
        if (coverage) section.append(el("p", coverage, "muted"));
        if (details.blocked_until)
          section.append(
            el(
              "p",
              `Searching is paused until ${new Date(details.blocked_until).toLocaleString("en-GB")}. Check Sync status for next steps.`,
              "muted",
            ),
          );
        if (details.stop_after) {
          section.append(
            el(
              "p",
              `Stops once ${details.stop_after} searches find tracklists.`,
              "muted",
            ),
          );
        }
        const list = el("ol");
        for (const person of details.plan || []) {
          const row = el("li", null, "list-row");
          const summary = el("div");
          summary.append(
            el("strong", person.name),
            el("p", planReason(person), "muted"),
          );
          row.append(
            summary,
            preferenceControl(person.name, "dj", person.preference),
            dig(person.name, source),
          );
          list.append(row);
        }
        if (!list.children.length)
          section.append(el("p", "No DJs are due for a search yet.", "muted"));
        section.append(list);
        content.append(section);
      }
    } catch (error) {
      if (valid(ticket))
        content.replaceChildren(
          el("p", error.message),
          button("Try again", loadPlan),
        );
    }
  }
  function addForm() {
    const details = el("details", null, "panel");
    details.append(el("summary", "Add a tracklist"));
    const form = el("form", null, "form-row");
    const url = el("input");
    url.type = "url";
    url.placeholder = "https://…";
    const text = el("textarea");
    text.rows = 5;
    text.placeholder = "Artist - Title\nArtist - Title";
    const title = el("input");
    title.placeholder = "DJ @ Venue, Event 2026-10-16";
    const submit = el("button", "Add tracklist", "primary");
    submit.type = "submit";
    const message = el("p", null, "muted");
    message.setAttribute("role", "status");
    form.append(
      field("Tracklist link", url),
      el("p", "Or paste one track per line:", "muted"),
      field("Tracks", text),
      field("Title for pasted tracks (optional)", title),
      submit,
      message,
    );
    form.onsubmit = async (event) => {
      event.preventDefault();
      message.textContent = "";
      submit.disabled = true;
      try {
        const result = await startRun(
          "tracklists-add",
          addParams(url.value, text.value, title.value),
        );
        message.textContent =
          result?.status === "done"
            ? "Tracklist added. New finds are available in the queue."
            : "Check Sync status for the outcome and next steps.";
      } catch (error) {
        message.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    };
    details.append(form);
    return details;
  }
  function mount(target) {
    unmount();
    root = target;
    const toolbar = el("form", null, "form-row directory-toolbar");
    const roles = select([
      ["dj", "DJs"],
      ["producer", "Original producers"],
      ["remixer", "Remixers / editors"],
    ]);
    roles.value = role;
    const filter = select([
      ["", "All preferences"],
      ...preferenceLevels.filter(([value]) => value),
    ]);
    filter.value = preference;
    const searchInput = el("input");
    searchInput.type = "search";
    searchInput.value = search;
    searchInput.placeholder = "Find a person";
    const submit = el("button", "Find");
    submit.type = "submit";
    toolbar.append(
      field("Role", roles),
      field("Preference", filter),
      field("Name", searchInput),
      submit,
    );
    toolbar.onsubmit = (event) => {
      event.preventDefault();
      role = roles.value;
      preference = filter.value;
      search = searchInput.value.trim();
      offset = 0;
      loadDirectory();
    };
    const clear = button("Clear filters", () => {
      filter.value = "";
      searchInput.value = "";
      toolbar.requestSubmit();
    }, "text-button");
    clear.type = "button";
    toolbar.append(clear);
    roles.onchange = filter.onchange = () => toolbar.requestSubmit();
    const next = button("Who we’ll search next", loadPlan);
    next.type = "button";
    content = el("div");
    const tools = el("div", null, "directory-tools");
    tools.append(next, addForm());
    root.replaceChildren(toolbar, tools, content);
    loadDirectory();
  }
  function unmount() {
    generation++;
    root = null;
    content = null;
  }
  return { mount, unmount, preferenceControl };
}
