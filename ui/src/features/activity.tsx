import { Skeleton } from "@/components/ui/skeleton";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { ActivityFilter, type ActivityFilterOption } from "./activity-filter";
import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Check, CircleAlert, Image, LoaderCircle, X } from "lucide-react";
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
  runNames,
  runLabel,
  runTitle,
  runOutcome,
  runSummary,
} from "@/lib/format";
import type { Integration, Run } from "@/lib/types";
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

function SavedProgress({ run }: { run: Run }) {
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
          aria-label={`Details for ${runTitle(current)}`}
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
            <TraceTitle>{runTitle(current)}</TraceTitle>
            <TraceDescription id={`activity-status-${run.id}`}>
              {status}
            </TraceDescription>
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
            <RunRow key={run.id} run={run} onConnections={onConnections} />
          ))}
        </Trace>
      </TraceCollapsibleContent>
    </TraceCollapsible>
  );
}

function integrationOptions(
  plugins: Integration[],
  items: Run[],
): ActivityFilterOption[] {
  const labels = new Map(plugins.map((plugin) => [plugin.name, plugin.label]));
  for (const run of items) {
    const names = [
      run.params?.name,
      run.params?.provider,
      run.params?.source,
      run.result?.name,
      ...Object.keys(run.result?.enrichment?.providers || {}),
    ];
    for (const name of names)
      if (typeof name === "string" && !labels.has(name)) labels.set(name, name);
  }
  return [...labels]
    .map(([value, label]) => ({
      value,
      label,
      description: label === value ? undefined : value,
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

function ActivityFilters({
  kind,
  status,
  integration,
  items,
  onKind,
  onStatus,
  onIntegration,
}: {
  kind: string;
  status: string;
  integration: string;
  items: Run[];
  onKind: (value: string) => void;
  onStatus: (value: string) => void;
  onIntegration: (value: string) => void;
}) {
  const plugins = useQuery({
    queryKey: ["integrations", "activity-options"],
    queryFn: () => api<Integration[]>("/api/integrations"),
  });
  const operations = [
    ...new Set([
      ...Object.keys(runNames),
      ...items.map((run) => run.kind),
      ...(kind !== "all" ? [kind] : []),
    ]),
  ]
    .map((value) => ({ value, label: runLabel(value), description: value }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const filtered = kind !== "all" || status !== "all" || !!integration;
  return (
    <div
      role="group"
      aria-label="Activity filters"
      className="flex flex-wrap items-center gap-2"
    >
      <ActivityFilter
        label="Operation"
        value={kind === "all" ? "" : kind}
        options={operations}
        onChange={(value) => onKind(value || "all")}
      />
      <ActivityFilter
        label="Status"
        value={status === "all" ? "" : status}
        options={[
          { value: "issues", label: "With issues" },
          { value: "running", label: "Running" },
          { value: "done", label: "Complete" },
          { value: "blocked", label: "Needs attention" },
          { value: "failed", label: "Failed / incomplete" },
        ]}
        onChange={(value) => onStatus(value || "all")}
      />
      <ActivityFilter
        label="Integration"
        value={integration}
        options={integrationOptions(plugins.data || [], items)}
        onChange={onIntegration}
        allowCustom
        unavailable={plugins.isError}
      />
      {filtered && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            onKind("all");
            onStatus("all");
            onIntegration("");
          }}
        >
          Reset
          <X />
        </Button>
      )}
    </div>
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
  const [kind, setKind] = useState("all");
  const [status, setStatus] = useState("all");
  const [integration, setIntegration] = useState("");
  const filtered = kind !== "all" || status !== "all" || !!integration;
  const runs = useInfiniteQuery({
    queryKey: ["runs", "activity", kind, status, integration],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) => {
      const query = new URLSearchParams();
      if (pageParam) query.set("before", String(pageParam));
      if (kind !== "all") query.set("kind", kind);
      if (status !== "all") query.set("status", status);
      if (integration) query.set("integration", integration);
      return api<Run[]>(`/api/runs${query.size ? `?${query}` : ""}`);
    },
    getNextPageParam: (page) =>
      page.length === 20 ? page.at(-1)?.id : undefined,
    staleTime: 0,
  });
  const { hasNextPage, isFetching, isError, fetchNextPage } = runs;
  useEffect(() => {
    if (!hasNextPage || isFetching || isError || !sentinel.current) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) void fetchNextPage();
      },
      { root: sentinel.current.closest("main"), rootMargin: "160px" },
    );
    observer.observe(sentinel.current);
    return () => observer.disconnect();
  }, [hasNextPage, isFetching, isError, fetchNextPage]);
  useEffect(() => {
    const active = runs.data?.pages
      .flat()
      .find((run) => run.status === "running" && run.kind !== "digs-prepare");
    if (active && !busy) void resume(active);
  }, [runs.data, busy, resume]);
  const items = runs.data?.pages.flat() || [];
  const days = activityDays(items, live);
  return (
    <section className="activity-history space-y-5">
      <ActivityFilters
        kind={kind}
        status={status}
        integration={integration}
        items={items}
        onKind={setKind}
        onStatus={setStatus}
        onIntegration={setIntegration}
      />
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
      ) : runs.error && !runs.data ? (
        <Failure error={runs.error} retry={() => void runs.refetch()} />
      ) : days.size ? (
        [...days].map(([day, group]) => (
          <section key={day} className="activity-day" aria-label={day}>
            <h3>{day}</h3>
            <Trace aria-label={`Activity on ${day}`}>
              {group.tasks.map((run) => (
                <RunRow key={run.id} run={run} onConnections={onConnections} />
              ))}
              {!!group.artwork.length && (
                <ArtworkGroup
                  runs={group.artwork}
                  onConnections={onConnections}
                />
              )}
            </Trace>
          </section>
        ))
      ) : (
        <p className="text-muted-foreground">
          {filtered ? "No activity matches these filters." : "No activity yet."}
        </p>
      )}
      <div ref={sentinel}>
        {runs.isFetchingNextPage && (
          <p role="status" className="text-muted-foreground">
            Loading older activity…
          </p>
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
