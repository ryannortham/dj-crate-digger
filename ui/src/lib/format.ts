import type { Assessment, Queue, Run } from "./types";
export const labels = { up: "Liked", down: "Disliked", dismiss: "Skipped" };
export function safeUrl(value?: string | null) {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}
const calendarDate = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
});
export function dateLabel(value?: string | null) {
  const date = new Date(value || "");
  return Number.isNaN(date.getTime())
    ? "Date unknown"
    : calendarDate.format(date);
}
export function queueNotice(assessment?: Assessment) {
  if (!assessment?.withheld || assessment.ready !== 0) return "";
  const n = assessment.withheld;
  return `${n} ${n === 1 ? "track is" : "tracks are"} hidden because ${n === 1 ? "its assessment is" : "their assessments are"} missing or incomplete for your current taste settings. ${assessment.judge_enabled ? "The cause is not available in this status." : "Taste assessments are switched off."} No assessed recommendations are available yet.`;
}
export const runNames: Record<string, string> = {
  "downloads-add": "Download",
  "identity-repair": "Repair recording identity",
  "genres-enrich": "Categorise track genres",
  "genres-recompute": "Recompute track genres",
  "links-backfill": "Refresh source references",
  sync: "Dig",
  "digs-start": "Dig",
  "assessments-retry": "Assessment retry",
  "digs-prepare": "Prepare sets",
  "collection-sync": "Update collection",
  "tracklists-fetch": "Find tracklists",
  "tracklists-add": "Add tracklist",
  "links-match": "Find listening links",
  "integrations-login": "Connect account",
  "integrations-check": "Test connection",
  "model-train": "Update recommendations",
  "artwork-enrich": "Load artwork",
  "model-eval": "Check recommendations",
};
export const runLabel = (kind: string) => runNames[kind] || kind;
export function runTitle(run: Run) {
  const integration =
    run.result?.label ||
    run.params?.name ||
    run.params?.provider ||
    run.params?.source;
  return typeof integration === "string" && integration
    ? `${runLabel(run.kind)} · ${integration}`
    : runLabel(run.kind);
}
export function runFailureTitle(run: Run) {
  return `${runLabel(run.kind)} ${run.status === "blocked" ? "needs attention" : "failed"}`;
}
export function sourceCheckMessage(status: string, error?: string | null) {
  if (status !== "blocked") return "Couldn’t check sets. Please try again.";
  if (/due to overuse/i.test(error || ""))
    return "The source has limited this connection due to overuse. Restore access before retrying.";
  return "The source requires verification. Restore access, then retry.";
}
export function readableMessage(value?: string | null, progress = false) {
  const message = (value || "").replace(
    /^[A-Za-z]+(?:Error|Unavailable):\s*/,
    "",
  );
  if (/Unknown run kind/.test(message))
    return "This action is not available on the server yet. Refresh the app and try again.";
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
const shortErrors: Record<string, string> = {
  "Another task is running. Wait for it to finish, then try again.":
    "Another task is running.",
  "Could not connect to your library. Allow cookies, then try again.":
    "Can’t connect. Allow cookies and reload.",
  "Could not check this task. It may still be running. Check again before starting another.":
    "Progress unavailable. The task may still be running.",
  "Could not restore task progress. Check Settings → Activity.":
    "Can’t restore progress. Check Activity.",
  "Playback stopped. Press Play to reconnect or open the provider link.":
    "Playback stopped.",
  "The listening service is temporarily unavailable.":
    "Listening service unavailable.",
  "This track is temporarily unavailable.": "Track unavailable.",
  "Your review was not saved. Please try again.": "Review not saved.",
  "Could not confirm your review. Reload to check the saved verdict before trying again.":
    "Review status unknown. Reload to check.",
  "Failed to fetch": "Connection failed.",
};

export function conciseErrorMessage(
  value: string,
  context = "Something went wrong",
) {
  const message = readableMessage(value).trim();
  if (
    message ===
    "The request could not be completed. Try again or check Settings → Activity."
  )
    return context === "Something went wrong"
      ? "Request failed."
      : `${context.replace(/[.!?]$/, "")}.`;
  return shortErrors[message] || message || "Request failed.";
}

export function connectionToastMessage(
  label: string,
  status: string,
  detail = "",
  canSignIn = false,
) {
  if (status === "done") return `${label} connected.`;
  if (/rate.?limit|too many requests|\b429\b/i.test(detail))
    return `${label} is busy. Try again shortly.`;
  if (
    /network|offline|time.?out|timed out|unavailable|failed to fetch/i.test(
      detail,
    )
  )
    return `Couldn’t reach ${label}. Try again shortly.`;
  if (
    canSignIn &&
    /sign.?in|log.?in|password|credential|session|token|expired|rejected|denied|authoris|authoriz/i.test(
      detail,
    )
  )
    return `Sign in to ${label} again.`;
  return `Couldn’t connect to ${label}. Check its settings.`;
}

export function runToastMessage(run: Run) {
  if (run.result?.cancelled)
    return run.kind === "downloads-add"
      ? "Download cancelled."
      : "Sign-in cancelled.";
  const remaining = run.result?.queue?.assessment?.refresh?.failed;
  if (run.status === "done" && remaining)
    return `${runLabel(run.kind)} complete · ${remaining} assessment${remaining === 1 ? "" : "s"} pending.`;
  if (run.status === "done") return `${runLabel(run.kind)} complete.`;
  const error = run.result?.error || run.error;
  const pending = error?.match(
    /^(\d+) track assessments could not be refreshed\./,
  );
  if (pending)
    return `${pending[1]} assessment${Number(pending[1]) === 1 ? "" : "s"} pending.`;
  return conciseErrorMessage(error || `${runFailureTitle(run)}.`);
}

export function runOutcome(run: Run) {
  if (run.result?.cancelled)
    return run.kind === "downloads-add"
      ? "Download cancelled."
      : "Sign-in cancelled.";
  const name = run.params?.prepare_only ? "Suggestions" : runLabel(run.kind);
  const assessment = run.result?.queue?.assessment;
  const error = readableMessage(run.result?.error || run.error);
  const detail = error ? ` ${error}` : "";
  if (run.status === "running") return `${name} is running…`;
  if (run.status === "done")
    return `${name} complete.${assessmentWait(assessment)}${run.result?.ranking_skipped ? ` ${run.result.ranking_skipped}` : ""}`;
  if (run.result?.status === "partial") return `${name} incomplete.${detail}`;
  if (run.kind === "assessments-retry") return `${name} incomplete.${detail}`;
  if (run.status === "blocked") return `${name} needs attention.${detail}`;
  return `${name} failed.${detail}`;
}
function lookupFailures(count: number) {
  return `${count} lookup${count === 1 ? "" : "s"} failed.`;
}
function recommendationSummary(queue: Partial<Queue>) {
  const total = queue.total ?? queue.items?.length;
  return total === undefined ? "" : `${total} current recommendations updated.`;
}
export function runSummary(run: Run, details = true) {
  if (run.result?.cancelled)
    return run.kind === "downloads-add"
      ? "Download cancelled."
      : "Sign-in cancelled.";
  if (run.kind === "integrations-check") return run.result?.message || "";
  const result = run.result;
  const assessment = result?.queue?.assessment;
  const parts: string[] = [];
  if (result?.queue) parts.push(recommendationSummary(result.queue));
  if (details && assessment?.withheld)
    parts.push(
      `${assessment.withheld} tracks are hidden pending complete taste assessments.`,
    );
  if (details && result?.enrichment?.failed)
    parts.push(lookupFailures(result.enrichment.failed));
  return parts.filter(Boolean).join(" ");
}

function assessmentWait(assessment?: Assessment) {
  if (assessment?.deferred)
    return ` ${assessment.deferred} tracks await a future refresh.`;
  if (assessment?.withheld)
    return ` ${assessment.withheld} ${assessment.withheld === 1 ? "track awaits" : "tracks await"} assessment and can be retried separately.`;
  return "";
}
