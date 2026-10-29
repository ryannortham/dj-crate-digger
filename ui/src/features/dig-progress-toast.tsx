import { useEffect, useRef } from "react";
import { toast } from "@/components/ui/toast";
import { readableMessage, runOutcome, runSummary } from "@/lib/format";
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
  const active = useRef<{
    runId: number;
    toastId: string;
    finished?: boolean;
  } | null>(null);
  useEffect(() => {
    const current = active.current;
    const isDig = run && ["sync", "digs-start"].includes(run.kind);
    if (onDigScreen || !isDig || (current && current.runId !== run.id)) {
      if (current) toast.close(current.toastId);
      active.current = null;
    }
    if (onDigScreen || !isDig) return;
    if (run.status === "running") {
      const title = error ? "Dig progress unavailable" : "Dig in progress";
      const options = {
        title,
        description: progressDescription(run, error, connection),
        type: error ? "warning" : "loading",
        timeout: 0,
      };
      if (active.current) toast.update(active.current.toastId, options);
      else active.current = { runId: run.id, toastId: toast.add(options) };
    } else if (active.current && !active.current.finished) {
      toast.update(active.current.toastId, {
        title: runOutcome(run),
        description: runSummary(run, false),
        type:
          run.status === "done"
            ? "success"
            : run.status === "blocked"
              ? "warning"
              : "error",
        timeout: 5000,
      });
      active.current.finished = true;
    }
  }, [run, onDigScreen, error, connection]);
  useEffect(
    () => () => {
      if (active.current) toast.close(active.current.toastId);
    },
    [],
  );
  return null;
}
