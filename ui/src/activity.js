import { safeUrl, dateLabel } from "./core.js";

const names = {
  sync: "Dig",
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
  const label = run.params?.prepare_only ? "Suggestions" : runLabel(run.kind);
  if (run.status === "running") return `${label} is running…`;
  if (run.status === "done")
    return `${label} complete.${(run.result?.ranking_skipped || run.result?.crate_skipped) ? ` ${run.result.ranking_skipped || run.result.crate_skipped}` : ""}`;
  if (run.status === "blocked")
    return `${label} needs attention. A source may need a browser challenge completed with the CLI’s --headed option. Check Connections in Settings.`;
  const reason = readableMessage(run.error).trim();
  return `${label} failed.${reason ? ` ${reason}` : ""} Check Connections in Settings and try again.`;
}
export function runSummary(run) {
  const result = run.result || {};
  const parts = [];
  const crate = result.crate || (run.kind === "crates-create" && result);
  if (crate?.id) parts.push(`${crate.track_count ?? crate.items?.length ?? 0} tracks saved in ${crate.name || "your crate"}.`);
  if (result.queue) parts.push(`${result.queue.total ?? result.queue.items?.length ?? 0} current recommendations updated.`);
  const enrichment = result.enrichment;
  if (enrichment?.failed) parts.push(`${enrichment.failed} artwork ${enrichment.failed === 1 ? "lookup" : "lookups"} failed. Open Dig activity for next steps.`);
  if (enrichment?.deferred) parts.push(`${enrichment.deferred} artwork ${enrichment.deferred === 1 ? "lookup" : "lookups"} deferred until a later run.`);
  return parts.join(" ");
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
  onOpenActivity,
  onDismiss,
  onStatus,
}) {
  let root = null,
    generation = 0,
    active = null,
    submitting = false,
    following = false;
  let completionTimer = null;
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
  function clearCompletionTimer() {
    clearTimeout(completionTimer);
    completionTimer = null;
  }
  function dismiss() {
    clearCompletionTimer();
    const focused = progressRoot.contains?.(globalThis.document?.activeElement);
    progressRoot.hidden = true;
    if (focused) onDismiss?.();
  }
  function statusPanel(message, { terminal = false, retry = null } = {}) {
    clearCompletionTimer();
    progressRoot.hidden = false;
    const heading = el("div", null, "run-heading");
    const text = el("p", message, "run-title");
    text.setAttribute("role", "status");
    heading.append(text);
    const actions = el("div", null, "run-actions");
    if (retry) actions.append(button("Check again", retry));
    if (onOpenActivity) actions.append(button("View activity", () => {
      dismiss();
      onOpenActivity();
    }));
    if (terminal) actions.append(button("Dismiss", dismiss));
    heading.append(actions);
    progressRoot.replaceChildren(heading);
  }
  function progress(run) {
    onStatus?.(run);
    const focused = progressRoot.contains?.(globalThis.document?.activeElement)
      ? globalThis.document.activeElement.textContent : null;
    const restoreFocus = () => {
      if (!focused) return;
      const controls = [...progressRoot.querySelectorAll("button,summary,a")];
      (controls.find(node => node.textContent === focused) || controls[0])?.focus({ preventScroll: true });
    };
    const terminal = run.status !== "running";
    statusPanel(runOutcome(run), { terminal });
    if (terminal) {
      const summary = runSummary(run);
      if (summary) progressRoot.append(el("p", summary, "run-summary"));
      // Success gets out of the way. Problems remain until acknowledged.
      if (run.status === "done" && !run.result?.crate_skipped && !run.result?.ranking_skipped &&
          !run.result?.enrichment?.failed && !run.result?.enrichment?.deferred) {
        const expire = () => {
          if (progressRoot.contains?.(globalThis.document?.activeElement) ||
              progressRoot.matches?.(":hover")) {
            completionTimer = setTimeout(expire, 8000);
            completionTimer?.unref?.();
            return;
          }
          progressRoot.hidden = true;
          completionTimer = null;
        };
        completionTimer = setTimeout(expire, 8000);
        completionTimer?.unref?.();
      }
      restoreFocus();
      return;
    }
    const events = (run.events || []).filter(event => event.line && event.event !== "login");
    const latest = events.at(-1);
    if (latest) progressRoot.append(el("p", readableMessage(latest.line, true), "run-summary"));
    if (events.length > 1) {
      const details = el("details", null, "run-progress");
      details.open = progressRootExpanded;
      details.ontoggle = () => { progressRootExpanded = details.open; };
      details.append(el("summary", "Recent progress"));
      for (const event of events.slice(-4))
        details.append(el("p", readableMessage(event.line, true), "muted"));
      progressRoot.append(details);
    }
    // Account connection is actionable and must stay visible while it is running.
    const login = [...(run.events || [])].reverse().find(event => event.event === "login");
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
    restoreFocus();
  }
  let progressRootExpanded = false;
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
      if (onComplete) await onComplete(run);
      if (root) await refresh();
      return run;
    } catch (error) {
      const message =
        active?.status === "running"
          ? "Could not check this task. It may still be running. Check again before starting another."
          : error.message;
      statusPanel(message, {
        terminal: active?.status !== "running",
        retry: active?.status === "running" ? () => follow(active) : null,
      });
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
    progressRootExpanded = false;
    statusPanel(`Starting ${runLabel(kind).toLowerCase()}…`);
    let run;
    try {
      run = await api("/api/runs", {
        method: "POST",
        body: JSON.stringify({ kind, params }),
      });
    } catch (error) {
      statusPanel(error.message, { terminal: true });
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
        const row = el("div", null, "list-row activity-row");
        row.setAttribute("data-status", run.status);
        row.append(
          el("strong", runLabel(run.kind)),
          el("p", runOutcome(run), "activity-outcome"),
          el("time", dateLabel(run.started_at)),
        );
        const saved = el("div", null, "saved-progress");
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
        const row = el("section", null, "panel connection-panel");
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
  function mount(target, { section = "all" } = {}) {
    unmount();
    root = target;
    const actions = el("section", null, "panel");
    actions.append(el("h2", "Keep your library up to date", "section-heading"));
    const row = el("div", null, "activity-tasks");
    for (const [label, kind, help] of [
      ["Update collection", "collection-sync", "Refresh the music you already own."],
      ["Find listening links", "links-match", "Match your queue to tracks you can play."],
      ["Update review playlist", "playlist-sync", "Replace your provider playlist with the current queue."],
    ]) {
      const card = el("div", null, "task-card");
      card.append(taskButton(label, kind), el("p", help, "muted"));
      row.append(card);
    }
    actions.append(row);
    historyRoot = el("section", null, "panel");
    integrationsRoot = el("section", null, "panel connections-list");
    root.replaceChildren(...(section === "connections" ? [integrationsRoot] : section === "activity" ? [actions, historyRoot] : [actions, integrationsRoot, historyRoot]));
    void refresh();
  }
  function unmount() {
    root = null;
    generation++;
    controls.clear();
    integrationControls.clear();
  }
  return { mount, unmount, startRun, refresh };
}
