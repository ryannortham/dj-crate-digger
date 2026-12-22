import { ErrorDetails } from "@/components/error-details";
import { GenreTag } from "@/components/genre-tag";
import { Hint } from "@/components/ui/tooltip";
import { useEffect, useState } from "react";
import { Check, Circle, CircleAlert, LoaderCircle, Minus } from "lucide-react";
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace";
import { lookupFailures } from "@/lib/format";
import type { ProviderReport, Run, RunStage } from "@/lib/types";

const titles: Record<string, [string, string]> = {
  "acquisition:download": ["Downloading", "Downloaded"],
  "acquisition:verify_download": ["Checking audio", "Checked audio"],
  "acquisition:import": ["Importing and tagging", "Imported and tagged"],
  "acquisition:verify_import": [
    "Checking library file",
    "Checked library file",
  ],
  collection: ["Importing collection", "Imported collection"],
  import: ["Importing sets", "Imported sets"],
  discovery: ["Importing sets", "Imported sets"],
  recommendations: ["Updating recommendations", "Updated recommendations"],
  genres: ["Categorising track genres", "Categorised track genres"],
  enrichment: [
    "Updating track links and artwork",
    "Updated track links and artwork",
  ],
};

export function traceStages(run: Run): RunStage[] {
  const stages: RunStage[] = [];
  const providers = run.result?.enrichment?.providers;
  for (const original of run.progress?.stages || []) {
    if (
      original.id === "enrichment" &&
      providers &&
      Object.keys(providers).length
    ) {
      for (const [provider, result] of Object.entries(providers)) {
        stages.push(providerStage(original, provider, result));
      }
      continue;
    }
    const parts = original.id.split(":");
    if (parts[0] !== "enrichment" || parts.length !== 3) {
      stages.push(original);
      continue;
    }
    // Earlier runs stored separate listening and artwork stages per provider.
    const id = parts.slice(0, 2).join(":");
    const label = original.name
      .replace(/^Check /, "")
      .replace(/ (listening links|artwork)$/, "");
    const previous = stages.find((stage) => stage.id === id);
    const result = providers?.[parts[1]];
    const merged = legacyProviderStage(original, previous, result, id, label);
    if (previous) stages[stages.indexOf(previous)] = merged;
    else stages.push(merged);
  }
  return stages;
}

export function duration(seconds: number) {
  const value = Math.max(0, Math.floor(seconds));
  return value < 60 ? `${value}s` : `${Math.floor(value / 60)}m ${value % 60}s`;
}

function stageDuration(stage: RunStage) {
  const { started_elapsed: start, finished_elapsed: end } = stage;
  if (start === undefined || end === undefined || end < start) return;
  if (Number.isFinite(end - start)) return end - start;
}

function elapsedLabel(run: Run, seconds: number, stages: RunStage[]) {
  const elapsed = duration(seconds);
  if (run.kind !== "downloads-add")
    return (
      <>
        {run.status === "running" ? "Elapsed" : "Duration"}:{" "}
        <span className="fact-value">{elapsed}</span>
      </>
    );

  // A retry can overwrite some stage timestamps and reuse others. The
  // difference from the job lifetime cannot be attributed to waiting alone.
  const attempts = run.result?.download?.attempts;
  const retry = attempts && attempts > 1 ? ` and ${attempts} attempts` : "";
  const total = `${elapsed} total including queue time${retry}.`;
  const timings = stages.map(stageDuration);
  if (!timings.length || !timings.every((value) => value !== undefined))
    return total;
  const recorded = timings.reduce((sum, value) => sum + value, 0);
  return recorded < seconds
    ? `${total} ${duration(recorded)} in recorded stages.`
    : total;
}

function title(stage: RunStage) {
  if (stage.status === "failed") {
    const actions: Record<string, string> = {
      "acquisition:download": "download",
      "acquisition:verify_download": "check audio",
      "acquisition:import": "import and tag",
      "acquisition:verify_import": "check library file",
    };
    return `Failed to ${actions[stage.id] ?? stage.name.toLowerCase()}`;
  }
  if (stage.status === "blocked") return `${stage.name}: needs attention`;
  if (stage.status === "skipped") return `${stage.name}: skipped`;
  if (stage.id.startsWith("enrichment:"))
    return stage.name.replace(
      /^Update /,
      stage.status === "done" ? "Updated " : "Updating ",
    );
  return titles[stage.id]?.[stage.status === "done" ? 1 : 0] || stage.name;
}

