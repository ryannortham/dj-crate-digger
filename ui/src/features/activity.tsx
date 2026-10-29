import { Skeleton } from "@/components/ui/skeleton";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, CircleAlert, Image, LoaderCircle } from "lucide-react";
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
import { Failure, Loading } from "@/components/shared";
import { api } from "@/lib/api";
import {
  dateLabel,
  readableMessage,
  runLabel,
  runOutcome,
  runSummary,
} from "@/lib/format";
import type { Run } from "@/lib/types";
import { RunTrace, duration } from "./run-trace";
import { useRuns } from "./runs";

function clockTime(value?: string) {
  const date = new Date(value || "");
  return Number.isNaN(date.getTime())
    ? "Time unknown"
    : date.toLocaleTimeString("en-GB", {
        hour: "2-digit",
        minute: "2-digit",
      });
}

function EventLog({ run }: { run: Run }) {
  return (
    <ol className="run-stage-activity" aria-label="Saved events">
      {run.events?.map((event, i) => (
        <li key={event.sequence ?? i}>
          <span
            className="run-activity-time"
            title="Time since the task started"
          >
            {event.elapsed !== undefined
              ? `+${duration(event.elapsed)}`
              : clockTime(event.recorded_at)}
          </span>
          <span>{readableMessage(event.line, true)}</span>
        </li>
      ))}
    </ol>
  );
}

function SavedProgress({ run }: { run: Run }) {
  const [logOpen, setLogOpen] = useState(false);
  const stages = !!run.progress?.stages.length;
  return (
    <>
      {run.events_truncated && <p>Only recent event details are available.</p>}
      {stages && <RunTrace run={run} />}
      {run.events?.length ? (
        stages ? (
          <TraceCollapsible
            open={logOpen}
            onOpenChange={setLogOpen}
            className="activity-event-log"
          >
            <TraceCollapsibleTrigger>
              <TraceLine>
                <TraceTitle>Event log</TraceTitle>
              </TraceLine>
            </TraceCollapsibleTrigger>
            <TraceCollapsibleContent>
              <EventLog run={run} />
            </TraceCollapsibleContent>
          </TraceCollapsible>
        ) : (
          <EventLog run={run} />
        )
      ) : (
        !stages && <p>No saved progress is available for this task.</p>
      )}
    </>
  );
}

function RunRow({ run }: { run: Run }) {
  const [open, setOpen] = useState(false);
  const { run: live } = useRuns();
  const detail = useQuery({
    queryKey: ["run", run.id],
    queryFn: () => api<Run>(`/api/runs/${run.id}`),
    enabled: open,
  });
  const saved = live?.id === run.id ? live : detail.data;
  const current = saved || run;
  const problem = current.status === "failed" || current.status === "blocked";
  const warning = !!current.result?.enrichment?.failed;
  const running = current.status === "running";
  function statusIcon() {
    const Icon = running
      ? LoaderCircle
      : problem || warning
        ? CircleAlert
        : Check;
    return { Icon };
  }
  const { Icon } = statusIcon();
  const status = activityStatus(current, problem, warning, running);
  const renderSavedProgress = () => (
    <TraceCollapsibleContent className="saved-progress">
      {detail.error && !saved ? (
        <Failure error={detail.error} retry={() => void detail.refetch()} />
      ) : !saved ? (
        <Loading text="Loading saved progress…">
          <Trace>
            {[0, 1, 2].map((row) => (
              <TraceLine key={row} className="min-h-9">
                <TraceIcon>
                  <Skeleton className="size-4 rounded-full" />
                </TraceIcon>
                <TraceTitle>
                  <Skeleton className="h-4 w-32 max-w-full" />
                </TraceTitle>
              </TraceLine>
            ))}
          </Trace>
        </Loading>
      ) : (
        <SavedProgress run={saved} />
      )}
    </TraceCollapsibleContent>
  );
  return (
    <article
      className="activity-row"
      data-status={current.status}
      data-run-id={run.id}
    >
      <TraceCollapsible open={open} onOpenChange={setOpen}>
        <TraceCollapsibleTrigger
          aria-label={`Details for ${runLabel(run.kind)}`}
          aria-describedby={`activity-status-${run.id} activity-time-${run.id}`}
        >
          <TraceLine
            status={
              running ? "running" : problem || warning ? "error" : undefined
            }
          >
            <TraceIcon>
              <Icon
                className={running ? "motion-safe:animate-spin" : undefined}
              />
            </TraceIcon>
            <TraceTitle>{runLabel(run.kind)}</TraceTitle>
            <TraceDescription id={`activity-status-${run.id}`}>
              {status}
            </TraceDescription>
            <time
              id={`activity-time-${run.id}`}
              dateTime={run.started_at}
              title={
                run.started_at
                  ? new Date(run.started_at).toLocaleString("en-GB")
                  : undefined
              }
            >
              {clockTime(run.started_at)}
            </time>
          </TraceLine>
        </TraceCollapsibleTrigger>
        {(problem ||
          current.result?.ranking_skipped ||
          current.result?.crate_skipped) && (
          <p className="activity-summary">{runOutcome(current)}</p>
        )}
        {runSummary(current) && (
          <p className="activity-summary">{runSummary(current)}</p>
        )}
        {renderSavedProgress()}
      </TraceCollapsible>
    </article>
  );
}

