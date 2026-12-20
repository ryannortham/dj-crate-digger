import { providerLabel } from "@/lib/providers";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, json, readStorage, writeStorage, queryClient } from "@/lib/api";
import { toast } from "@/components/ui/toast";
import { streamDownloads, type DownloadMessage } from "@/lib/download-stream";
import type { Run, RunStage } from "@/lib/types";

interface DownloadAudio {
  path?: string;
  duration?: number;
  size?: number;
  codec_name?: string;
  sample_rate?: string;
}

export interface DownloadJob {
  id: string;
  track_id: number;
  provider: string;
  external_id: string;
  status:
    "queued" | "running" | "blocked" | "failed" | "cancelled" | "succeeded";
  stage: string;
  revision: number;
  attempts?: number;
  created_at: string;
  finished_at?: string;
  artist?: string;
  title?: string;
  error?: string;
  detail: {
    stages?: Record<
      string,
      { status: RunStage["status"]; started_at?: string; finished_at?: string }
    >;
    transfer?: { bytes: number; total_bytes?: number };
    download?: { provider?: string };
    verify_download?: DownloadAudio;
    import?: { path: string; genre?: { label?: string }; committed?: boolean };
    verify_import?: DownloadAudio;
  };
}
interface State {
  jobs: DownloadJob[];
  connection: string;
  enabled: boolean;
  loaded?: boolean;
}
const Context = createContext<State>({
  jobs: [],
  connection: "connecting",
  enabled: false,
});
// Keep live traces immediate. Batch list changes and wait for any pending
// page before refreshing, so a burst cannot cancel and restart the same read.
function coalescedRefresh(queryKey: string[]) {
  let queued = false;
  return () => {
    if (queued) return;
    queued = true;
    setTimeout(() => {
      const pending = queryClient
        .getQueryCache()
        .findAll({ queryKey, fetchStatus: "fetching" });
      const reads = pending
        .map((query) => query.promise)
        .filter((read) => read !== undefined);
      void Promise.allSettled(reads).then(() => {
        queued = false;
        void queryClient.invalidateQueries(
          { queryKey },
          { cancelRefetch: false },
        );
      });
    }, 300);
  };
}
const refreshDownloads = coalescedRefresh(["downloads"]);
const refreshActivity = coalescedRefresh(["runs", "activity"]);
const refreshRun = coalescedRefresh(["run"]);