function countLine(
  value: number | undefined,
  noun: string,
  action: string,
  fallback = false,
) {
  if (value === undefined && !fallback) return "";
  const count = value ?? 0;
  return `${count.toLocaleString("en-GB")} ${noun}${count === 1 ? "" : "s"} ${action}`;
}

function genreSummary(stage: RunStage) {
  if (stage.assigned === undefined) return [];
  return [
    `Genres: ${stage.assigned.toLocaleString("en-GB")} assigned${stage.withheld === undefined ? "" : ` · ${stage.withheld.toLocaleString("en-GB")} left blank`}${stage.pending ? ` · ${stage.pending.toLocaleString("en-GB")} pending` : ""}`,
  ];
}

function summary(stage: RunStage, diagnostics = false): string[] {
  if (stage.status === "pending") return [];
  if (stage.id === "collection")
    return [countLine(stage.tracks, "track", "owned", !diagnostics)].filter(
      Boolean,
    );
  if (stage.id === "import" || stage.id === "discovery")
    return [
      countLine(
        stage.sets,
        "set",
        diagnostics && stage.id === "import" ? "imported" : "searched",
        !diagnostics,
      ),
      countLine(stage.tracks, "track", "imported", !diagnostics),
    ].filter(Boolean);
  if (stage.id === "recommendations")
    return [
      countLine(stage.tracks, "recommendation", "available", !diagnostics),
      stage.refresh && stage.status !== "running"
        ? `${stage.refresh.refreshed.toLocaleString("en-GB")} assessments refreshed · ${stage.refresh.failed.toLocaleString("en-GB")} pending`
        : "",
    ].filter(Boolean);
  if (stage.id === "genres") return genreSummary(stage);
  if (stage.id.startsWith("enrichment:"))
    return [
      countLine(stage.track_links, "track link", "found"),
      countLine(stage.track_images, "track image", "found"),
      countLine(stage.artist_images, "artist image", "found"),
    ].filter(Boolean);
  return [];
}

function warning(stage: RunStage, diagnostics: boolean) {
  // Keep the full warning in Logs, including any counts after the failure.
  if (diagnostics)
    return stage.warning?.replace(/^1 lookups failed\b/, "1 lookup failed");
  const failures = stage.warning?.match(/([\d,]+) lookups? failed/);
  if (failures) {
    const count = Number(failures[1].replaceAll(",", ""));
    return count
      ? `${count.toLocaleString("en-GB")} lookup${count === 1 ? "" : "s"} failed.`
      : "";
  }
  return /retained|deferred|refresh budget/i.test(stage.warning || "")
    ? ""
    : stage.warning;
}

function fallbackDetail(stage: RunStage, hasReport: boolean) {
  if (stage.status === "pending") return "Waiting for the earlier stages.";
  if (stage.status === "skipped") return "This stage did not run.";
  if (stage.genre)
    return (
      <>
        <span className="text-muted-foreground">Genre:</span>{" "}
        <GenreTag className="align-middle">{stage.genre}</GenreTag>.{" "}
        {stage.detail}
      </>
    );
  if (stage.id === "collection" && stage.tracks !== undefined)
    return `Refreshed ownership for ${stage.tracks.toLocaleString("en-GB")} tracks from your enabled collections.`;
  if (stage.id === "import" && stage.sets !== undefined)
    return `Imported ${stage.sets.toLocaleString("en-GB")} selected sets containing ${(stage.tracks || 0).toLocaleString("en-GB")} track entries from the prepared cache.`;
  if (stage.id === "recommendations" && stage.total !== undefined)
    return `Checked ${(stage.done || 0).toLocaleString("en-GB")} of ${stage.total.toLocaleString("en-GB")} ${stage.scope === "reviews" ? "reviewed" : "candidate"} tracks against your taste.`;
  if (stage.id === "recommendations" && stage.scope)
    return stage.scope === "reviews"
      ? "Using your reviewed tracks."
      : "Checking tracks against your taste.";
  if (hasReport) return stage.detail;
  return (
    stage.detail ||
    (stage.status === "running"
      ? "In progress…"
      : "No item details were recorded for this stage.")
  );
}

function CountFacts({
  counts,
  title,
}: {
  counts: [string, number | undefined][];
  title?: string;
}) {
  const rows = counts
    .map(([label, value]) =>
      typeof value === "number" ? (
        <div key={label}>
          <dt>
            {label}
            {!title && ":"}
          </dt>
          <dd>{value.toLocaleString("en-GB")}</dd>
        </div>
      ) : null,
    )
    .filter(Boolean);
  if (!title)
    return rows.length ? <dl className="fact-rows mb-3">{rows}</dl> : null;
  return (
    <>
      <p className="mb-1 font-medium text-foreground">{title}</p>
      {rows.length ? (
        <dl className="provider-counts" aria-label={title}>
          {rows}
        </dl>
      ) : (
        <p>No counts recorded</p>
      )}
    </>
  );
}

