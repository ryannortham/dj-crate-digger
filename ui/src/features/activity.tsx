import { MobilePanel } from "@/components/screen";
import { LoadingTransition } from "@/components/loading-transition";
import { MobileRowContent } from "@/components/mobile-list-row";
import { useMobile } from "@/hooks/use-mobile";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { EmptyState, RetryState } from "@/components/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import {
  ActivityFilters,
  useActivityFilters,
  operationKinds,
} from "./activity-filters";
import { useFilterWorkflow } from "@/hooks/use-filter-workflow";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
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
import { isBackgroundRun } from "@/lib/runs";
import {
  dateLabel,
  readableMessage,
  runTitle,
  runOutcome,
  runSummary,
} from "@/lib/format";
import type { Run } from "@/lib/types";
import { RunTrace, duration } from "./run-trace";
import { downloadRun } from "./downloads-state";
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
          <Hint content="Time since the task started">
            <span className="run-activity-time">
              {event.elapsed !== undefined
                ? `+${duration(event.elapsed)}`
                : clockTime(event.recorded_at)}
            </span>
          </Hint>
          <span>{event.line}</span>
        </li>
      ))}
    </ol>
  );
}

function DiagnosticSection({
  title,
  value,
}: {
  title: string;
  value: unknown;
}) {
  return (
    <TraceCollapsible>
      <TraceCollapsibleTrigger>
        <TraceLine>
          <TraceTitle>{title}</TraceTitle>
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <pre className="error-details-log">
          {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
        </pre>
      </TraceCollapsibleContent>
    </TraceCollapsible>
  );
}

function SavedProgress({ run: saved }: { run: Run }) {
  const run = saved.result?.download
    ? { ...saved, progress: downloadRun(saved.result.download).progress }
    : saved;
  const [logOpen, setLogOpen] = useState(false);
  const stages = !!run.progress?.stages.length;
  return (
    <>
      <dl className="mb-3 space-y-1">
        <div>
          <dt className="inline">Run: </dt>
          <dd className="inline">
            #{run.id} · {run.kind}
          </dd>
        </div>
        {(
          [
            ["Started", run.started_at],
            ["Finished", run.finished_at],
          ] as const
        ).map(
          ([label, value]) =>
            value && (
              <div key={label}>
                <dt className="inline">{label}: </dt>
                <dd className="inline">
                  <time dateTime={value}>
                    {new Date(value).toLocaleString("en-GB", {
                      timeZoneName: "short",
                    })}
                  </time>
                </dd>
              </div>
            ),
        )}
        {!stages && run.started_at && run.finished_at && (
          <div>
            <dt className="inline">Duration: </dt>
            <dd className="inline">
              {duration(
                (Date.parse(run.finished_at) - Date.parse(run.started_at)) /
                  1000,
              )}
            </dd>
          </div>
        )}
      </dl>
      {run.event_history === "expired" ? (
        <p>
          Saved events have expired. Stored results and stage summaries remain
          available below.
        </p>
      ) : (
        run.events_truncated && <p>Only recent event details are available.</p>
      )}
      {stages && <RunTrace run={run} diagnostics />}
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
        !stages &&
        run.event_history !== "expired" && (
          <p>
            No saved event history is available. It may not have been recorded
            or may no longer be retained.
          </p>
        )
      )}
      <Trace className="mt-3" aria-label="Run diagnostics">
        {run.params !== undefined && (
          <DiagnosticSection title="Parameters" value={run.params} />
        )}
        {run.result !== undefined && (
          <DiagnosticSection title="Result" value={run.result} />
        )}
        {run.error && <DiagnosticSection title="Error" value={run.error} />}
      </Trace>
    </>
  );
}

type ConnectionNavigation = { onConnections: () => void };

function RecoveryActions({
  run,
  onConnections,
}: { run: Run } & ConnectionNavigation) {
  const { start, busy } = useRuns();
  const problem = run.status === "failed" || run.status === "blocked";
  const connection =
    problem && ["integrations-login", "integrations-check"].includes(run.kind);
  const retry =
    run.status !== "running" &&
    (!!run.result?.queue?.assessment?.refresh?.failed ||
      (run.kind === "assessments-retry" && problem));
  return (
    <>
      {connection && (
        <p className="activity-summary">
          <Button variant="link" size="sm" onClick={onConnections}>
            Open Connections
          </Button>
        </p>
      )}
      {retry && (
        <div className="activity-summary">
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void start("assessments-retry")}
          >
            Retry latest assessments
          </Button>
        </div>
      )}
    </>
  );
}