export function DownloadsProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<State>({
    jobs: [],
    connection: "connecting",
    enabled: false,
  });
  const [checkConfig, setCheckConfig] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    // The stream normally supplies the setting with its first snapshot. Keep
    // navigation available when a proxy buffers the stream or it disconnects.
    const fallback = setTimeout(() => setCheckConfig(true), 2000);
    let cursor = "";
    let delay = 1000;
    let wake: (() => void) | undefined;
    const abort = () => wake?.();
    controller.signal.addEventListener("abort", abort);
    const summaries = new Map<string, Pick<DownloadJob, "status" | "stage">>();
    const update = (message: DownloadMessage) => {
      if (message.enabled !== undefined) {
        clearTimeout(fallback);
        queryClient.setQueryData(["downloads-enabled"], message.enabled);
      }
      const job = message.job;
      const previousJob = job && summaries.get(job.id);
      // The initial snapshot accompanies a fresh list request. Only a
      // reconnect with a newer cursor needs to refresh those pages.
      const refresh = message.jobs
        ? !!cursor && message.cursor !== cursor
        : !!job && previousJob?.status !== job.status;
      if (message.jobs) {
        summaries.clear();
        for (const item of message.jobs) summaries.set(item.id, item);
      }
      if (job) summaries.set(job.id, job);
      cursor = message.cursor;
      setState((previous) => {
        const jobs = message.jobs ?? [...previous.jobs];
        if (message.job) {
          const index = jobs.findIndex((j) => j.id === message.job!.id);
          if (index < 0) jobs.unshift(message.job);
          else if (jobs[index].revision < message.job.revision)
            jobs[index] = message.job;
        }
        return {
          jobs,
          connection: "live",
          enabled: message.enabled ?? previous.enabled,
        };
      });
      if (refresh) refreshDownloads();
      if (refresh || (job && previousJob?.stage !== job.stage)) {
        refreshActivity();
        refreshRun();
      }
    };
    async function listen() {
      while (!controller.signal.aborted) {
        try {
          await streamDownloads(cursor, controller.signal, (message) => {
            delay = 1000;
            update(message);
          });
          return;
        } catch {
          if (controller.signal.aborted) return;
          if (queryClient.getQueryData(["downloads-enabled"]) === undefined)
            setCheckConfig(true);
          setState((previous) => ({ ...previous, connection: "reconnecting" }));
          await new Promise<void>((resolve) => {
            const timer = setTimeout(resolve, delay);
            wake = () => {
              clearTimeout(timer);
              resolve();
            };
          });
          wake = undefined;
          delay = Math.min(delay * 2, 15000);
        }
      }
    }
    void listen();
    return () => {
      clearTimeout(fallback);
      controller.abort();
    };
  }, []);
  const enabledQuery = useQuery({
    queryKey: ["downloads-enabled"],
    enabled: checkConfig,
    queryFn: async () => {
      const rows =
        await api<import("@/lib/types").Integration[]>("/api/integrations");
      return rows.some((row) =>
        row.fields?.some(
          (field) =>
            field.key === "acquisition.enabled" && field.value === true,
        ),
      );
    },
  });
  return (
    <Context.Provider
      value={{
        ...state,
        enabled: enabledQuery.data ?? state.enabled,
        loaded: enabledQuery.isSuccess,
      }}
    >
      {children}
    </Context.Provider>
  );
}
export function useDownloads() {
  return useContext(Context);
}
export const activeDownload = (job: DownloadJob) =>
  ["queued", "running"].includes(job.status);
export const attentionDownload = (job: DownloadJob) =>
  ["failed", "blocked"].includes(job.status);

