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
import type { Run, RunStage } from "@/lib/types";
import { readableMessage } from "@/lib/format";

const titles: Record<string, [string, string]> = {
  collection: ["Updating your collection", "Updated your collection"],
  import: ["Importing selected sets", "Imported selected sets"],
  discovery: ["Finding tracklists", "Found tracklists"],
  recommendations: ["Updating recommendations", "Updated recommendations"],
  enrichment: [
    "Finding listening links and artwork",
    "Checked listening links and artwork",
  ],
};

export function duration(seconds: number) {
  const value = Math.max(0, Math.floor(seconds));
  return value < 60 ? `${value}s` : `${Math.floor(value / 60)}m ${value % 60}s`;
}

function title(stage: RunStage) {
  if (stage.status === "failed") return `Failed to ${stage.name.toLowerCase()}`;
  if (stage.status === "blocked") return `${stage.name}: needs attention`;
  if (stage.status === "skipped") return `${stage.name}: skipped`;
  return titles[stage.id]?.[stage.status === "done" ? 1 : 0] &&
    stage.status !== "pending"
    ? titles[stage.id][stage.status === "done" ? 1 : 0]
    : stage.name;
}

function summary(stage: RunStage) {
  const count = (value: number) => value.toLocaleString("en-GB");
  if (stage.status === "pending") return "";
  if (stage.id === "collection" && stage.tracks !== undefined)
    return `${count(stage.tracks)} owned tracks`;
  if (stage.sets !== undefined)
    return `${count(stage.sets)} sets · ${count(stage.tracks || 0)} track entries`;
  if (
    stage.id === "recommendations" &&
    stage.status === "done" &&
    stage.tracks !== undefined
  )
    return `${count(stage.tracks)} current recommendations`;
  if (stage.status === "running" && stage.total !== undefined)
    return `${count(stage.done || 0)} of ${count(stage.total)} ${stage.unit || "items"} checked`;
  return "";
}

function fallbackDetail(stage: RunStage) {
  if (stage.status === "pending") return "Waiting for the earlier stages.";
  if (stage.status === "skipped") return "This stage did not run.";
  if (stage.id === "collection" && stage.tracks !== undefined)
    return `Refreshed ownership for ${stage.tracks.toLocaleString("en-GB")} tracks from your enabled collections.`;
  if (stage.id === "import" && stage.sets !== undefined)
    return `Imported ${stage.sets.toLocaleString("en-GB")} selected sets containing ${(stage.tracks || 0).toLocaleString("en-GB")} track entries from the prepared cache.`;
  if (stage.id === "recommendations" && stage.total !== undefined)
    return `Checked ${(stage.done || 0).toLocaleString("en-GB")} of ${stage.total.toLocaleString("en-GB")} ${stage.scope === "reviews" ? "reviewed" : "candidate"} tracks against your taste.`;
  return (
    stage.detail ||
    (stage.status === "running"
      ? "In progress…"
      : "No item details were recorded for this stage.")
  );
}

function StageRow({ stage }: { stage: RunStage }) {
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
  const seconds =
    stage.finished_elapsed !== undefined && stage.started_elapsed !== undefined
      ? stage.finished_elapsed - stage.started_elapsed
      : undefined;
  return (
    <TraceCollapsible
      open={open ?? (running || problem)}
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
      {summary(stage) && <p className="run-stage-summary">{summary(stage)}</p>}
      <TraceCollapsibleContent>
        {stage.refresh && stage.refresh.new !== undefined && (
          <p>
            {stage.refresh.new.toLocaleString("en-GB")} new tracks ·{" "}
            {stage.refresh.existing?.toLocaleString("en-GB")} existing tracks
            selected for refresh.
            {stage.refresh.refreshed !== undefined
              ? ` ${stage.refresh.refreshed.toLocaleString("en-GB")} assessed successfully.`
              : ""}
          </p>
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
              {stage.activity.map((entry) => (
                <li key={entry.sequence}>
                  <span
                    className="run-activity-time"
                    title="Time since the dig started"
                  >
                    +{duration(entry.elapsed)}
                  </span>
                  <span>{entry.detail}</span>
                </li>
              ))}
            </ol>
          </>
        ) : (
          <p>{fallbackDetail(stage)}</p>
        )}
        {stage.scope &&
          !stage.activity?.length &&
          stage.total === undefined &&
          stage.status === "running" &&
          stage.id === "recommendations" && (
            <p>
              {stage.scope === "reviews"
                ? "Using your reviewed tracks."
                : "Checking tracks against your taste."}
            </p>
          )}
        {stage.error && (
          <p className="text-destructive">{readableMessage(stage.error)}</p>
        )}
      </TraceCollapsibleContent>
      {!!stage.withheld && (
        <p className="run-stage-note">
          {stage.deferred
            ? `${stage.withheld.toLocaleString("en-GB")} tracks have no usable assessment; ${stage.deferred.toLocaleString("en-GB")} are outside this dig’s refresh budget.`
            : `${stage.withheld.toLocaleString("en-GB")} tracks await complete assessments.`}
        </p>
      )}
      {stage.warning && <p className="run-stage-note">{stage.warning}</p>}
    </TraceCollapsible>
  );
}

export function RunTrace({ run }: { run: Run }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (run.status !== "running") return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [run.status]);
  const start = Date.parse(run.started_at || "");
  const end =
    run.status === "running" ? now : Date.parse(run.finished_at || "");
  const active = run.progress?.stages.find(
    (stage) => stage.status === "running",
  );
  return (
    <div className="run-trace">
      {Number.isFinite(start) && Number.isFinite(end) && (
        <p className="run-elapsed">
          {run.status === "running" ? "Elapsed" : "Duration"}{" "}
          {duration((end - start) / 1000)}
        </p>
      )}
      <Trace aria-label="Dig stages">
        {run.progress?.stages.map((stage) => (
          <StageRow key={stage.id} stage={stage} />
        ))}
      </Trace>
      {active && (
        <p role="status" className="sr-only">
          {title(active)}. {summary(active)}
        </p>
      )}
    </div>
  );
}
