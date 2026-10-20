export const settingFields = [
  {
    key: "search_target_exploration_share", label: "Explore beyond your usual DJs",
    help: "Reserve this share of suggested searches for people credited in your collection whose sets may be less familiar. This changes who you search, not which tracks qualify for recommendations.",
    values: [[0, "None"], [0.2, "20% of searches"], [0.35, "35% of searches"], [0.5, "50% of searches"]],
    min: 0, max: 0.5, step: "any", unit: 100, customLabel: "Custom share of searches (%)",
  },
  {
    key: "popularity_max_contribution", label: "Limit the effect of popularity",
    help: "Your reviews teach whether widely played tracks suit you. This caps how far play counts can raise or lower a track’s ranking score; it does not favour popular or obscure music by itself.",
    values: [[0, "Ignore play counts"], [0.25, "Up to ±0.25 points"], [0.5, "Up to ±0.5 points"], [1, "Up to ±1 point"]],
    min: 0, max: 10, step: "any", customLabel: "Custom popularity limit (points)",
  },
  {
    key: "freshness_weight", label: "Recent-set boost",
    help: "Move tracks played in recent DJ sets higher in the list. This changes their order, not whether they qualify as recommendations. It refers to DJ sets, not your own listening.",
    values: [[0, "No boost"], [1, "+1 point when played today"], [2, "+2 points when played today"], [4, "+4 points when played today"]],
    min: 0, max: 10, step: "any", customLabel: "Custom recent-set boost (points)",
  },
  {
    key: "freshness_half_life_days", label: "Halve the boost after",
    help: "Measured from the latest set that played the track. The boost keeps fading: after two of these periods, a quarter remains.",
    values: [[30, "30 days"], [90, "90 days"], [180, "180 days"], [365, "365 days"]],
    min: 1, max: 3650, step: 1, customLabel: "Custom fade period (days)",
  },
];

export function settingPreset(field, value) {
  return field.values.some(([v]) => v === value) ? String(value) : "custom";
}

export async function saveSetting(api, key, value) {
  try {
    return {
      settings: await api("/api/settings", {
        method: "PATCH",
        body: JSON.stringify({ [key]: value }),
      }),
    };
  } catch (error) {
    try {
      return { settings: await api("/api/settings"), error };
    } catch {
      return { error };
    }
  }
}

