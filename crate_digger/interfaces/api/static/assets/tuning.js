export const settingFields = [
  {
    key: "queue_size",
    label: "Tracks per queue",
    help: "How many tracks to review at once.",
    values: [
      [10, "A quick listen · 10"],
      [30, "A regular session · 30"],
      [50, "A longer session · 50"],
    ],
    min: 1,
    max: 500,
    step: 1,
  },
  {
    key: "exploration_share",
    label: "Wildcards",
    help: "Leave room for tracks outside your usual favourites.",
    values: [
      [0, "None"],
      [0.1, "A few · 10%"],
      [0.25, "More surprises · 25%"],
      [0.5, "Half the queue · 50%"],
    ],
    min: 0,
    max: 0.5,
    step: "any",
  },
  {
    key: "freshness_weight",
    label: "How much recent plays matter",
    help: "Give recently played tracks a little more attention.",
    values: [
      [0, "No extra attention"],
      [1, "A little"],
      [2, "More"],
      [4, "A lot"],
    ],
    min: 0,
    max: 10,
    step: "any",
  },
  {
    key: "freshness_half_life_days",
    label: "How long recent plays matter",
    help: "The extra attention halves after this many days.",
    values: [
      [30, "One month · 30 days"],
      [90, "Three months · 90 days"],
      [180, "Six months · 180 days"],
      [365, "One year · 365 days"],
    ],
    min: 1,
    max: 3650,
    step: 1,
  },
  {
    key: "search_target_exploration_share",
    label: "Try new selectors",
    help: "How often a search tries selectors with little evidence so far.",
    values: [
      [0, "Stay with familiar selectors"],
      [0.2, "Sometimes · 20%"],
      [0.35, "Often · 35%"],
      [0.5, "Half the time · 50%"],
    ],
    min: 0,
    max: 0.5,
    step: "any",
  },
];

