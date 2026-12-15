import { useEffect, useRef } from "react";
import { toast } from "@/components/ui/toast";
import { readableMessage, runToastMessage } from "@/lib/format";
import { isDigRun } from "@/lib/runs";
import type { Run } from "@/lib/types";
import { traceStages } from "./run-trace";

function progressDescription(run: Run, error: string, connection: string) {
  if (error) return readableMessage(error);
  if (connection !== "live") return "Reconnecting… Your dig continues.";
  if (run.progress?.state === "queued") return "Waiting for set preparation…";
  const stage = traceStages(run).find((item) => item.status === "running");
  if (!stage) {
    const event = [...(run.events || [])]
      .reverse()
      .find((item) => item.line && item.event !== "login");
    return readableMessage(event?.line || "Starting dig…", true);
  }
  const count =
    stage.total === undefined ? "" : ` (${stage.done ?? 0}/${stage.total})`;
  return readableMessage(`${stage.name}${count}`, true);
}

function completionOptions(run: Run) {
  return {
    description: runToastMessage(run),
    type: run.status === "done" ? "success" : "error",
    priority: run.status === "done" ? ("low" as const) : ("high" as const),
    timeout: run.status === "done" ? 5000 : 0,
    ...(run.status !== "done"
      ? {
          actionProps: { children: "Reload", onClick: () => location.reload() },
        }
      : {}),
  };
}

export function DigProgressToast({
  run,
  onDigScreen,
  error,
  connection,
}: {
  run: Run | null;
  onDigScreen: boolean;
  error: string;
  connection: "live" | "reconnecting" | "polling";
}) {
  const observed = useRef<number | null>(null);
  const active = useRef<{
    runId: number;
    toastId: string;
    finished?: boolean;
  } | null>(null);
  useEffect(() => {
    const close = () => {
      if (active.current) toast.close(active.current.toastId);
      active.current = null;
    };
    if (!run || !isDigRun(run.kind)) {
      close();
      return;
    }
    if (active.current && active.current.runId !== run.id) close();
    if (run.status === "running") {
      observed.current = run.id;
      // RunsProvider announces transport failures; this toast only reports progress.
      if (onDigScreen || error) {
        close();
        return;
      }
      const options = {
        description: progressDescription(run, "", connection),
        type: "loading",
        timeout: 0,
      };
      if (active.current) toast.update(active.current.toastId, options);
      else active.current = { runId: run.id, toastId: toast.add(options) };
      return;
    }
    if (onDigScreen && run.status === "done") {
      close();
      return;
    }
    if (observed.current !== run.id || active.current?.finished) return;
    if (run.status === "done" && !active.current) return;
    const options = completionOptions(run);
    if (active.current) {
      toast.update(active.current.toastId, options);
      active.current.finished = true;
    } else
      active.current = {
        runId: run.id,
        toastId: toast.add(options),
        finished: true,
      };
  }, [run, onDigScreen, error, connection]);
  useEffect(
    () => () => {
      if (active.current) toast.close(active.current.toastId);
    },
    [],
  );
  return null;
}