export function createTuning({ api, el, button, onPeople }) {
  let root = null, generation = 0, settings, status, section = "taste";
  const pending = new Set();
  const flushers = new Set();
  const drafts = new Map();
  const current = (g) => root && g === generation;

  function settingForm(spec) {
    const form = el("div", null, spec.values ? "setting-row" : "preference-field");
    form.dataset.setting = spec.key;
    const label = el("label", null, "field");
    const title = el("span", spec.label);
    const input = el(spec.values ? "select" : "textarea");
    const initial = drafts.get(spec.key) ?? settings[spec.key] ?? "";
    let stored = settings[spec.key] ?? "", timer = null, saving = false, uncertain = false;
    let dirty = drafts.has(spec.key);
    input.id = `setting-${spec.key}`;
    label.htmlFor = input.id;
    label.append(title);
    const help = el("p", spec.help, "muted setting-help");
    help.id = `${input.id}-help`;
    if (spec.help) input.setAttribute("aria-describedby", help.id);
    const feedback = el("span", "", "save-status");
    feedback.setAttribute("role", "status");
    let custom = null;
    const unit = spec.unit || 1;
    if (spec.values) {
      for (const [value, text] of [...spec.values, ["custom", "Custom"]]) {
        const option = el("option", text); option.value = String(value); input.append(option);
      }
      input.value = settingPreset(spec, initial);
      custom = el("input"); custom.type = "number";
      custom.min = spec.min * unit; custom.max = spec.max * unit; custom.step = spec.step;
      custom.required = true; custom.value = initial * unit;
      custom.setAttribute("aria-label", spec.customLabel);
      custom.setAttribute("aria-describedby", help.id);
    } else {
      input.rows = 3; input.value = initial; input.placeholder = spec.placeholder || "";
    }
    const updateCustom = () => {
      if (custom) { custom.hidden = input.value !== "custom"; custom.disabled = custom.hidden; }
    };
    updateCustom();
    const controls = el("div", null, "setting-controls");
    controls.append(input);
    if (custom) controls.append(custom);
    controls.append(feedback);
    const description = el("div", null, "setting-description");
    description.append(label);
    if (spec.help) description.append(help);
    form.append(description, controls);
    const value = () => spec.values ? (input.value === "custom" ? Number(custom.value) / unit : Number(input.value)) : input.value;
    const g = generation;
    async function persist() {
      clearTimeout(timer);
      if (saving || (!dirty && !uncertain) || (!uncertain && value() === stored)) return;
      drafts.set(spec.key, value());
      if (custom && !custom.hidden && !custom.checkValidity()) {
        feedback.textContent = `Enter a value from ${custom.min} to ${custom.max}${spec.step === 1 ? " in whole numbers" : ""}.`;
        feedback.classList.add("save-error");
        return;
      }
      const sent = value();
      saving = true;
      feedback.textContent = "Saving…";
      feedback.classList.remove("save-error");
      const operation = saveSetting(api, spec.key, sent);
      pending.add(operation);
      const result = await operation;
      pending.delete(operation);
      saving = false;
      if (result.settings) {
        stored = result.settings[spec.key];
        settings = { ...settings, [spec.key]: stored };
      }
      uncertain = !result.settings;
      dirty = value() !== stored;
      if (stored === sent && drafts.get(spec.key) === sent) drafts.delete(spec.key);
      if (!current(g)) {
        if (!result.error && value() !== sent) void persist();
        return;
      }
      if (result.error && (uncertain || stored !== sent)) {
        feedback.textContent = "Not saved. " + result.error.message;
        feedback.classList.add("save-error");
        retry.hidden = false;
      } else {
        feedback.textContent = "Saved";
        retry.hidden = true;
        if (value() !== sent) void persist();
      }
    }
    const retry = button("Retry", () => persist(), "save-retry");
    retry.hidden = true; controls.append(retry);
    function schedule() {
      clearTimeout(timer);
      dirty = true;
      drafts.set(spec.key, value());
      feedback.textContent = "Unsaved changes";
      timer = setTimeout(() => void persist(), 700);
    }
    if (spec.values) {
      input.onchange = () => {
        updateCustom();
        if (input.value !== "custom") {
          custom.value = Number(input.value) * unit;
          dirty = true; drafts.set(spec.key, value()); void persist();
        }
      };
      custom.oninput = schedule;
      custom.onblur = () => void persist();
    } else {
      input.oninput = schedule;
      input.onblur = () => void persist();
    }
    flushers.add(() => { clearTimeout(timer); void persist(); });
    if (initial !== stored) {
      feedback.textContent = "Not saved. Your edit is still here.";
      feedback.classList.add("save-error");
      retry.hidden = false;
    }
    return form;
  }
  function render() {
    root.replaceChildren();
    if (section === "discovery") {
      const discovery = el("section", null, "settings-section settings-list");
      discovery.append(el("h2", "Discovery"), el("p", "Changes save automatically. Search choices apply to the next plan; ranking changes apply when recommendations are next updated.", "muted"));
      for (const spec of settingFields) discovery.append(settingForm(spec));
      root.append(discovery);
      return;
    }
    const preferences = el("section", null, "settings-section");
    preferences.append(el("h2", "Your preferences"), el("p", "Optional. Your collection and reviews already guide your recommendations.", "muted"));
    const fields = el("div", null, "preference-fields");
    fields.append(
      settingForm({ key: "more_of", label: "More of", placeholder: "Deep, percussive house" }),
      settingForm({ key: "less_of", label: "Less of", placeholder: "Big vocal hooks and familiar remakes" }),
    );
    preferences.append(fields, el("p", "Changes save automatically and apply the next time you dig.", "muted settings-footnote"));
    if (!(status.judge?.enabled && status.judge?.ready)) {
      preferences.append(el("p", "Connect music assessment in Connections to use these preferences.", "muted"));
    }
    root.append(preferences);
    const people = el("a", "Manage DJ, producer and remixer preferences →", "settings-people-link");
    people.href = "/?view=people";
    if (onPeople) people.onclick = (event) => { event.preventDefault(); onPeople(); };
    root.append(people);
  }
  return {
    async mount(target, options = {}) {
      root = target;
      section = options.section || "taste";
      const g = ++generation;
      root.replaceChildren(el("p", "Loading settings…", "muted"));
      try {
        while (pending.size) await Promise.all([...pending]);
        const result = await Promise.all([api("/api/settings"), section === "discovery" ? Promise.resolve({}) : api("/api/status")]);
        if (!current(g)) return;
        [settings, status] = result;
        render();
      } catch (error) {
        if (current(g)) { const text = el("p", error.message); text.setAttribute("role", "alert"); root.replaceChildren(text); }
      }
    },
    unmount() {
      for (const flush of flushers) flush();
      flushers.clear();
      generation++; root = null;
    },
  };
}