// The row already names the operation and its status.
function activityDetail(run: Run, problem: boolean) {
  if (problem) return readableMessage(run.result?.error || run.error);
  return run.result?.ranking_skipped || run.result?.crate_skipped
    ? runOutcome(run)
    : "";
}

function ActivityLine({
  icon,
  title,
  status,
  time,
}: {
  icon: ReactNode;
  title: ReactNode;
  status: ReactNode;
  time?: ReactNode;
}) {
  if (!useMobile())
    return (
      <>
        {icon}
        {title}
        {status}
        {time}
      </>
    );
  return (
    <MobileRowContent leading={icon} subtitle={status} trailing={time}>
      {title}
    </MobileRowContent>
  );
}

function RunRow({ run, onConnections }: { run: Run } & ConnectionNavigation) {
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
  const description = activityDetail(current, problem);
  const summary = runSummary(current);
  const renderSavedProgress = () => (
    <TraceCollapsibleContent className="saved-progress">
      <LoadingTransition
        loading={!saved && !detail.error}
        fallback={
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
        }
      >
        {detail.error && !saved ? (
          <Failure error={detail.error} retry={() => void detail.refetch()} />
        ) : (
          saved && <SavedProgress run={saved} />
        )}
      </LoadingTransition>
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
          data-mobile-trigger
          aria-label={`Details for ${runTitle(current)}`}
          aria-describedby={`activity-status-${run.id} activity-time-${run.id}`}
        >
          <TraceLine
            status={
              running ? "running" : problem || warning ? "error" : undefined
            }
          >
            <ActivityLine
              icon={
                <TraceIcon>
                  <Icon
                    className={running ? "motion-safe:animate-spin" : undefined}
                  />
                </TraceIcon>
              }
              title={<TraceTitle>{runTitle(current)}</TraceTitle>}
              status={
                <TraceDescription id={`activity-status-${run.id}`}>
                  {status}
                </TraceDescription>
              }
              time={
                <Hint
                  content={
                    run.started_at
                      ? new Date(run.started_at).toLocaleString("en-GB")
                      : undefined
                  }
                >
                  <time
                    id={`activity-time-${run.id}`}
                    dateTime={run.started_at}
                  >
                    {clockTime(run.started_at)}
                  </time>
                </Hint>
              }
            />
          </TraceLine>
        </TraceCollapsibleTrigger>
        {description && <p className="activity-summary">{description}</p>}
        {summary && summary !== description && (
          <p className="activity-summary">{summary}</p>
        )}
        <RecoveryActions run={current} onConnections={onConnections} />
        {renderSavedProgress()}
      </TraceCollapsible>
    </article>
  );
}

function ArtworkGroup({
  runs,
  onConnections,
}: { runs: Run[] } & ConnectionNavigation) {
  const [open, setOpen] = useState(false);
  return (
    <TraceCollapsible
      className="activity-artwork"
      open={open}
      onOpenChange={setOpen}
    >
      <TraceCollapsibleTrigger data-mobile-trigger>
        <TraceLine>
          <ActivityLine
            icon={
              <TraceIcon>
                <Image />
              </TraceIcon>
            }
            title={<TraceTitle>Artwork updates</TraceTitle>}
            status={
              <TraceDescription>
                {runs.length} {runs.length === 1 ? "task" : "tasks"}
              </TraceDescription>
            }
          />
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <p className="activity-background-note">
          Loaded automatically while browsing.
        </p>
        <Trace aria-label="Artwork tasks">
          {runs.map((run) => (
            <RunRow key={run.id} run={run} onConnections={onConnections} />
          ))}
        </Trace>
      </TraceCollapsibleContent>
    </TraceCollapsible>
  );
}

function activityDays(items: Run[], live: Run | null) {
  const days = new Map<string, { tasks: Run[]; artwork: Run[] }>();
  for (const item of items) {
    const run = live?.id === item.id ? live : item;
    const day = dateLabel(run.started_at);
    if (!days.has(day)) days.set(day, { tasks: [], artwork: [] });
    const quiet =
      run.kind === "artwork-enrich" &&
      run.status === "done" &&
      !run.result?.enrichment?.failed;
    days.get(day)![quiet ? "artwork" : "tasks"].push(run);
  }
  return days;
}