export const traitChoices = {
  look: {
    label: "Look for",
    weight: 0.5,
    exclude_above: null,
    require_above: null,
  },
  avoid: {
    label: "Avoid",
    weight: -0.5,
    exclude_above: null,
    require_above: null,
  },
  require: {
    label: "Require",
    weight: 0,
    exclude_above: null,
    require_above: 0.5,
  },
  exclude: {
    label: "Exclude",
    weight: 0,
    exclude_above: 0.5,
    require_above: null,
  },
};
const traitKeys = ["weight", "exclude_above", "require_above"];
export function customSettingState(selection) {
  return { hidden: selection !== "custom", disabled: selection !== "custom" };
}
export function settingPreset(field, value) {
  return field.values.some(([v]) => v === value) ? String(value) : "custom";
}
export function traitPreset(trait) {
  return (
    Object.entries(traitChoices).find(([, choice]) =>
      traitKeys.every((k) => trait[k] === choice[k]),
    )?.[0] || "custom"
  );
}
export function traitBody(trait, choice, question) {
  const values = choice === "custom" ? trait : traitChoices[choice];
  return {
    question,
    ...Object.fromEntries(traitKeys.map((key) => [key, values[key]])),
  };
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

export function createTuning({ api, el, button, notify }) {
  let root = null,
    generation = 0,
    settings,
    traits,
    status;
  const current = (g) => root && g === generation;
  function message(form, text) {
    let output = form.querySelector('[role="status"]');
    if (!output) {
      output = el("p", "", "muted");
      output.setAttribute("role", "status");
      form.append(output);
    }
    output.textContent = text;
  }
  function field(label, input) {
    const wrapper = el("label", null, "field");
    wrapper.append(el("span", label), input);
    return wrapper;
  }
  function option(select, value, label) {
    const item = el("option", label);
    item.value = value;
    select.append(item);
  }
  function settingForm(spec) {
    const form = el("form", null, "panel setting-form");
    if (!spec.values) form.classList.add("notes-form");
    const input = el(spec.values ? "input" : "textarea");
    input.value = settings[spec.key] ?? "";
    let select;
    if (spec.values) {
      input.type = "number";
      input.min = spec.min;
      input.max = spec.max;
      input.step = spec.step;
      input.required = true;
      select = el("select");
      for (const [value, label] of spec.values)
        option(select, String(value), label);
      option(select, "custom", "Custom value");
      select.value = settingPreset(spec, settings[spec.key]);
      const custom = field("Custom value", input);
      select.onchange = () => {
        const state = customSettingState(select.value);
        custom.hidden = state.hidden;
        input.disabled = state.disabled;
      };
      select.onchange();
      form.append(field(spec.label, select), custom);
    } else {
      input.rows = 5;
      form.append(field(spec.label, input));
    }
    form.append(el("p", spec.help, "muted"));
    const save = button(`Save ${spec.label.toLowerCase()}`, null, "primary");
    save.type = "submit";
    save.setAttribute("aria-label", `Save ${spec.label.toLowerCase()}`);
    save.textContent = "Save";
    form.append(save);
    form.onsubmit = async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      const g = generation;
      const raw =
        select && select.value !== "custom" ? select.value : input.value;
      const value = spec.values ? Number(raw) : raw;
      save.disabled = true;
      message(form, "Saving…");
      const result = await saveSetting(api, spec.key, value);
      if (!current(g)) return;
      save.disabled = false;
      if (result.settings) settings = result.settings;
      if (result.error) {
        if (result.settings) {
          input.value = settings[spec.key];
          if (select) {
            select.value = settingPreset(spec, settings[spec.key]);
            select.onchange();
          }
        }
        message(
          form,
          result.error.message +
            (result.settings
              ? " Stored value reloaded."
              : " Could not reload the stored value. Reopen Taste & settings before trying again."),
        );
      } else {
        message(form, "Saved.");
        notify(`${spec.label} saved.`);
      }
    };
    return form;
  }
  function traitForm(trait = null) {
    const original = trait || {
      name: "",
      question: "",
      weight: 0.5,
      exclude_above: null,
      require_above: null,
    };
    const form = el("form", null, "panel trait-form");
    const name = el("input");
    name.value = original.name;
    name.required = true;
    name.pattern = "[a-z0-9_]{1,40}";
    name.maxLength = 40;
    name.readOnly = !!trait;
    const question = el("textarea");
    question.value = original.question;
    question.rows = 2;
    question.required = true;
    question.minLength = 5;
    question.maxLength = 500;
    const choice = el("select");
    for (const [key, value] of Object.entries(traitChoices))
      option(choice, key, value.label);
    if (traitPreset(original) === "custom")
      option(choice, "custom", "Custom · keep existing values");
    choice.value = traitPreset(original);
    form.append(
      field("Short name (lower-case letters, numbers or underscores)", name),
      field("A yes/no question about the music", question),
      field("What should happen?", choice),
    );
    const explanation = el("p", "", "muted");
    const explain = () => {
      explanation.textContent = {
        look: "Give matching tracks more attention.",
        avoid: "Give matching tracks less attention.",
        require: "Only include tracks with a more-likely-than-not yes answer.",
        exclude: "Leave out tracks with a more-likely-than-not yes answer.",
        custom:
          "Your existing custom strength and cut-offs will be kept unless you choose another option.",
      }[choice.value];
    };
    choice.onchange = explain;
    explain();
    form.append(explanation);
    const save = button(trait ? "Save trait" : "Add trait", null, "primary");
    save.type = "submit";
    form.append(save);
    let remove;
    async function mutate(method) {
      if (save.disabled) return;
      const g = generation;
      save.disabled = true;
      if (remove) remove.disabled = true;
      message(form, method === "DELETE" ? "Removing…" : "Saving…");
      try {
        const result = await api(
          `/api/traits/${encodeURIComponent(name.value)}`,
          {
            method,
            ...(method === "PUT"
              ? {
                  body: JSON.stringify(
                    traitBody(original, choice.value, question.value),
                  ),
                }
              : {}),
          },
        );
        if (!current(g)) return;
        traits = result;
        renderTraits();
        notify(method === "DELETE" ? "Trait removed." : "Trait saved.");
      } catch (error) {
        if (!current(g)) return;
        try {
          const result = await api("/api/traits");
          if (!current(g)) return;
          traits = result;
          renderTraits();
          message(
            root.querySelector("[data-traits]"),
            `${error.message} Stored traits reloaded.`,
          );
        } catch {
          if (current(g))
            message(
              form,
              `${error.message} Could not reload stored traits. Reopen Taste & settings before trying again.`,
            );
        }
      } finally {
        if (current(g)) {
          save.disabled = false;
          if (remove) remove.disabled = false;
        }
      }
    }
    form.onsubmit = (event) => {
      event.preventDefault();
      mutate("PUT");
    };
    if (trait) {
      remove = button("Remove trait", () => mutate("DELETE"));
      remove.type = "button";
      form.append(remove);
    }
    return form;
  }
  function renderTraits() {
    const section = root.querySelector("[data-traits]");
    section.replaceChildren(el("h3", "Look for, avoid, require or exclude"));
    section.append(
      el(
        "p",
        "Describe each trait as a yes/no question, such as ‘Does this track have vocals?’",
        "muted",
      ),
    );
    for (const trait of traits) section.append(traitForm(trait));
    section.append(el("h3", "Add a trait"), traitForm());
  }
  function render() {
    root.replaceChildren(
      el(
        "p",
        "Make one change at a time. Each Save applies only to that field.",
        "muted",
      ),
    );
    root.append(
      el(
        "p",
        "Reviews teach your preferences immediately without paid calls. Sync also uses your latest likes and dislikes to reassess recommendations; that can use paid calls.",
        "muted",
      ),
    );
    const navigation = el("nav", null, "section-nav");
    navigation.setAttribute("aria-label", "Tuning sections");
    for (const [id, label] of [["discovery-settings", "Discovery"], ["taste-notes", "Your taste"], ["taste-traits", "Traits"]]) {
      const link = el("a", label);
      link.href = `#${id}`;
      link.onclick = (event) => {
        event.preventDefault();
        const section = root.querySelector(`#${id}`);
        section.scrollIntoView({ block: "start" });
        section.focus({ preventScroll: true });
      };
      navigation.append(link);
    }
    root.prepend(navigation);
    const settingsList = el("section", null, "settings-list");
    settingsList.id = "discovery-settings";
    settingsList.tabIndex = -1;
    settingsList.append(el("h2", "Discovery", "section-heading"));
    settingsList.setAttribute("aria-label", "Discovery settings");
    for (const spec of settingFields) settingsList.append(settingForm(spec));
    settingsList.append(settingForm({
      key: "search_target_notes",
      label: "Search guidance",
      help: "Describe the music and selectors to favour or avoid when finding sets. This guides the next search assessment; it does not change track ranking. Saving makes no paid calls.",
    }));
    root.append(settingsList);
    const available = status.judge?.enabled && status.judge?.ready;
    const tasteHeading = el("h2", "Describe your taste", "section-heading");
    tasteHeading.id = "taste-notes";
    tasteHeading.tabIndex = -1;
    root.append(
      tasteHeading,
      el(
        "p",
        available
          ? "Notes and traits help assess each track against your taste. Changing notes or questions can require paid calls when recommendations next load."
          : "Notes and traits have no effect until music assessment is available and enabled. You can still save them for later.",
        "muted",
      ),
    );
    root.append(
      settingForm({
        key: "notes",
        label: "Your notes",
        help: "Describe what you want to hear, in your own words.",
      }),
    );
    const section = el("section");
    section.setAttribute("data-traits", "");
    section.id = "taste-traits";
    section.tabIndex = -1;
    root.append(section);
    renderTraits();
  }
  return {
    async mount(target) {
      root = target;
      const g = ++generation;
      root.replaceChildren(el("p", "Loading your tuning…", "muted"));
      try {
        const result = await Promise.all([
          api("/api/settings"),
          api("/api/traits"),
          api("/api/status"),
        ]);
        if (!current(g)) return;
        [settings, traits, status] = result;
        render();
      } catch (error) {
        if (!current(g)) return;
        const text = el("p", error.message);
        text.setAttribute("role", "alert");
        root.replaceChildren(text);
      }
    },
    unmount() {
      generation++;
      root = null;
    },
  };
}
