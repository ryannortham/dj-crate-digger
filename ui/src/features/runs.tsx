import { notifyRunnerComplete } from "@/lib/runner-wait";
import { showErrorToast, useErrorToast } from "@/components/error-toast";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { api, json, queryClient } from "@/lib/api";
import { streamRun } from "@/lib/run-stream";
import { isConnectionRun, isDigRun, isForegroundRun } from "@/lib/runs";
import type { BrowserLoginOptions, ConnectionPhase } from "@/lib/browser-login";
import { useConnectionRuns } from "./connection-runs";
import { RunTrace } from "./run-trace";
import {
  readableMessage,
  runFailureTitle,
  runToastMessage,
  runOutcome,
  runSummary,
  safeUrl,
} from "@/lib/format";
import type { Run } from "@/lib/types";
import { Button } from "@/components/ui/button";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { ExternalLink } from "@/components/shared";

interface RunsState {
  run: Run | null;
  busy: boolean;
  isConnectionBusy: (name: string) => boolean;
  connectionPhase: (name: string) => ConnectionPhase | undefined;
  error: string;
  connection: "live" | "reconnecting" | "polling";
  start: (
    kind: string,
    params?: Record<string, unknown>,
    login?: BrowserLoginOptions,
  ) => Promise<Run | null>;
  resume: (run: Run) => Promise<Run | null>;
  restore: () => Promise<void>;
}
const RunsContext = createContext<RunsState | null>(null);
export function useRuns() {
  const value = useContext(RunsContext);
  if (!value) throw new Error("Missing run provider");
  return value;
}
const MAX_POLL_FAILURES = 3;