export function Activity({ onConnections }: ConnectionNavigation) {
  const { busy, resume, run: live } = useRuns();
  const sentinel = useRef<HTMLDivElement>(null);
  const [filters, setFilters] = useActivityFilters();
  const { enabled, setEnabled, appliedFilters } = useFilterWorkflow(filters);
  const kinds = appliedFilters
    .filter((filter) => filter.kind === "operation")
    .flatMap((filter) => operationKinds(filter.value))
    .sort();
  const statuses = appliedFilters
    .filter((filter) => filter.kind === "status")
    .map((filter) => filter.value)
    .sort();
  const integrations = appliedFilters
    .filter((filter) => filter.kind === "integration")
    .map((filter) => filter.value)
    .sort();
  const filtered = appliedFilters.length > 0;
  const runs = useInfiniteQuery({
    queryKey: ["runs", "activity", kinds, statuses, integrations],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) => {
      const query = new URLSearchParams();
      if (pageParam) query.set("before", String(pageParam));
      for (const kind of kinds) query.append("kind", kind);
      for (const status of statuses) query.append("status", status);
      for (const integration of integrations)
        query.append("integration", integration);
      return api<Run[]>(`/api/runs${query.size ? `?${query}` : ""}`, {
        headers: { Prefer: "return=minimal" },
      });
    },
    getNextPageParam: (page) =>
      page.length === 20 ? page.at(-1)?.id : undefined,
    staleTime: 0,
  });
  const { hasNextPage, isFetching, isError, fetchNextPage } = runs;
  useInfiniteScroll(sentinel, {
    hasNextPage,
    isFetching,
    isError,
    onLoad: fetchNextPage,
    disconnectOnIntersect: false,
  });
  useEffect(() => {
    const active = runs.data?.pages
      .flat()
      .find((run) => run.status === "running" && !isBackgroundRun(run.kind));
    if (active && !busy) void resume(active);
  }, [runs.data, busy, resume]);
  const items = runs.data?.pages.flat() || [];
  const days = activityDays(items, live);
  return (
    <section className="activity-history space-y-5">
      <ActivityFilters
        loaded={runs.isSuccess}
        loading={runs.isPending}
        items={items}
        filters={filters}
        onChange={setFilters}
        enabled={enabled}
        onEnabledChange={setEnabled}
      />
      <LoadingTransition
        page
        loading={runs.isPending}
        fallback={
          <Loading text="Loading logs…">
            <section className="activity-day">
              <h3>
                <Skeleton className="h-4 w-24" />
              </h3>
              <MobilePanel variant="list" asChild>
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
              </MobilePanel>
            </section>
          </Loading>
        }
      >
        {runs.error && !runs.data ? (
          <RetryState retry={() => void runs.refetch()} />
        ) : days.size ? (
          <div className="space-y-5">
            {[...days].map(([day, group]) => (
              <section key={day} className="activity-day" aria-label={day}>
                <h3>{day}</h3>
                <MobilePanel variant="list" asChild>
                  <Trace aria-label={`Logs on ${day}`}>
                    {group.tasks.map((run) => (
                      <RunRow
                        key={run.id}
                        run={run}
                        onConnections={onConnections}
                      />
                    ))}
                    {!!group.artwork.length && (
                      <ArtworkGroup
                        runs={group.artwork}
                        onConnections={onConnections}
                      />
                    )}
                  </Trace>
                </MobilePanel>
              </section>
            ))}
          </div>
        ) : (
          <EmptyState>
            <p>{filtered ? "No logs match your filters." : "No logs yet."}</p>
          </EmptyState>
        )}
      </LoadingTransition>
      <div ref={sentinel} className="min-h-px">
        {runs.isFetchingNextPage && (
          <div role="status" aria-label="Loading older logs">
            <span className="sr-only">Loading older logs…</span>
            <MobilePanel variant="list" asChild aria-hidden="true">
              <Trace>
                {[0, 1].map((row) => (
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
            </MobilePanel>
          </div>
        )}
        {runs.isFetchNextPageError && (
          <Failure error={runs.error} retry={() => void runs.fetchNextPage()} />
        )}
      </div>
    </section>
  );
}

function activityStatus(
  current: Run,
  problem: boolean,
  warning: boolean,
  running: boolean,
) {
  if (current.result?.cancelled) return "Cancelled";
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
