import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, ApiError, json, queryClient } from "@/lib/api";
import {
  dateLabel,
  readableMessage,
  runLabel,
  runOutcome,
  runSummary,
  safeUrl,
} from "@/lib/format";
import type { Assessment, Queue, Run } from "@/lib/types";
import { Button } from "@/components/ui/button";
import {
  Collapsible,
  CollapsibleTrigger,
  CollapsibleContent,
} from "@/components/ui/collapsible";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { ExternalLink, Failure, Loading } from "@/components/shared";

interface RunsState {
  run: Run | null;
  busy: boolean;
  hidden: boolean;
  error: string;
  start: (
    kind: string,
    params?: Record<string, unknown>,
  ) => Promise<Run | null>;
  resume: (run: Run) => Promise<Run | null>;
  restore: () => Promise<void>;
  dismiss: () => void;
}
const RunsContext = createContext<RunsState | null>(null);
export function useRuns() {
  const value = useContext(RunsContext);
  if (!value) throw new Error("Missing run provider");
  return value;
}
export function RunsProvider({
  children,
  onComplete,
}: {
  children: React.ReactNode;
  onComplete: (run: Run) => void | Promise<void>;
}) {
  const [run, setRun] = useState<Run | null>(null),
    [busy, setBusy] = useState(false),
    [hidden, setHidden] = useState(true),
    [error, setError] = useState("");
  const lock = useRef(false),
    currentRun = useRef<Run | null>(null),
    polling = useRef(false),
    restoring = useRef(false),
    mounted = useRef(true),
    complete = useRef(onComplete);
  useEffect(() => {
    complete.current = onComplete;
  }, [onComplete]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const resume = useCallback(async (initial: Run) => {
    if (polling.current) return null;
    polling.current = true;
    lock.current = true;
    setBusy(true);
    setHidden(false);
    setError("");
    let next = initial;
    try {
      currentRun.current = next;
      setRun(next);
      while (next.status === "running" && mounted.current) {
        await new Promise((resolve) => setTimeout(resolve, 1200));
        if (!mounted.current) return null;
        next = await api<Run>(`/api/runs/${next.id}`);
        currentRun.current = next;
        setRun(next);
      }
      if (!mounted.current) return null;
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await queryClient.invalidateQueries({
        queryKey: ["assessment-readiness"],
      });
      await complete.current(next);
      lock.current = false;
      setBusy(false);
      return next;
    } catch (error) {
      setError(
        next.status === "running"
          ? "Could not check this task. It may still be running. Check again before starting another."
          : (error as Error).message,
      );
      if (next.status !== "running") {
        lock.current = false;
        setBusy(false);
      }
      return null;
    } finally {
      polling.current = false;
    }
  }, []);
  const restore = useCallback(async () => {
    if (lock.current) {
      setHidden(false);
      if (!polling.current && currentRun.current?.status === "running") {
        void resume(currentRun.current);
      }
      return;
    }
    if (restoring.current) return;
    restoring.current = true;
    try {
      const active = (await api<Run[]>("/api/runs")).find(
        (item) => item.status === "running" && item.kind !== "digs-prepare",
      );
      if (!active || lock.current || !mounted.current) return;
      const detail = await api<Run>(`/api/runs/${active.id}`);
      if (!lock.current && mounted.current) void resume(detail);
    } catch {
      if (mounted.current && !lock.current) {
        setError("Could not restore task progress. Check Settings → Activity.");
        setHidden(false);
      }
    } finally {
      restoring.current = false;
    }
  }, [resume]);
  async function start(kind: string, params: Record<string, unknown> = {}) {
    if (lock.current) {
      toast.error(
        "Another task is running. Wait for it to finish, then try again.",
      );
      return null;
    }
    lock.current = true;
    setBusy(true);
    setHidden(false);
    setError("");
    setRun(null);
    currentRun.current = null;
    try {
      return await resume(
        await api<Run>("/api/runs", json("POST", { kind, params })),
      );
    } catch (error) {
      setError((error as Error).message);
      lock.current = false;
      setBusy(false);
      return null;
    }
  }
  const dismiss = useCallback(() => setHidden(true), []);
  return (
    <RunsContext.Provider
      value={{ run, busy, hidden, error, start, resume, restore, dismiss }}
    >
      {children}
    </RunsContext.Provider>
  );
}
export function RunBanner({
  openActivity,
  persistent = false,
  showAssessmentRetry = false,
}: {
  openActivity: () => void;
  persistent?: boolean;
  showAssessmentRetry?: boolean;
}) {
  const { run, busy, hidden, error, dismiss, resume } = useRuns();
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (
      persistent ||
      hidden ||
      run?.status !== "done" ||
      run.result?.ranking_skipped ||
      run.result?.crate_skipped
    )
      return;
    let timer: ReturnType<typeof setTimeout>;
    const expire = () => {
      if (
        root.current?.contains(document.activeElement) ||
        root.current?.matches(":hover")
      )
        timer = setTimeout(expire, 8000);
      else dismiss();
    };
    timer = setTimeout(expire, 8000);
    return () => clearTimeout(timer);
  }, [run, hidden, dismiss, persistent]);
  const events =
    run?.status === "running"
      ? (run.events || []).filter(
          (event) => event.line && event.event !== "login",
        )
      : [];
  const login =
    run?.status === "running"
      ? [...(run.events || [])]
          .reverse()
          .find((event) => event.event === "login")
      : undefined;
  const message = login?.message || login?.line || "",
    url = safeUrl(message.match(/https:\/\/[^\s)]+/)?.[0]);
  return (
    <>
      <div
        id="run"
        ref={root}
        role="region"
        aria-label="Library task"
        hidden={hidden}
        className="run-banner"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p role="status" className="font-medium">
            {readableMessage(error) ||
              (run ? runOutcome(run) : "Starting task…")}
          </p>
          <div className="flex gap-2">
            {error && busy && run && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => void resume(run)}
              >
                Check again
              </Button>
            )}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                dismiss();
                openActivity();
              }}
            >
              View activity
            </Button>
            {!busy && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  dismiss();
                  document.getElementById("sync")?.focus();
                }}
              >
                Dismiss
              </Button>
            )}
          </div>
        </div>
        {run?.status !== "running" && run && (
          <p className="text-sm text-muted-foreground">
            {runSummary(run, false)}
          </p>
        )}
        {events.length > 0 && (
          <p className="text-sm text-muted-foreground">
            {readableMessage(events.at(-1)?.line, true)}
          </p>
        )}
        {events.length > 1 && (
          <Accordion type="single" collapsible>
            <AccordionItem value="progress">
              <AccordionTrigger>Recent progress</AccordionTrigger>
              <AccordionContent>
                {events.slice(-4).map((event, i) => (
                  <p key={i}>{readableMessage(event.line, true)}</p>
                ))}
              </AccordionContent>
            </AccordionItem>
          </Accordion>
        )}
        {login && (
          <div className="space-y-2">
            <p>{message}</p>
            {url && (
              <ExternalLink href={url}>Open account connection</ExternalLink>
            )}
          </div>
        )}
      </div>
      {showAssessmentRetry && <AssessmentRetry />}
    </>
  );
}
function AssessmentRetry() {
  const { busy, start } = useRuns();
  const readiness = useQuery({
    queryKey: ["assessment-readiness"],
    queryFn: async () => {
      try {
        return await api<Assessment>("/api/assessments");
      } catch (error) {
        if (error instanceof ApiError && error.status === 404)
          return (await api<Queue>("/api/queue?limit=1")).assessment;
        throw error;
      }
    },
    enabled: !busy,
    staleTime: 30_000,
  });
  const withheld = readiness.data?.withheld || 0;
  if (!withheld || busy) return null;
  return (
    <div className="space-y-2">
      <p className="text-sm text-muted-foreground">
        {withheld} {withheld === 1 ? "track is" : "tracks are"} awaiting
        assessment. Completed artists are in History.
      </p>
      <Button
        variant="outline"
        size="sm"
        onClick={() => void start("assessments-retry")}
      >
        Retry missing assessments
      </Button>
    </div>
  );
}
function RunRow({ run }: { run: Run }) {
  const [open, setOpen] = useState(false);
  const detail = useQuery({
    queryKey: ["run", run.id],
    queryFn: () => api<Run>(`/api/runs/${run.id}`),
    enabled: open,
  });
  return (
    <Collapsible open={open} onOpenChange={setOpen} asChild>
      <article className="activity-row" data-status={run.status}>
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3>{runLabel(run.kind)}</h3>
            <p className="text-sm text-muted-foreground">{runOutcome(run)}</p>
            <p className="text-sm text-muted-foreground">{runSummary(run)}</p>
          </div>
          <time className="text-xs text-muted-foreground">
            {dateLabel(run.started_at)}
          </time>
        </div>
        <CollapsibleTrigger asChild>
          <Button size="sm" variant="ghost">
            {open ? "Hide details" : "Details"}
          </Button>
        </CollapsibleTrigger>
        <CollapsibleContent className="saved-progress text-sm text-muted-foreground data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0">
          {detail.isPending ? (
            <Loading />
          ) : detail.error ? (
            <Failure error={detail.error} />
          ) : (
            <>
              {detail.data.events_truncated && (
                <p>Only recent progress is available.</p>
              )}
              {!detail.data.events?.length && (
                <p>No saved progress is available for this task.</p>
              )}
              {detail.data.events?.map((event, i) => (
                <p key={i}>
                  {event.recorded_at} {readableMessage(event.line, true)}
                </p>
              ))}
            </>
          )}
        </CollapsibleContent>
      </article>
    </Collapsible>
  );
}
export function Activity() {
  const { busy, resume } = useRuns();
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
  return (
    <section className="space-y-5">
      <h2>Recent activity</h2>
      {runs.isPending ? (
        <Loading />
      ) : runs.error ? (
        <Failure error={runs.error} retry={() => void runs.refetch()} />
      ) : runs.data.length ? (
        runs.data.map((run) => <RunRow key={run.id} run={run} />)
      ) : (
        <p className="text-muted-foreground">No activity yet.</p>
      )}
    </section>
  );
}
