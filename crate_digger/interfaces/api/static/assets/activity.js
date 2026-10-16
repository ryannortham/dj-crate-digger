import { safeUrl, dateLabel } from "./core.js";

const names = {
  sync: "Sync",
  "crates-create": "Make crate",
  "collection-sync": "Update collection",
  "tracklists-fetch": "Find tracklists",
  "tracklists-add": "Add tracklist",
  "links-match": "Find listening links",
  "playlist-sync": "Update review playlist",
  "integrations-login": "Connect account",
  "model-train": "Update recommendations",
  "model-eval": "Check recommendations",
};
export function runLabel(kind) {
  return names[kind] || "Library task";
}
export function readableMessage(value, progress = false) {
  const message = String(value || "").replace(
    /^[A-Za-z]+(?:Error|Unavailable):\s*/,
    "",
  );
  if (
    progress &&
    /judg(?:e|ing)|model|train|\bfit\b|scor(?:e|ing)|exploration|weight|probability/i.test(
      message,
    )
  )
    return "Updating recommendations…";
  return message
    .replace(/\bjudg(?:e|ing)\b/gi, "music assessment")
    .replace(/\bmodels?\b/gi, "recommendations")
    .replace(/\btraining\b/gi, "updating recommendations")
    .replace(/\bfit\b/gi, "match")
    .replace(/\bscores?\b/gi, "match strength")
    .replace(/\bexploration\b/gi, "wildcards")
    .replace(/\bweights?\b/gi, "preference strength")
    .replace(/\bprobability\b/gi, "likelihood");
}
export function runOutcome(run) {
  const label = runLabel(run.kind);
  if (run.status === "running") return `${label} is running…`;
  if (run.status === "done")
    return `${label} complete.${run.result?.crate_skipped ? ` ${run.result.crate_skipped}` : ""}`;
  if (run.status === "blocked")
    return `${label} needs attention. A source may need a browser challenge completed with the CLI’s --headed option. Check the connection hints below.`;
  const reason = readableMessage(run.error).trim();
  return `${label} failed.${reason ? ` ${reason}` : ""} Check connections in Activity and try again.`;
}
export function loginLink(message) {
  return safeUrl(message?.match(/https:\/\/[^\s)]+/)?.[0]);
}