export function RunsProvider({
  children,
  onComplete,
}: {
  children: React.ReactNode;
  onComplete: (run: Run) => void | Promise<void>;
}) {
  const [run, setRun] = useState<Run | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [connection, setConnection] = useState<RunsState["connection"]>("live");
  const lock = useRef(false),
    currentRun = useRef<Run | null>(null),
    polling = useRef(false),
    restoring = useRef(false),
    mounted = useRef(true),
    stream = useRef<AbortController | null>(null),
    complete = useRef(onComplete);
  const connections = useConnectionRuns(onComplete);
  const { resume: resumeConnection } = connections;
  useEffect(() => {
    complete.current = onComplete;
  }, [onComplete]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      stream.current?.abort();
    };
  }, []);
  const resume = useCallback(
    async (initial: Run) => {
      if (isConnectionRun(initial.kind)) return resumeConnection(initial);
      if (!isForegroundRun(initial.kind)) return null;
      if (polling.current) return null;
      polling.current = true;
      lock.current = true;
      setBusy(true);
      setError("");
      setConnection("live");
      let next = initial;
      let streamFailures = 0;
      let pollFailures = 0;
      async function streamUpdates() {
        const controller = new AbortController();
        stream.current = controller;
        try {
          next = await streamRun(next, controller.signal, (update) => {
            next = update;
            if (!mounted.current) return;
            setConnection("live");
            currentRun.current = update;
            setRun(update);
          });
          return true;
        } catch {
          if (!mounted.current) return null;
          streamFailures += 1;
          setConnection(streamFailures < 2 ? "reconnecting" : "polling");
        } finally {
          controller.abort();
          if (stream.current === controller) stream.current = null;
        }

        return false;
      }
      async function pollUpdate() {
        await new Promise((resolve) => setTimeout(resolve, 1200));
        if (!mounted.current) return false;
        try {
          next = await api<Run>(`/api/runs/${next.id}`);
          pollFailures = 0;
          setError("");
          currentRun.current = next;
          setRun(next);
        } catch (pollError) {
          pollFailures += 1;
          if (pollFailures >= MAX_POLL_FAILURES) throw pollError;
          setConnection("polling");
        }
        return true;
      }
      try {
        currentRun.current = next;
        setRun(next);
        while (next.status === "running" && mounted.current) {
          if (next.progress?.version === 1 && streamFailures < 2) {
            if (await streamUpdates()) continue;
            if (!mounted.current) return null;
          }
          if (!(await pollUpdate())) return null;
        }
        if (!mounted.current) return null;
        await queryClient.invalidateQueries({ queryKey: ["runs"] });
        await queryClient.invalidateQueries({ queryKey: ["run", next.id] });
        notifyRunnerComplete();
        await complete.current(next);
        if (
          ["failed", "blocked"].includes(next.status) &&
          !isDigRun(next.kind) &&
          next.kind !== "integrations-login"
        )
          showErrorToast(runToastMessage(next), {
            title: runFailureTitle(next),
          });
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
    },
    [resumeConnection],
  );
  const restore = useCallback(async () => {
    if (lock.current) {
      if (!polling.current && currentRun.current?.status === "running") {
        void resume(currentRun.current);
      }
      return;
    }
    if (restoring.current) return;
    restoring.current = true;
    setError("");
    try {
      const running = (
        await api<Run[]>("/api/runs", { headers: { Prefer: "return=minimal" } })
      ).filter((item) => item.status === "running");
      for (const item of running.filter((item) => isConnectionRun(item.kind))) {
        const detail = await api<Run>(`/api/runs/${item.id}`);
        if (mounted.current) void resumeConnection(detail);
      }
      const active = running.find((item) => isForegroundRun(item.kind));
      if (!active || lock.current || !mounted.current) return;
      const detail = await api<Run>(`/api/runs/${active.id}`);
      if (!lock.current && mounted.current) void resume(detail);
    } catch {
      if (mounted.current && !lock.current) {
        setError("Could not restore task progress. Check Settings → Logs.");
      }
    } finally {
      restoring.current = false;
    }
  }, [resume, resumeConnection]);
  async function start(
    kind: string,
    params: Record<string, unknown> = {},
    loginOptions?: BrowserLoginOptions,
  ) {
    if (isConnectionRun(kind))
      return connections.start(kind, params, loginOptions);
    if (lock.current) {
      loginOptions?.popup?.close();
      return null;
    }
    lock.current = true;
    setBusy(true);
    setError("");
    setRun(null);
    currentRun.current = null;
    try {
      const created = await api<Run>(
        "/api/runs",
        json("POST", { kind, params }),
      );
      if (!isForegroundRun(created.kind)) {
        lock.current = false;
        setBusy(false);
        return created;
      }
      return await resume(created);
    } catch (error) {
      setError((error as Error).message);
      lock.current = false;
      setBusy(false);
      return null;
    }
  }
  useErrorToast(error, {
    title: "Task progress unavailable",
    retry: () => void restore(),
    retryLabel: "Retry",
  });
  return (
    <RunsContext.Provider
      value={{
        run,
        busy,
        isConnectionBusy: connections.isBusy,
        connectionPhase: connections.phase,
        error,
        connection,
        start,
        resume,
        restore,
      }}
    >
      {children}
    </RunsContext.Provider>
  );
}
export function RunProgress({
  openActivity,
  digOnly = false,
  snapshot,
}: {
  openActivity?: () => void;
  digOnly?: boolean;
  snapshot?: Run;
}) {
  const state = useRuns();
  const run = snapshot ?? state.run;
  const busy = !snapshot && state.busy;
  const error = snapshot ? "" : state.error;
  const { connection } = state;
  function liveEvents() {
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
    return { events, login, message, url };
  }
  const { events, login, message, url } = liveEvents();
  if (digOnly && run && !isDigRun(run.kind)) return null;
  if (!run && !busy) return null;
  const hasStages = !!run?.progress?.stages.length;
  const renderRunHeader = () => (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <p role="status" className="font-medium">
        {run?.progress?.state === "queued"
          ? "Waiting for set preparation to finish…"
          : run
            ? ["failed", "blocked"].includes(run.status)
              ? runFailureTitle(run)
              : runOutcome(run)
            : "Starting task…"}
      </p>
      <div className="flex gap-2">
        {openActivity && !digOnly && (
          <Button size="sm" variant="ghost" onClick={openActivity}>
            View logs
          </Button>
        )}
      </div>
    </div>
  );
  const renderRecentProgress = () => (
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
  );
  const renderLegacyEvents = () => (
    <>
      {!hasStages && run?.status !== "running" && run && (
        <p className="text-sm text-muted-foreground">
          {runSummary(run, false)}
        </p>
      )}
      {!hasStages && events.length > 0 && (
        <p className="text-sm text-muted-foreground">
          {readableMessage(events.at(-1)?.line, true)}
        </p>
      )}
      {!hasStages && events.length > 1 && renderRecentProgress()}
    </>
  );
  const renderProgress = () => {
    return (
      <div
        id="run"
        role="region"
        aria-label="Library task"
        className="run-progress"
        data-mobile-panel={digOnly && !snapshot ? "content" : undefined}
      >
        {(!digOnly ||
          error ||
          run?.status === "failed" ||
          run?.status === "blocked") &&
          renderRunHeader()}
        {run && hasStages && <RunTrace key={run.id} run={run} />}
        {busy && connection !== "live" && (
          <p role="status" className="text-sm text-muted-foreground">
            {connection === "reconnecting"
              ? "Reconnecting to progress… Your dig continues."
              : "Live updates unavailable. Checking progress regularly."}
          </p>
        )}
        {renderLegacyEvents()}
        {login && (
          <div className="space-y-2">
            <p>{message}</p>
            {url && (
              <ExternalLink href={url}>Open account connection</ExternalLink>
            )}
          </div>
        )}
      </div>
    );
  };
  return <>{renderProgress()}</>;
}