function ArtworkGroup({ runs }: { runs: Run[] }) {
  const [open, setOpen] = useState(false);
  return (
    <TraceCollapsible
      className="activity-artwork"
      open={open}
      onOpenChange={setOpen}
    >
      <TraceCollapsibleTrigger>
        <TraceLine>
          <TraceIcon>
            <Image />
          </TraceIcon>
          <TraceTitle>Artwork updates</TraceTitle>
          <TraceDescription>
            {runs.length} {runs.length === 1 ? "task" : "tasks"}
          </TraceDescription>
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <p className="activity-background-note">
          Loaded automatically while browsing.
        </p>
        <Trace aria-label="Artwork tasks">
          {runs.map((run) => (
            <RunRow key={run.id} run={run} />
          ))}
        </Trace>
      </TraceCollapsibleContent>
    </TraceCollapsible>
  );
}

export function Activity() {
  const { busy, resume, run: live } = useRuns();
  const runs = useQuery({
    queryKey: ["runs"],
    queryFn: () => api<Run[]>("/api/runs"),
    staleTime: 0,
  });
  useEffect(() => {
    const active = runs.data?.find(
      (run) => run.status === "running" && run.kind !== "digs-prepare",
    );
    if (active && !busy) void resume(active);
  }, [runs.data, busy, resume]);
  const days = new Map<string, { tasks: Run[]; artwork: Run[] }>();
  for (const item of runs.data || []) {
    const run = live?.id === item.id ? live : item;
    const day = dateLabel(run.started_at);
    if (!days.has(day)) days.set(day, { tasks: [], artwork: [] });
    const quiet =
      run.kind === "artwork-enrich" &&
      run.status === "done" &&
      !run.result?.enrichment?.failed;
    days.get(day)![quiet ? "artwork" : "tasks"].push(run);
  }
  return (
    <section className="activity-history space-y-5">
      <h2>Recent activity</h2>
      {runs.isPending ? (
        <Loading text="Loading activity…">
          <section className="activity-day">
            <h3>
              <Skeleton className="h-4 w-24" />
            </h3>
            <Trace>
              {[0, 1, 2].map((row) => (
                <TraceLine key={row} className="min-h-11">
                  <TraceIcon>
                    <Skeleton className="size-4 rounded-full" />
                  </TraceIcon>
                  <TraceTitle>
                    <Skeleton className="h-4 w-32 max-w-full" />
                  </TraceTitle>
                  <TraceDescription>
                    <Skeleton className="h-3 w-12 max-w-full" />
                  </TraceDescription>
                  <Skeleton className="h-3 w-10" />
                </TraceLine>
              ))}
            </Trace>
          </section>
        </Loading>
      ) : runs.error ? (
        <Failure error={runs.error} retry={() => void runs.refetch()} />
      ) : days.size ? (
        [...days].map(([day, group]) => (
          <section key={day} className="activity-day" aria-label={day}>
            <h3>{day}</h3>
            <Trace aria-label={`Activity on ${day}`}>
              {group.tasks.map((run) => (
                <RunRow key={run.id} run={run} />
              ))}
              {!!group.artwork.length && <ArtworkGroup runs={group.artwork} />}
            </Trace>
          </section>
        ))
      ) : (
        <p className="text-muted-foreground">No activity yet.</p>
      )}
    </section>
  );
}

function activityStatus(
  current: Run,
  problem: boolean,
  warning: boolean,
  running: boolean,
) {
  return running
    ? "Running"
    : current.status === "blocked"
      ? "Needs attention"
      : problem
        ? current.result?.status === "partial" ||
          current.kind === "assessments-retry"
          ? "Incomplete"
          : "Failed"
        : warning
          ? "Completed with issues"
          : "Complete";
}