function ProviderDetails({ provider }: { provider: ProviderReport }) {
  return (
    <div className="space-y-3">
      {provider.used === undefined && <p>Request usage not recorded</p>}
      <CountFacts
        counts={[
          ["Requests used", provider.used],
          ["Budget", provider.budget],
        ]}
      />
      {(
        [
          ["Listening links", provider.tracks],
          ["Covers", provider.covers],
          ["Artist photos", provider.people],
          ["Biographies", provider.biographies],
          ["Genres", provider.genres],
        ] as const
      ).map(
        ([label, report]) =>
          report && (
            <div key={label}>
              <CountFacts
                title={label}
                counts={[
                  ["Checked", report.checked],
                  ["Matched", report.matched],
                  ["Missed", report.missed],
                  ["Failed", report.failed],
                  ["Deferred", report.deferred],
                  ["Skipped", report.skipped],
                ]}
              />
              {report.outcomes
                ?.filter(
                  (outcome) => outcome.error || outcome.outcome === "deferred",
                )
                .map((outcome) => (
                  <div key={outcome.track_id} className="my-2 wrap-anywhere">
                    <p>
                      Track #{outcome.track_id} · {outcome.outcome}
                      {outcome.preserved_link
                        ? " · existing link preserved"
                        : ""}
                    </p>
                    {outcome.error && (
                      <pre className="whitespace-pre-wrap">{outcome.error}</pre>
                    )}
                  </div>
                ))}
            </div>
          ),
      )}
      {provider.error && <ErrorDetails compact>{provider.error}</ErrorDetails>}
    </div>
  );
}

function AssessmentDetails({ stage }: { stage: RunStage }) {
  return (
    <CountFacts
      counts={[
        ["New tracks selected", stage.refresh?.new],
        ["Existing tracks selected", stage.refresh?.existing],
        ["Assessments refreshed", stage.refresh?.refreshed],
        ["Assessment requests", stage.refresh?.requested],
        ["Refresh failures", stage.refresh?.failed],
        ["Retained assessments", stage.retained],
        ["Withheld tracks", stage.withheld],
        ["Deferred tracks", stage.deferred],
      ]}
    />
  );
}

function StageRow({
  stage,
  diagnostics,
  provider,
}: {
  stage: RunStage;
  diagnostics: boolean;
  provider?: ProviderReport;
}) {
  const [open, setOpen] = useState<boolean>();
  const running = stage.status === "running";
  const problem = stage.status === "failed" || stage.status === "blocked";
  const Icon = running
    ? LoaderCircle
    : problem
      ? CircleAlert
      : stage.status === "done"
        ? Check
        : stage.status === "skipped"
          ? Minus
          : Circle;
  const seconds = stageDuration(stage);
  const note = warning(stage, diagnostics);
  const hasReport = diagnostics && (!!provider || !!stage.refresh);
  const detail =
    stage.activity?.length ||
    (stage.id === "genres" && stage.assigned !== undefined)
      ? null
      : fallbackDetail(stage, hasReport);
  const renderStageActivity = () => (
    <TraceCollapsibleContent>
      {diagnostics && stage.id === "recommendations" && (
        <AssessmentDetails stage={stage} />
      )}
      {diagnostics && provider && <ProviderDetails provider={provider} />}
      {stage.id === "genres" && (
        <CountFacts
          counts={[
            ["Resolved locally", stage.resolved_locally],
            ["Reused model answers", stage.model_cached],
            ["Fresh model answers", stage.model_fresh],
            ["Below confidence cutoff", stage.withheld],
            ["Failures", stage.model_failed || undefined],
          ]}
        />
      )}
      {stage.activity?.length ? (
        <>
          {(stage.activity_count || 0) > stage.activity.length && (
            <p className="run-stage-note">
              Latest {stage.activity.length} of{" "}
              {stage.activity_count!.toLocaleString("en-GB")} updates
            </p>
          )}
          <ol
            className="run-stage-activity"
            aria-label={`${stage.name} activity`}
          >
            {stage.activity
              .filter(
                (entry) =>
                  diagnostics ||
                  !["artwork_enriched", "stage_progress"].includes(entry.event),
              )
              .map((entry) => (
                <li key={entry.sequence}>
                  <Hint content="Time since the task started">
                    <span className="run-activity-time">
                      +{duration(entry.elapsed)}
                    </span>
                  </Hint>
                  <span>{entry.detail}</span>
                </li>
              ))}
          </ol>
        </>
      ) : detail ? (
        <p className="wrap-anywhere">{detail}</p>
      ) : null}
      {stage.error &&
        stage.error !== (diagnostics ? provider?.error : undefined) && (
          <ErrorDetails compact>{stage.error}</ErrorDetails>
        )}
    </TraceCollapsibleContent>
  );
  return (
    <TraceCollapsible
      open={open ?? problem}
      onOpenChange={setOpen}
      data-stage={stage.id}
      data-stage-status={stage.status}
    >
      <TraceCollapsibleTrigger>
        <TraceLine
          status={
            running
              ? "running"
              : problem
                ? "error"
                : stage.status === "pending" || stage.status === "skipped"
                  ? "pending"
                  : undefined
          }
        >
          <TraceIcon>
            <Icon
              className={running ? "motion-safe:animate-spin" : undefined}
            />
          </TraceIcon>
          <TraceTitle>{title(stage)}</TraceTitle>
          {seconds !== undefined && (
            <TraceDescription>{duration(seconds)}</TraceDescription>
          )}
        </TraceLine>
      </TraceCollapsibleTrigger>
      {summary(stage, diagnostics).map((line) => (
        <p key={line} className="run-stage-summary">
          {line}
        </p>
      ))}
      {renderStageActivity()}
      {note && <p className="run-stage-note">{note}</p>}
    </TraceCollapsible>
  );
}

