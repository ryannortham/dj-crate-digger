export const settingFields = [
  {
    key: "search_target_exploration_share", label: "Explore",
    options: [
      [0, "0%", "Only search proven artists you prefer."],
      [0.1, "10%", "Use 10% of searches to explore less familiar artists from your collection."],
      [0.2, "20%", "Use 20% of searches to explore less familiar artists from your collection."],
      [0.35, "35%", "Use 35% of searches to explore less familiar artists from your collection."],
      [0.5, "50%", "Use 50% of searches to explore less familiar artists from your collection."],
    ],
    default: 0.2,
  },
  {
    key: "popularity_preference", label: "Popularity",
    options: [
      [-1, "Strongly avoid", "Strongly avoid popular tracks."],
      [-0.5, "Avoid", "Avoid popular tracks."],
      [0, "No preference", "Popular tracks rank like any other."],
      [0.5, "Prefer", "Prefer popular tracks."],
      [1, "Strongly prefer", "Strongly prefer popular tracks."],
    ],
    default: 0,
  },
  {
    key: "freshness_weight", label: "Track age",
    options: [
      [0, "Off", "Track age does not affect recommendations."],
      [1, "Slowly", "Tracks lose priority after about six months, unless DJs keep playing them."],
      [2, "Steadily", "Tracks lose priority after about three months, unless DJs keep playing them."],
      [5, "Quickly", "Tracks lose priority after about a month, unless DJs keep playing them."],
      [10, "Very quickly", "Tracks lose priority after about two weeks, unless DJs keep playing them."],
    ],
    default: 1,
  },
];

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
    const form = el("div", null, spec.options ? "setting-row choice-setting" : "preference-field");
    form.dataset.setting = spec.key;
    const initial = drafts.get(spec.key) ?? settings[spec.key] ?? spec.default ?? "";
    let stored = settings[spec.key] ?? spec.default ?? "", timer = null, saving = false, uncertain = false;
    let dirty = drafts.has(spec.key), selected = initial;
    const input = spec.options ? null : el("textarea");
    const label = el(spec.options ? "span" : "label", null, "field");
    label.id = `setting-${spec.key}-label`;
    label.append(el("span", spec.label));
    const heading = el("div", null, "setting-heading");
    heading.append(label);
    const description = el("div", null, "setting-description");
    description.append(heading);
    const controls = el("div", null, "setting-controls");
    const feedback = el("span", "", "save-status");
    feedback.setAttribute("role", "status");
    const value = () => spec.options ? Number(selected) : input.value;
    const g = generation;
    if (spec.options) {
      const choices = el("div", null, "setting-choices");
      choices.setAttribute("role", "radiogroup");
      choices.setAttribute("aria-labelledby", label.id);
      const effect = el("p", "", "setting-effect");
      effect.id = `setting-${spec.key}-effect`;
      effect.setAttribute("aria-live", "polite");
      choices.setAttribute("aria-describedby", effect.id);
      const radios = spec.options.map(([amount, text]) => {
        const option = el("label", null, "setting-choice");
        const radio = el("input");
        radio.type = "radio"; radio.name = spec.key; radio.value = amount;
        radio.onclick = () => choose(amount);
        radio.onchange = () => { if (radio.checked) choose(amount); };
        option.append(radio, el("span", text));
        choices.append(option);
        return radio;
      });
      const updateChoices = () => {
        const nearest = spec.options.reduce((best, option) =>
          Math.abs(option[0] - value()) < Math.abs(best[0] - value()) ? option : best);
        radios.forEach(radio => { radio.checked = Number(radio.value) === nearest[0]; });
        effect.textContent = nearest[2];
      };
      function choose(amount) {
        if (value() === Number(amount)) return;
        selected = amount;
        updateChoices();
        schedule();
        void persist();
      }
      updateChoices();
      controls.append(choices, effect);
    } else {
      input.id = `setting-${spec.key}`;
      label.htmlFor = input.id;
      input.rows = 3; input.value = initial; input.placeholder = spec.placeholder || "";
      input.oninput = schedule;
      input.onblur = () => void persist();
      controls.append(input);
    }
    controls.append(feedback);
    const retry = button("Retry", () => persist(), "save-retry");
    retry.hidden = true;
    controls.append(retry);
    form.append(description, controls);
    async function persist() {
      clearTimeout(timer);
      if (saving || (!dirty && !uncertain) || (!uncertain && value() === stored)) return;
      drafts.set(spec.key, value());
      const sent = value();
      saving = true;
      feedback.textContent = "";
      form.setAttribute("aria-busy", "true");
      feedback.classList.remove("save-error");
      const operation = saveSetting(api, spec.key, sent);
      pending.add(operation);
      const result = await operation;
      pending.delete(operation);
      saving = false;
      form.removeAttribute("aria-busy");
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
        feedback.textContent = "Couldn’t apply change. " + result.error.message;
        feedback.classList.add("save-error");
        retry.hidden = false;
      } else {
        feedback.textContent = "";
        retry.hidden = true;
        if (value() !== sent) void persist();
      }
    }
    function schedule() {
      clearTimeout(timer);
      dirty = true;
      drafts.set(spec.key, value());
      feedback.textContent = "";
      feedback.classList.remove("save-error");
      retry.hidden = true;
      timer = setTimeout(() => void persist(), 700);
    }
    flushers.add(() => { clearTimeout(timer); void persist(); });
    if (initial !== stored) {
      feedback.textContent = "Couldn’t apply change. Try again.";
      feedback.classList.add("save-error");
      retry.hidden = false;
    }
    return form;
  }
  function render() {
    root.replaceChildren();
    if (section === "discovery") {
      const discovery = el("section", null, "discovery-settings");
      discovery.setAttribute("aria-label", "Discovery preferences");
      for (const spec of settingFields) {
        const group = el("div", null, "discovery-group");
        group.append(settingForm(spec));
        discovery.append(group);
      }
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
    preferences.append(fields);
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
