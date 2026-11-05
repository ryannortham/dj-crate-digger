import { useCallback, useEffect, useRef, useState } from "react";
import { api, json, queryClient } from "@/lib/api";
import {
  browserLogin,
  type BrowserLoginOptions,
  type ConnectionPhase,
} from "@/lib/browser-login";
import { connectionToastMessage } from "@/lib/format";
import { streamRun } from "@/lib/run-stream";
import { toast } from "@/components/ui/toast";
import type { Run } from "@/lib/types";

interface ConnectionTask {
  name: string;
  label: string;
  run?: Run;
  flow?: ReturnType<typeof browserLogin>;
  watching: boolean;
  controller?: AbortController;
  phase: ConnectionPhase;
}

async function finishConnection(task: ConnectionTask, run: Run) {
  if (task.flow) await task.flow.finish(run);
  else
    toast.add({
      description: connectionToastMessage(
        task.label,
        run.status,
        run.result?.message || run.error,
      ),
      type: run.status === "done" ? "success" : "error",
      timeout: run.status === "done" ? 5000 : 0,
    });
}

export function useConnectionRuns(
  onComplete: (run: Run) => void | Promise<void>,
) {
  const tasks = useRef(new Map<string, ConnectionTask>());
  const [busy, setBusy] = useState<string[]>([]);
  const mounted = useRef(true);
  const complete = useRef(onComplete);
  useEffect(() => {
    complete.current = onComplete;
  }, [onComplete]);
  useEffect(() => {
    mounted.current = true;
    const activeTasks = tasks.current;
    return () => {
      mounted.current = false;
      for (const task of activeTasks.values()) {
        task.controller?.abort();
        task.flow?.cancel();
      }
    };
  }, []);

  const follow = useCallback(async function follow(
    task: ConnectionTask,
    initial: Run,
  ): Promise<Run | null> {
    if (task.watching) return null;
    task.watching = true;
    let next = initial;
    let failures = 0;
    const update = (run: Run) => {
      next = run;
      task.run = run;
      if (mounted.current) task.flow?.update(run);
    };
    update(initial);
    try {
      while (next.status === "running" && mounted.current) {
        if (next.progress?.version === 1 && failures < 2) {
          const controller = new AbortController();
          task.controller = controller;
          try {
            update(await streamRun(next, controller.signal, update));
            continue;
          } catch {
            failures++;
          } finally {
            controller.abort();
          }
        }
        if (!mounted.current) return null;
        await new Promise((resolve) => setTimeout(resolve, 1200));
        if (!mounted.current) return null;
        update(await api<Run>(`/api/runs/${next.id}`));
      }
      if (!mounted.current) return null;
      await finishConnection(task, next);
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await queryClient.invalidateQueries({ queryKey: ["run", next.id] });
      await complete.current(next);
      tasks.current.delete(task.name);
      setBusy([...tasks.current.keys()]);
      return next;
    } catch {
      if (next.status !== "running") {
        tasks.current.delete(task.name);
        if (mounted.current) setBusy([...tasks.current.keys()]);
      }
      if (mounted.current)
        toast.add({
          description: `Couldn’t check ${task.label}. Try again.`,
          type: "error",
          timeout: 0,
          actionProps:
            next.status === "running"
              ? {
                  children: "Check again",
                  onClick: () => {
                    void follow(task, next);
                  },
                }
              : undefined,
        });
      return null;
    } finally {
      task.watching = false;
    }
  }, []);

  const resume = useCallback(
    (run: Run) => {
      const name = run.params?.name;
      if (typeof name !== "string") return Promise.resolve(null);
      let task = tasks.current.get(name);
      if (!task) {
        task = {
          name,
          label: "Your account",
          watching: false,
          phase: run.kind === "integrations-check" ? "checking" : "signing-in",
        };
        const entry = task;
        if (run.kind === "integrations-login")
          entry.flow = browserLogin({
            label: entry.label,
            name,
            onPhase: (phase) => {
              entry.phase = phase;
              if (mounted.current) setBusy([...tasks.current.keys()]);
            },
          });
        tasks.current.set(name, task);
        setBusy([...tasks.current.keys()]);
      }
      return follow(task, run);
    },
    [follow],
  );

  async function start(
    kind: string,
    params: Record<string, unknown>,
    options?: BrowserLoginOptions,
  ) {
    const name = params.name;
    if (typeof name !== "string" || tasks.current.has(name)) {
      options?.popup?.close();
      return null;
    }
    const task: ConnectionTask = {
      name,
      label: options?.label ?? "Your account",
      watching: false,
      phase: kind === "integrations-check" ? "checking" : "signing-in",
    };
    if (kind === "integrations-login")
      task.flow = browserLogin({
        ...options,
        label: task.label,
        name,
        onPhase: (phase) => {
          task.phase = phase;
          if (mounted.current) setBusy([...tasks.current.keys()]);
        },
      });
    tasks.current.set(name, task);
    setBusy([...tasks.current.keys()]);
    try {
      return await follow(
        task,
        await api<Run>("/api/runs", json("POST", { kind, params })),
      );
    } catch {
      task.flow?.cancel();
      tasks.current.delete(name);
      if (mounted.current) {
        setBusy([...tasks.current.keys()]);
        toast.add({
          description: `Couldn’t connect to ${task.label}. Try again.`,
          type: "error",
          timeout: 0,
        });
      }
      return null;
    }
  }
  return {
    start,
    resume,
    isBusy: (name: string) => busy.includes(name),
    phase: (name: string) => tasks.current.get(name)?.phase,
  };
}