export function RunTrace({
  run,
  diagnostics = false,
}: {
  run: Run;
  diagnostics?: boolean;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (run.status !== "running") return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [run.status]);
  const start = Date.parse(run.started_at || "");
  const end =
    run.status === "running" ? now : Date.parse(run.finished_at || "");
  const stages = traceStages(run);
  const active = stages.filter((stage) => stage.status === "running");
  return (
    <div className="run-trace">
      {Number.isFinite(start) && Number.isFinite(end) && (
        <p className="run-elapsed">
          {elapsedLabel(run, (end - start) / 1000, stages)}
        </p>
      )}
      <Trace
        aria-label={
          run.kind === "downloads-add" ? "Download stages" : "Dig stages"
        }
      >
        {stages.map((stage) => (
          <StageRow
            key={stage.id}
            stage={stage}
            diagnostics={diagnostics}
            provider={
              run.result?.enrichment?.providers?.[stage.id.split(":")[1]]
            }
          />
        ))}
      </Trace>
      {diagnostics &&
        stages.filter((stage) => stage.id.startsWith("enrichment:")).length >
          1 && (
          <p className="run-stage-note">
            Provider stages can run concurrently; their durations overlap.
          </p>
        )}
      {!!active?.length && (
        <p role="status" className="sr-only">
          {active
            .map((stage) => `${title(stage)}. ${summary(stage).join(". ")}`)
            .join(" ")}
        </p>
      )}
    </div>
  );
}

type Enrichment = NonNullable<NonNullable<Run["result"]>["enrichment"]>;
type ProviderResult = NonNullable<Enrichment["providers"]>[string];
function providerStage(
  original: RunStage,
  provider: string,
  result: ProviderResult,
): RunStage {
  const failed = [
    result.tracks,
    result.covers,
    result.people,
    result.biographies,
  ].reduce((total, section) => total + (section?.failed || 0), 0);
  return {
    id: `enrichment:${provider}`,
    name: `Update track links and artwork - ${result.tracks?.label || provider}`,
    status: original.status,
    track_links: result.track_links ?? result.tracks?.matched,
    track_images: result.track_images,
    artist_images: result.artist_images ?? result.people?.matched,
    error: result.error,
    warning: failed ? lookupFailures(failed) : "",
  };
}

function legacyProviderStage(
  original: RunStage,
  previous: RunStage | undefined,
  result: ProviderResult | undefined,
  id: string,
  label: string,
): RunStage {
  const merged: RunStage = {
    ...original,
    id,
    name: `Update track links and artwork - ${label}`,
    track_links: result?.track_links ?? result?.tracks?.matched,
    track_images: result?.track_images,
    artist_images: result?.artist_images ?? result?.people?.matched,
  };
  if (previous) {
    const states = [previous.status, original.status];
    merged.status = states.includes("failed")
      ? "failed"
      : states.includes("blocked")
        ? "blocked"
        : states.includes("running")
          ? "running"
          : original.status;
    merged.started_elapsed = previous.started_elapsed;
    merged.error ||= previous.error;
    merged.activity = [
      ...(previous.activity || []),
      ...(original.activity || []),
    ];
  }
  return merged;
}
