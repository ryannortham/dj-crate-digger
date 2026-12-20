import { MobilePanel } from "@/components/screen";
import { Skeleton } from "@/components/ui/skeleton";
import { useMedia } from "@/hooks/use-media";
import { useMobile } from "@/hooks/use-mobile";
import { LoadingTransition } from "@/components/loading-transition";
import { SettingsTrigger } from "@/components/settings-disclosure";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { EmptyState, RetryState } from "@/components/empty-state";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import {
  ActivityFilters,
  useActivityFilters,
  operationKinds,
} from "./activity-filters";
import { useFilterWorkflow } from "@/hooks/use-filter-workflow";
import { useEffect, useRef, useState } from "react";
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
import { Failure, ListLoading } from "@/components/shared";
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

function useRunDetail(run: Run, open: boolean) {
  const { run: live } = useRuns();
  const detail = useQuery({
    queryKey: ["run", run.id],
    queryFn: () => api<Run>(`/api/runs/${run.id}`),
    enabled: open,
  });
  const saved = live?.id === run.id ? live : detail.data;
  return { saved, detail };
}

function RunProgress({ saved, detail }: ReturnType<typeof useRunDetail>) {
  return (
    <LoadingTransition
      loading={!saved && !detail.error}
      fallback={<ListLoading label="Loading saved progress…" />}
    >
      {detail.error && !saved ? (
        <Failure error={detail.error} retry={() => void detail.refetch()} />
      ) : (
        saved && <SavedProgress run={saved} />
      )}
    </LoadingTransition>
  );
}

function ActivityDetails({ run }: { run: Run }) {
  const progress = useRunDetail(run, true);
  const current = progress.saved ?? run;
  return (
    <section
      className="activity-details saved-progress"
      id="activity-details"
      aria-labelledby="activity-detail-title"
    >
      <h3 className="mb-3 font-medium" id="activity-detail-title">
        {runTitle(current)} · {activityStatus(current)}
      </h3>
      <RunProgress {...progress} />
    </section>
  );
}

type RowOptions = ConnectionNavigation & {
  selection?: { id: number; choose: (id: number) => void };
};

function RunRow({ run, onConnections, selection }: { run: Run } & RowOptions) {
  const [open, setOpen] = useState(false);
  const progress = useRunDetail(run, !selection && open);
  const { saved } = progress;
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
  const status = activityStatus(current);
  const description = activityDetail(current, problem);
  const summary = runSummary(current);
  const content = (
    <>
      <SettingsTrigger
        variant="trace"
        selection={
          selection && {
            selected: selection.id === run.id,
            choose: () => selection.choose(run.id),
            controls: "activity-details",
          }
        }
        aria-label={`Details for ${runTitle(current)}`}
        aria-describedby={`activity-status-${run.id} activity-time-${run.id}`}
        status={running ? "running" : problem || warning ? "error" : undefined}
        leading={
          <TraceIcon>
            <Icon
              className={running ? "motion-safe:animate-spin" : undefined}
            />
          </TraceIcon>
        }
        subtitle={
          <TraceDescription id={`activity-status-${run.id}`}>
            {status}
          </TraceDescription>
        }
        trailing={
          <Hint
            content={
              run.started_at
                ? new Date(run.started_at).toLocaleString("en-GB")
                : undefined
            }
          >
            <time id={`activity-time-${run.id}`} dateTime={run.started_at}>
              {clockTime(run.started_at)}
            </time>
          </Hint>
        }
      >
        <TraceTitle className={running ? "motion-safe:shimmer" : undefined}>
          {runTitle(current)}
        </TraceTitle>
      </SettingsTrigger>
      {description && <p className="activity-summary">{description}</p>}
      {summary && summary !== description && (
        <p className="activity-summary">{summary}</p>
      )}
      <RecoveryActions run={current} onConnections={onConnections} />
    </>
  );
  return (
    <article
      className="activity-row"
      data-status={current.status}
      data-run-id={run.id}
    >
      {selection ? (
        content
      ) : (
        <TraceCollapsible open={open} onOpenChange={setOpen}>
          {content}
          <TraceCollapsibleContent className="saved-progress">
            <RunProgress {...progress} />
          </TraceCollapsibleContent>
        </TraceCollapsible>
      )}
    </article>
  );
}

function ArtworkGroup({ runs, ...options }: { runs: Run[] } & RowOptions) {
  const [open, setOpen] = useState(false);
  return (
    <TraceCollapsible
      className="activity-artwork"
      open={open}
      onOpenChange={setOpen}
    >
      <SettingsTrigger
        variant="trace"
        leading={
          <TraceIcon>
            <Image />
          </TraceIcon>
        }
        subtitle={
          <TraceDescription>
            {runs.length} {runs.length === 1 ? "task" : "tasks"}
          </TraceDescription>
        }
      >
        <TraceTitle>Artwork updates</TraceTitle>
      </SettingsTrigger>
      <TraceCollapsibleContent>
        <p className="activity-background-note">
          Loaded automatically while browsing.
        </p>
        <Trace aria-label="Artwork tasks">
          {runs.map((run) => (
            <RunRow key={run.id} run={run} {...options} />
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

function LoadingLogs() {
  return (
    <div role="status" aria-label="Loading logs…">
      <Skeleton className="mb-2 h-5 w-28" />
      <Trace aria-hidden="true">
        {Array.from({ length: 6 }, (_, index) => (
          <div
            key={index}
            className="flex items-center gap-[var(--item-gap)] py-[var(--item-gap)]"
          >
            <Skeleton className="size-5 rounded-full" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-4 w-44 max-w-full" />
              <Skeleton className="h-3 w-24 max-w-full" />
            </div>
            <Skeleton className="mr-6 h-3 w-12" />
          </div>
        ))}
      </Trace>
    </div>
  );
}

export function Activity({ onConnections }: ConnectionNavigation) {
  const mobile = useMobile();
  const wide = useMedia("(min-width: 1440px)");
  const [selectedId, select] = useState<number>();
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
  const selected = wide
    ? (items.find((run) => run.id === selectedId) ??
      [...days.values()].find((day) => day.tasks.length)?.tasks[0] ??
      items[0])
    : undefined;
  const selection = selected && { id: selected.id, choose: select };
  return (
    <section className="activity-history" data-split={wide}>
      <div className="activity-list space-y-5">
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
          page={mobile}
          cardCount={items.length}
          cardScope={JSON.stringify([kinds, statuses, integrations])}
          loading={runs.isPending}
          fallback={
            mobile ? <ListLoading label="Loading logs…" /> : <LoadingLogs />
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
                          selection={selection}
                          onConnections={onConnections}
                        />
                      ))}
                      {!!group.artwork.length && (
                        <ArtworkGroup
                          runs={group.artwork}
                          selection={selection}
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
            <ListLoading label="Loading older logs" />
          )}
          {runs.isFetchNextPageError && (
            <Failure
              error={runs.error}
              retry={() => void runs.fetchNextPage()}
            />
          )}
        </div>
      </div>
      {selected && <ActivityDetails key={selected.id} run={selected} />}
    </section>
  );
}

function activityStatus(current: Run) {
  if (current.result?.cancelled) return "Cancelled";
  return current.status === "running"
    ? "Running"
    : current.status === "blocked"
      ? "Needs attention"
      : current.status === "failed"
        ? current.result?.status === "partial" ||
          current.kind === "assessments-retry"
          ? "Incomplete"
          : "Failed"
        : current.result?.enrichment?.failed
          ? "Completed with issues"
          : "Complete";
}