export function createActivity({
  api,
  el,
  button,
  notify,
  onComplete,
  progressRoot,
}) {
  let root = null,
    generation = 0,
    active = null,
    submitting = false,
    following = false;
  let historyRoot = null,
    integrationsRoot = null;
  const controls = new Set(),
    integrationControls = new Set();
  function busy() {
    return submitting || following || active !== null;
  }
  function updateControls() {
    for (const control of controls) control.disabled = busy();
  }
  function progress(run) {
    progressRoot.hidden = false;
    progressRoot.replaceChildren(el("p", runOutcome(run)));
    for (const event of (run.events || []).slice(-4)) {
      if (event.line)
        progressRoot.append(
          el("p", readableMessage(event.line, true), "muted"),
        );
    }
    // Keep the device link visible even after newer progress replaces its line.
    const login = [...(run.events || [])]
      .reverse()
      .find((event) => event.event === "login");
    if (login) {
      const message = login.message || login.line || "";
      progressRoot.append(el("p", message));
      const url = loginLink(message);
      if (url) {
        const link = el("a", "Open account connection");
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        progressRoot.append(link);
      }
    }
  }
  async function follow(run) {
    if (following) return null;
    following = true;
    active = run;
    updateControls();
    try {
      progress(run);
      while (run.status === "running") {
        await new Promise((resolve) => setTimeout(resolve, 1200));
        run = await api(`/api/runs/${run.id}`);
        active = run;
        progress(run);
      }
      active = null;
      notify(runOutcome(run));
      if (onComplete) await onComplete(run);
      if (root) await refresh();
      return run;
    } catch (error) {
      const message =
        active?.status === "running"
          ? "Could not check this task. It may still be running. Check again before starting another."
          : error.message;
      progressRoot.hidden = false;
      progressRoot.replaceChildren(el("p", message));
      if (active?.status === "running") {
        progressRoot.append(button("Check again", () => follow(active)));
      }
      notify(message);
      return null;
    } finally {
      following = false;
      updateControls();
    }
  }
  async function startRun(kind, params = {}) {
    if (busy()) {
      notify("Another task is running. Wait for it to finish, then try again.");
      return null;
    }
    if (
      kind === "playlist-sync" &&
      !globalThis.confirm(
        "Update your review playlist? This changes its tracks to match your current queue.",
      )
    )
      return null;
    submitting = true;
    updateControls();
    progressRoot.hidden = false;
    progressRoot.replaceChildren(
      el("p", `Starting ${runLabel(kind).toLowerCase()}…`),
    );
    let run;
    try {
      run = await api("/api/runs", {
        method: "POST",
        body: JSON.stringify({ kind, params }),
      });
    } catch (error) {
      progressRoot.replaceChildren(el("p", error.message));
      notify(error.message);
      return null;
    } finally {
      submitting = false;
      updateControls();
    }
    return follow(run);
  }
  function taskButton(label, kind, params = {}, integration = false) {
    const control = button(label, () => startRun(kind, params));
    if (integration) integrationControls.add(control);
    controls.add(control);
    control.disabled = busy();
    return control;
  }
  async function refresh() {
    const version = ++generation;
    try {
      const [runs, integrations] = await Promise.all([
        api("/api/runs"),
        api("/api/integrations"),
      ]);
      if (!root || version !== generation) return;
      historyRoot.replaceChildren(
        el("h2", "Recent activity", "section-heading"),
      );
      if (!runs.length)
        historyRoot.append(el("p", "No activity yet.", "muted"));
      for (const run of runs) {
        const row = el("div", null, "list-row");
        row.append(
          el("strong", runLabel(run.kind)),
          el("p", runOutcome(run)),
          el("time", dateLabel(run.started_at)),
        );
        const saved = el("div");
        saved.hidden = true;
        let loaded = false;
        const details = button("Show saved progress", async () => {
          if (loaded) {
            saved.hidden = !saved.hidden;
            details.textContent = saved.hidden ? "Show saved progress" : "Hide saved progress";
            return;
          }
          details.disabled = true;
          try {
            const history = await api(`/api/runs/${run.id}`);
            if (!root || version !== generation) return;
            saved.replaceChildren();
            if (history.events_truncated)
              saved.append(el("p", "Earlier progress expired; showing the saved tail.", "muted"));
            if (!history.events?.length)
              saved.append(el("p", "No saved progress is available for this task.", "muted"));
            for (const event of history.events || [])
              saved.append(el("p", `${event.recorded_at || ""} ${readableMessage(event.line, true)}`.trim(), "muted"));
            loaded = true;
            saved.hidden = false;
            details.textContent = "Hide saved progress";
          } catch (error) {
            if (root && version === generation) notify(error.message);
          } finally {
            details.disabled = false;
          }
        });
        row.append(details, saved);
        historyRoot.append(row);
      }
      for (const control of integrationControls) controls.delete(control);
      integrationControls.clear();
      integrationsRoot.replaceChildren(
        el("h2", "Connections", "section-heading"),
      );
      for (const integration of integrations) {
        const row = el("section", null, "panel");
        row.append(
          el("h3", integration.label),
          el("p", integration.enabled ? "Enabled" : "Not enabled", "muted"),
        );
        for (const hint of integration.hints || [])
          row.append(el("p", readableMessage(hint)));
        if (integration.enabled && !integration.hints?.length)
          row.append(el("p", "No setup steps needed.", "muted"));
        if (integration.enabled && integration.capabilities?.includes("login"))
          row.append(
            taskButton(
              `Connect ${integration.label}`,
              "integrations-login",
              { name: integration.name },
              true,
            ),
          );
        integrationsRoot.append(row);
      }
      const running = runs.find((run) => run.status === "running");
      if (running && !busy()) void follow(running);
    } catch (error) {
      if (root && version === generation) {
        notify(error.message);
        historyRoot.replaceChildren(
          el("p", error.message),
          button("Try again", refresh),
        );
      }
    }
  }
  function mount(target) {
    unmount();
    root = target;
    const actions = el("section", null, "panel");
    actions.append(el("h2", "Keep your library up to date", "section-heading"));
    const row = el("div", null, "form-row");
    row.append(
      taskButton("Update collection", "collection-sync"),
      taskButton("Find listening links", "links-match"),
      taskButton("Update review playlist", "playlist-sync"),
    );
    actions.append(row);
    historyRoot = el("section", null, "panel");
    integrationsRoot = el("section", null, "panel");
    root.replaceChildren(actions, historyRoot, integrationsRoot);
    void refresh();
  }
  function unmount() {
    root = null;
    generation++;
    controls.clear();
    integrationControls.clear();
  }
  return { mount, unmount, startRun };
}