function audioSummary(audio: DownloadAudio | undefined) {
  if (!audio) return "";
  return [
    audio.codec_name?.toUpperCase(),
    audio.sample_rate ? `${Number(audio.sample_rate) / 1000} kHz` : "",
    audio.size ? `${(audio.size / 1_000_000).toFixed(1)} MB` : "",
    audio.duration
      ? `${Math.floor(audio.duration / 60)}:${String(Math.round(audio.duration % 60)).padStart(2, "0")}`
      : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

function downloadStageDetail(job: DownloadJob, key: string) {
  const provider = providerLabel(job.provider);
  if (key === "download" && job.stage === key && attentionDownload(job))
    return job.error || `The transfer from ${provider} did not finish.`;
  if (key === "download")
    return job.detail.download
      ? `Received audio from ${provider}${job.detail.verify_download?.size ? ` · ${(job.detail.verify_download.size / 1_000_000).toFixed(1)} MB` : ""}.`
      : `Receiving audio from ${provider}.`;
  if (key === "verify_download")
    return job.detail.verify_download
      ? `${audioSummary(job.detail.verify_download)}. Audio decoded successfully and matched the expected duration.`
      : "Checking the downloaded audio can be decoded and matches the expected duration.";
  if (key === "import")
    return job.detail.import
      ? `Saved to ${job.detail.import.path}`
      : "Applying your track genre and saving the tagged file to your download location.";
  return job.detail.verify_import
    ? `${audioSummary(job.detail.verify_import)}. Saved file verified at the download location.`
    : "Checking the saved file and its tags at your download location.";
}

export function downloadRun(job: DownloadJob): Run {
  const names = [
    "Downloading",
    "Checking audio",
    "Importing and tagging",
    "Checking library file",
  ];
  const keys = ["download", "verify_download", "import", "verify_import"];
  const start = Date.parse(job.created_at);
  const stages: RunStage[] = keys.map((key, i) => {
    const saved = job.detail.stages?.[key];
    return {
      id: `acquisition:${key}`,
      name: names[i],
      status:
        key === job.stage && attentionDownload(job)
          ? job.status === "blocked"
            ? "blocked"
            : "failed"
          : (saved?.status ?? "pending"),
      started_elapsed: saved?.started_at
        ? (Date.parse(saved.started_at) - start) / 1000
        : undefined,
      finished_elapsed: saved?.finished_at
        ? (Date.parse(saved.finished_at) - start) / 1000
        : undefined,
      detail: downloadStageDetail(job, key),
      genre: key === "import" ? job.detail.import?.genre?.label : undefined,
      error: key === job.stage && key !== "download" ? job.error : undefined,
    };
  });
  return {
    id: 0,
    kind: "downloads-add",
    status:
      job.status === "succeeded"
        ? "done"
        : job.status === "queued" || job.status === "running"
          ? "running"
          : job.status === "blocked"
            ? "blocked"
            : "failed",
    started_at: job.created_at,
    finished_at: job.finished_at,
    result: { download: job },
    progress: { stages, sequence: job.revision },
  } as Run;
}

function downloadRequestKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (value) =>
    value.toString(16).padStart(2, "0"),
  ).join("");
}
function pendingRequestKey(storageKey: string) {
  const saved = readStorage(storageKey);
  if (/^[a-f0-9]{32}$/.test(saved)) return saved;
  const key = downloadRequestKey();
  writeStorage(storageKey, key);
  return key;
}
function clearPendingRequest(storageKey: string) {
  try {
    localStorage.removeItem(storageKey);
  } catch {
    /* Storage can be unavailable in private browsing. */
  }
}
export async function mutateDownload(
  jobId: string,
  action: "retry" | "cancel",
) {
  const storageKey = `download-mutation:${jobId}:${action}`;
  const result = await api<DownloadJob>(
    `/api/downloads/${jobId}/${action}`,
    json("POST", { request_key: pendingRequestKey(storageKey) }),
  );
  clearPendingRequest(storageKey);
  refreshDownloads();
  return result;
}
export async function submitDownloads(trackIds: number[], again = false) {
  const signature = JSON.stringify({ track_ids: trackIds, again });
  const storageKey = `download-request:${signature}`;
  const key = pendingRequestKey(storageKey);
  const result = await api<{
    items: { job?: DownloadJob; reason?: string; existing?: boolean }[];
  }>(
    "/api/downloads",
    json("POST", { track_ids: trackIds, request_key: key, again }),
  );
  clearPendingRequest(storageKey);
  refreshDownloads();
  const accepted = result.items.filter(
    (item) => item.job && !item.existing,
  ).length;
  const skipped = result.items.length - accepted;
  toast.add({
    description: `${accepted} queued${skipped ? ` · ${skipped} skipped or unavailable` : ""}`,
    type: "success",
    timeout: 5000,
  });
  return result;
}

export function DownloadsToast({
  visible,
  open,
}: {
  visible: boolean;
  open: () => void;
}) {
  const { jobs } = useDownloads();
  const current = useRef<string | null>(null);
  const observed = useRef<Set<string>>(new Set());
  useEffect(() => {
    const active = jobs.filter(activeDownload);
    for (const job of active) observed.current.add(job.id);
    // Navigation carries live progress. Only announce a finished batch away
    // from Downloads, without replaying it when leaving the page.
    if (visible || active.length) {
      if (!active.length) observed.current.clear();
      if (current.current) toast.close(current.current);
      current.current = null;
      return;
    }
    const tracked = jobs.filter((job) => observed.current.has(job.id));
    if (!tracked.length) return;
    const errors = tracked.filter(attentionDownload).length;
    const complete = tracked.filter((job) => job.status === "succeeded").length;
    const options = {
      description: errors
        ? `${complete} downloaded · ${errors} ${errors === 1 ? "needs" : "need"} attention`
        : `${complete} ${complete === 1 ? "track" : "tracks"} downloaded`,
      type: errors ? "warning" : "success",
      timeout: errors ? 8000 : 5000,
      actionProps: {
        className: "download-notice-action",
        children: "View",
        "aria-label": "View downloads",
        onClick: open,
      },
    };
    current.current = toast.add(options);
    observed.current.clear();
  }, [jobs, visible, open]);
  useEffect(
    () => () => {
      if (current.current) toast.close(current.current);
    },
    [],
  );
  return null;
}
