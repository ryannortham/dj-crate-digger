import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { toast } from "sonner";
import { api, json, queryClient } from "@/lib/api";
import { streamRun } from "@/lib/run-stream";
import { RunTrace } from "./run-trace";
import { readableMessage, runOutcome, runSummary, safeUrl } from "@/lib/format";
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
  hidden: boolean;
  error: string;
  connection: "live" | "reconnecting" | "polling";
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
    [error, setError] = useState(""),
    [connection, setConnection] = useState<RunsState["connection"]>("live");
  const lock = useRef(false),
    currentRun = useRef<Run | null>(null),
    polling = useRef(false),
    restoring = useRef(false),
    mounted = useRef(true),
    stream = useRef<AbortController | null>(null),
    complete = useRef(onComplete);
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
  const resume = useCallback(async (initial: Run) => {
    if (polling.current) return null;
    polling.current = true;
    lock.current = true;
    setBusy(true);
    setHidden(false);
    setError("");
    setConnection("live");
    let next = initial;
    let failures = 0;
    try {
      currentRun.current = next;
      setRun(next);
      while (next.status === "running" && mounted.current) {
        if (next.progress?.version === 1 && failures < 2) {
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
            continue;
          } catch {
            if (!mounted.current) return null;
            failures += 1;
            setConnection(failures < 2 ? "reconnecting" : "polling");
          } finally {
            controller.abort();
            if (stream.current === controller) stream.current = null;
          }
        }
        await new Promise((resolve) => setTimeout(resolve, 1200));
        if (!mounted.current) return null;
        next = await api<Run>(`/api/runs/${next.id}`);
        currentRun.current = next;
        setRun(next);
      }
      if (!mounted.current) return null;
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await queryClient.invalidateQueries({ queryKey: ["run", next.id] });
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
      value={{
        run,
        busy,
        hidden,
        error,
        connection,
        start,
        resume,
        restore,
        dismiss,
      }}
    >
      {children}
    </RunsContext.Provider>
  );
}
export function RunBanner({
  openActivity,
  persistent = false,
  digOnly = false,
  errorsOnly = false,
}: {
  openActivity: () => void;
  persistent?: boolean;
  digOnly?: boolean;
  errorsOnly?: boolean;
}) {
  const { run, busy, hidden, error, connection, dismiss, resume } = useRuns();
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
  if (digOnly && run && !["sync", "digs-start"].includes(run.kind)) return null;
  if (
    errorsOnly &&
    !error &&
    !["failed", "blocked"].includes(run?.status || "")
  )
    return null;
  const hasStages = !!run?.progress?.stages.length;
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
              (run?.progress?.state === "queued"
                ? "Waiting for set preparation to finish…"
                : run
                  ? runOutcome(run)
                  : "Starting task…")}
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
        {run && hasStages && <RunTrace key={run.id} run={run} />}
        {busy && connection !== "live" && (
          <p role="status" className="text-sm text-muted-foreground">
            {connection === "reconnecting"
              ? "Reconnecting to progress… Your dig continues."
              : "Live updates unavailable. Checking progress regularly."}
          </p>
        )}
        {run?.status !== "running" && run && (
          <p className="text-sm text-muted-foreground">
            {runSummary(run, false)}
          </p>
        )}
        {!hasStages && events.length > 0 && (
          <p className="text-sm text-muted-foreground">
            {readableMessage(events.at(-1)?.line, true)}
          </p>
        )}
        {!hasStages && events.length > 1 && (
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
    </>
  );
}
