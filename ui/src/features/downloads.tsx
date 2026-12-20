import { ListLoading } from "@/components/shared";
import { MobilePanel, ScreenHeading, ScreenTabs } from "@/components/screen";
import { LoadingTransition } from "@/components/loading-transition";
import { pushTab, useTabBack } from "@/hooks/use-phone-navigation";
import { ChevronDown, Download } from "lucide-react";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { filterControlsDisabled } from "@/lib/filters";
import { Skeleton } from "@/components/ui/skeleton";
import { ArtworkMural } from "@/components/artwork-mural";
import {
  ProgressCounts,
  ProgressHeading,
  ProgressSections,
} from "@/components/progress-panel";
import { artworkUrl } from "@/components/artwork";
import { useScreenTransition } from "@/components/screen-transition";
import { EmptyState, RetryState } from "@/components/empty-state";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import {
  useInfiniteQuery,
  useQueryClient,
  infiniteQueryOptions,
  useQuery,
  type InfiniteData,
  type UseInfiniteQueryResult,
} from "@tanstack/react-query";
import { api, queryClient } from "@/lib/api";
import type { Track } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Tabs, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Collapsible } from "@/components/ui/collapsible";
import { WorkspaceHeader } from "@/components/workspace-panel";
import {
  LibraryTrackRow,
  LibraryTrackHeading,
} from "@/components/library-track-row";
import {
  TrackFilterSearch,
  TrackFilters,
  trackFilterParams,
  useDownloadFilters,
} from "./track-filters";
import { FilterPanel } from "@/components/filters";
import { useFilterWorkflow } from "@/hooks/use-filter-workflow";
import { RunTrace } from "./run-trace";
import { showErrorToast } from "@/components/error-toast";
import {
  useDownloads,
  downloadRun,
  mutateDownload,
  submitDownloads,
  activeDownload,
  attentionDownload,
  type DownloadJob,
} from "./downloads-state";

type HistoryJob = DownloadJob & { track?: Track };
type ReadyTrack = Track & {
  downloadable: boolean;
  download_reason?: string;
  download?: DownloadJob;
};
interface DownloadPage {
  items: (ReadyTrack | HistoryJob)[];
  total: number;
  failed?: number;
  unavailable?: string;
}
const initialDownloadSize = 15;
const continuationDownloadSize = 25;

function waitForDownloadScroll(data?: { items: unknown[] }) {
  return (data?.items.length ?? 0) <= initialDownloadSize;
}

export function downloadQuery(tab: string, params: string) {
  return infiniteQueryOptions({
    queryKey: ["downloads", tab, params],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const limit =
        pageParam === 0 ? initialDownloadSize : continuationDownloadSize;
      return api<DownloadPage>(
        `/api/downloads?tab=${tab}&limit=${limit}&offset=${pageParam}&${params}`,
      );
    },
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce(
        (total, page) => total + page.items.length,
        0,
      );
      return last.items.length && loaded < last.total ? loaded : undefined;
    },
  });
}

export function prefetchDownloads(tab = "on-deck") {
  return queryClient.prefetchInfiniteQuery(downloadQuery(tab, ""));
}
function flattenPages(
  data: InfiniteData<DownloadPage> | undefined,
): DownloadPage {
  if (!data) return { items: [], total: 0 };
  return {
    ...data.pages[0],
    items: data.pages.flatMap((page) => page.items),
  };
}
function useSelectedJobs(chosen: string | null, jobs: DownloadJob[]) {
  const detail = useQuery({
    queryKey: ["downloads", "job", chosen],
    enabled: !!chosen && !jobs.some((job) => job.id === chosen),
    queryFn: () => api<DownloadJob>(`/api/downloads/${chosen}`),
  });
  return detail.data && !jobs.some((job) => job.id === chosen)
    ? [detail.data, ...jobs]
    : jobs;
}
function useProgressJobs(
  jobs: DownloadJob[],
  chosen: string | null,
  inlineHistory: boolean,
) {
  const selected = useSelectedJobs(inlineHistory ? null : chosen, jobs);
  if (inlineHistory) return jobs.filter(activeDownload);
  const pending = selected.filter(
    (j) => j.id !== chosen && (activeDownload(j) || attentionDownload(j)),
  );
  const chosenJob = selected.find((j) => j.id === chosen);
  return chosenJob ? [chosenJob, ...pending] : pending;
}
function useDownloadView(tab: string, mobile: boolean) {
  const [queueFilters, setQueueFilters] = useDownloadFilters();
  const [historyFilters, setHistoryFilters] = useDownloadFilters(true);
  const queueWorkflow = useFilterWorkflow(queueFilters);
  const historyWorkflow = useFilterWorkflow(historyFilters);
  const historyTab = tab === "history";
  const filters = historyTab ? historyFilters : queueFilters;
  const setFilters = historyTab ? setHistoryFilters : setQueueFilters;
  const workflow = historyTab ? historyWorkflow : queueWorkflow;
  const params = trackFilterParams(workflow.appliedFilters);
  const query = useInfiniteQuery(downloadQuery(tab, params));
  function tabQuery(value: string) {
    const filters = trackFilterParams(
      value === "history"
        ? historyWorkflow.appliedFilters
        : queueWorkflow.appliedFilters,
    );
    return downloadQuery(value, filters);
  }
  const controlsDisabled = filterControlsDisabled(
    query.data?.pages[0]?.total,
    filters,
    query.isPending && !(mobile && filters.length),
  );
  return {
    filters,
    setFilters,
    workflow,
    params,
    query,
    tabQuery,
    controlsDisabled,
    filterTab: historyTab
      ? ("download-history" as const)
      : ("downloads" as const),
  };
}

interface DownloadSelection {
  scope: string;
  jobId?: string;
  highlighted?: string | number;
}

// The sidebar and phone list mount in different workspaces. Keep the selection
// across layout changes and the disclosure choice for this Downloads visit.
export function useDownloadVisit(active: boolean) {
  const [selection, setSelection] = useState<DownloadSelection | null>(null);
  const [sections, setSections] = useState<string[]>();
  useEffect(() => {
    if (!active && (selection !== null || sections !== undefined)) {
      setSelection(null);
      setSections(undefined);
    }
  }, [active, selection, sections]);
  return { selection, setSelection, sections, setSections };
}

export function useDownloadProgress(
  { selection, setSelection }: ReturnType<typeof useDownloadVisit>,
  scope: string,
  history: DownloadPage["items"] | undefined,
  jobs: DownloadJob[],
  inlineHistory: boolean,
) {
  // A retry can remove a row from History even when the filters haven't changed.
  const rowId = selection?.jobId ?? selection?.highlighted;
  const current =
    selection?.scope === scope &&
    (!history || history.some((item) => "id" in item && item.id === rowId))
      ? selection
      : null;
  useEffect(() => {
    if (selection && !current) setSelection(null);
  }, [selection, current, setSelection]);
  const chosen = current?.jobId ?? null;
  const shown = useProgressJobs(jobs, chosen, inlineHistory);
  return { chosen, highlighted: current?.highlighted, shown };
}

export function Downloads({
  visit,
  onJobSelect,
  onPanelHidden,
  sidebarTarget,
  mobile,
  play,
  select,
  onConnections,
  onPerson,
}: {
  visit: ReturnType<typeof useDownloadVisit>;
  onJobSelect: () => void;
  onPanelHidden: (hidden: boolean) => void;
  sidebarTarget: HTMLElement | null;
  mobile: boolean;
  play: (track: Track, tracks: Track[]) => void;
  select: (track: Track, tracks: Track[]) => void;
  onConnections: () => void;
  onPerson: (id: number) => void;
}) {
  const [tab, setTab] = useState(() =>
    new URLSearchParams(location.search).get("tab") === "history"
      ? "history"
      : "on-deck",
  );
  const commitTab = useScreenTransition(tab, setTab);
  const {
    filters,
    setFilters,
    workflow,
    params,
    query,
    filterTab,
    tabQuery,
    controlsDisabled,
  } = useDownloadView(tab, mobile);
  const sentinel = useRef<HTMLDivElement>(null);
  const { jobs, connection } = useDownloads();
  const queryClient = useQueryClient();
  // Pointer down and focus can both request the same tab before its data
  // arrives. Only the latest request may animate and push a history entry.
  const request = useRef(0);
  function cancelTabChange() {
    request.current++;
  }
  useTabBack("downloads", "on-deck", (value) => {
    cancelTabChange();
    commitTab(value);
  });
  async function changeTab(value: string) {
    const id = ++request.current;
    if (value === tab) return;
    try {
      await queryClient.ensureInfiniteQueryData(tabQuery(value));
    } catch {
      // Commit the destination's error state so its Retry control stays available.
    }
    if (request.current !== id) return;
    commitTab(value);
    const params = new URLSearchParams(location.search);
    params.set("tab", value === "history" ? "history" : "queue");
    pushTab(params);
  }
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  const data = flattenPages(query.data);
  const tracks = data.items.map((item) => downloadTrack(item, tab));
  const downloadScope = `${tab}:${params}`;
  useInfiniteScroll(sentinel, {
    scope: downloadScope,
    hasNextPage,
    isFetching,
    isError,
    onLoad: fetchNextPage,
    waitForScroll: waitForDownloadScroll(data),
  });
  const [submitting, setSubmitting] = useState(false);
  const { selection, setSelection, sections, setSections } = visit;
  const { chosen, highlighted, shown } = useDownloadProgress(
    visit,
    downloadScope,
    tab === "history" && !query.isPending ? data.items : undefined,
    jobs,
    mobile && tab === "history",
  );
  const firstJob = shown[0]?.id;
  useLayoutEffect(() => {
    if (mobile || !chosen || chosen !== firstJob || !sections?.length) return;
    // The accordion may only mount its content when the disclosure opens.
    const frame = requestAnimationFrame(() => {
      sidebarTarget
        ?.querySelector("article")
        ?.scrollIntoView({ block: "start" });
    });
    return () => cancelAnimationFrame(frame);
  }, [mobile, chosen, firstJob, sections, sidebarTarget]);
  function inspectJob() {
    setSections(["Download progress"]);
    onJobSelect();
  }
  async function action(job: DownloadJob, kind: "retry" | "cancel") {
    try {
      await mutateDownload(job.id, kind);
    } catch (error) {
      showErrorToast(error as Error, { title: `Couldn’t ${kind} download` });
    }
  }
  const { total } = data;
  async function downloadQueue() {
    if (submitting) return;
    setSubmitting(true);
    try {
      const selected: number[] = [];
      let offset = 0;
      // Read the current filtered queue, including pages not scrolled into view.
      while (selected.length < 500) {
        const page = await api<DownloadPage>(
          `/api/downloads?tab=on-deck&limit=200&offset=${offset}&${params}`,
        );
        for (const track of page.items as ReadyTrack[]) {
          if (track.downloadable && !selected.includes(track.track_id))
            selected.push(track.track_id);
          if (selected.length === 500) break;
        }
        offset += page.items.length;
        if (!page.items.length || offset >= page.total) break;
      }
      if (selected.length) {
        if (
          mobile &&
          selected.length > 1 &&
          !window.confirm(
            [
              "Download all " + selected.length + " ready tracks?",
              ...filters.map((filter) => filter.label),
            ].join("\n"),
          )
        )
          return;
        const result = await submitDownloads(selected);
        const job = result.items.find((item) => item.job)?.job;
        if (job && !mobile) {
          setSelection((current) =>
            current === selection
              ? { scope: downloadScope, jobId: job.id }
              : current,
          );
        }
      }
    } catch (error) {
      showErrorToast(error as Error, { title: "Couldn’t queue downloads" });
    } finally {
      setSubmitting(false);
    }
  }
  function needsOverview() {
    return (
      query.isPending ||
      submitting ||
      !!total ||
      !!shown.length ||
      !!data.unavailable
    );
  }
  const showOverview = needsOverview();
  useLayoutEffect(() => {
    onPanelHidden(!showOverview);
    return () => onPanelHidden(false);
  }, [showOverview, onPanelHidden]);
  const queueControls = {
    mobile,
    total,
    ready: tracks.filter(
      (track) => "downloadable" in track && track.downloadable,
    ).length,
    complete: tracks.length >= total,
    unavailable: data.unavailable,
    loading: query.isPending,
    submitting,
    download: () => void downloadQueue(),
  };
  const queueButton = showOverview && tab === "on-deck" && (
    <QueueControls {...queueControls} />
  );
  const progress = showOverview && (
    <DownloadProgress
      sections={sections}
      setSections={setSections}
      mobile={mobile}
      controls={queueButton}
      total={total}
      failed={data.failed}
      unavailable={data.unavailable}
      loading={query.isPending}
      submitting={submitting}
      tracks={tracks}
      tab={tab}
      shown={shown}
      connection={connection}
      onConnections={onConnections}
      action={action}
    />
  );
  const columns = (
    <LibraryTrackHeading
      mobile={mobile}
      dateHeading={tab === "history" ? "Outcome" : "Reviewed"}
      actionHeading=""
    />
  );
  function renderRows() {
    if (!data.items.length) {
      return query.isError ? (
        <RetryState retry={() => void query.refetch()} />
      ) : (
        <EmptyState>
          <p>{emptyMessage(tab, params)}</p>
        </EmptyState>
      );
    }
    return (
      <MobilePanel variant="stack">
        {columns}
        {data.items.map((item, index) => {
          const history = tab === "history" ? (item as HistoryJob) : null;
          const track = tracks[index];
          const readyTrack = item as ReadyTrack;
          const { live } = rowState(history, readyTrack, jobs);
          const expanded = mobile && !!live && live.id === chosen;
          const rowId = history?.id ?? track.track_id;
          const highlight = () =>
            setSelection({
              scope: downloadScope,
              highlighted: rowId,
              jobId: mobile ? (chosen ?? undefined) : live?.id,
            });
          const selectTrack = () => {
            highlight();
            if (!mobile && live) inspectJob();
            else select(track, tracks);
          };
          return (
            <LibraryTrackRow
              key={rowId}
              mobile={mobile}
              track={track}
              index={index}
              selected={highlighted === rowId}
              onSelect={selectTrack}
              showVerdict={false}
              onPlay={() => {
                highlight();
                play(track, tracks);
              }}
              onPerson={onPerson}
              secondary={
                <div className="last-seen">
                  {history ? (
                    <>
                      <span
                        className={
                          history.status === "failed"
                            ? "block font-medium text-destructive"
                            : "block font-medium text-foreground"
                        }
                      >
                        {statusLabels[history.status]}
                      </span>
                      {history.finished_at && (
                        <time dateTime={history.finished_at}>
                          {new Date(history.finished_at).toLocaleDateString(
                            "en-GB",
                          )}
                        </time>
                      )}
                    </>
                  ) : track.reviewed_at ? (
                    new Date(track.reviewed_at).toLocaleDateString("en-GB")
                  ) : (
                    "—"
                  )}
                </div>
              }
              actions={
                mobile && live ? (
                  <Button
                    variant="ghost"
                    className="download-status"
                    data-attention={attentionDownload(live)}
                    aria-expanded={expanded}
                    aria-label={`${track.title} · ${statusLabels[live.status]}`}
                    onClick={() =>
                      setSelection({
                        scope: downloadScope,
                        highlighted,
                        jobId: expanded ? undefined : live.id,
                      })
                    }
                  >
                    {transferProgress(live) ?? statusLabels[live.status]}
                    <ChevronDown
                      className={expanded ? "rotate-180" : undefined}
                    />
                  </Button>
                ) : null
              }
              footer={
                expanded && (
                  <DownloadDetails
                    inline
                    job={live}
                    action={action}
                    onConnections={onConnections}
                  />
                )
              }
            />
          );
        })}
      </MobilePanel>
    );
  }
  return (
    <Tabs
      value={tab}
      className="page-tabs downloads-view"
      onValueChange={(value) => void changeTab(value)}
    >
      <WorkspaceHeader>
        <Collapsible
          asChild
          open={workflow.enabled}
          onOpenChange={workflow.setEnabled}
        >
          <header className="page-header listening-header artist-directory-header">
            <ScreenHeading>
              {mobile ? "Downloads" : tab === "history" ? "History" : "Queue"}
            </ScreenHeading>
            <TrackFilterSearch
              key={tab}
              tab={filterTab}
              filters={filters}
              onChange={setFilters}
              enabled={workflow.enabled}
              onEnabledChange={workflow.setEnabled}
              disabled={controlsDisabled}
            />
            <FilterPanel id="track-filter-bar">
              <TrackFilters
                disabled={controlsDisabled}
                tab={filterTab}
                filters={filters}
                onChange={setFilters}
                total={total}
              />
            </FilterPanel>
            <ScreenTabs aria-label="Downloads" id="downloads-tabs">
              <TabsTrigger
                value="on-deck"
                onMouseDown={cancelTabChange}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ")
                    cancelTabChange();
                }}
                onPointerEnter={() =>
                  void queryClient.prefetchInfiniteQuery(tabQuery("on-deck"))
                }
                onFocus={() =>
                  void queryClient.prefetchInfiniteQuery(tabQuery("on-deck"))
                }
              >
                Queue
              </TabsTrigger>
              <TabsTrigger
                value="history"
                onMouseDown={cancelTabChange}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ")
                    cancelTabChange();
                }}
                onPointerEnter={() =>
                  void queryClient.prefetchInfiniteQuery(tabQuery("history"))
                }
                onFocus={() =>
                  void queryClient.prefetchInfiniteQuery(tabQuery("history"))
                }
              >
                History
              </TabsTrigger>
            </ScreenTabs>
          </header>
        </Collapsible>
        {!mobile && queueButton}
      </WorkspaceHeader>
      {mobile && progress}
      <TabsContent value={tab} id="workspace" className="downloads-list">
        <LoadingTransition
          page={mobile && !shown.length}
          cardCount={tracks.length}
          cardScope={downloadScope}
          loading={query.isPending}
          fallback={
            <>
              {columns}
              <ListLoading label="Preparing your tracks" visible={!mobile} />
            </>
          }
        >
          {renderRows()}
        </LoadingTransition>
        <DownloadPagination query={query} sentinel={sentinel} />
      </TabsContent>
      {!mobile && sidebarTarget && createPortal(progress, sidebarTarget)}
    </Tabs>
  );
}

function DownloadPagination({
  query,
  sentinel,
}: {
  query: UseInfiniteQueryResult<InfiniteData<DownloadPage>, Error>;
  sentinel: RefObject<HTMLDivElement | null>;
}) {
  return (
    <>
      <div ref={sentinel} className="h-px" aria-hidden="true" />
      {query.isFetchNextPageError && (
        <div
          role="alert"
          className="flex items-center justify-center gap-3 py-4 text-sm text-muted-foreground"
        >
          Couldn’t load more tracks.
          <Button variant="ghost" onClick={() => void query.fetchNextPage()}>
            Retry
          </Button>
        </div>
      )}
      {query.isFetchingNextPage && <ListLoading label="Loading more tracks" />}
    </>
  );
}

const statusLabels = {
  queued: "Queued",
  running: "In progress",
  blocked: "Needs attention",
  failed: "Failed",
  cancelled: "Cancelled",
  succeeded: "Complete",
};

function transferProgress(job: DownloadJob) {
  const transfer = job.detail.transfer;
  if (job.status !== "running" || job.stage !== "download" || !transfer) return;
  return transfer.total_bytes
    ? `${Math.min(100, Math.round((transfer.bytes / transfer.total_bytes) * 100))}%`
    : `${(transfer.bytes / 1_000_000).toFixed(1)} MB`;
}
type JobActions = {
  onConnections: () => void;
  action: (job: DownloadJob, kind: "retry" | "cancel") => Promise<void>;
};

type QueueControlProps = {
  mobile: boolean;
  ready: number;
  total: number;
  loading: boolean;
  unavailable?: string;
  submitting: boolean;
  download: () => void;
};

function queueSummary(total: number, ready: number, complete: boolean) {
  const count = `${total} ${total === 1 ? "track" : "tracks"}`;
  if (!complete) return count;
  if (ready === total) return `${count} ready`;
  return `${ready} of ${total} ready`;
}

function QueueControls({
  mobile,
  total,
  ready,
  complete,
  unavailable,
  loading,
  submitting,
  download,
}: QueueControlProps & { complete: boolean }) {
  return (
    <div className={mobile ? "dig-panel-controls" : "batch-actions"}>
      {loading ? (
        <Skeleton aria-label="Loading track count" className="h-5 w-20" />
      ) : (
        <span className="text-sm text-muted-foreground">
          {queueSummary(total, ready, complete && !unavailable)}
          {!mobile &&
            !complete &&
            !unavailable &&
            ready > 0 &&
            ` · ${ready} ready so far`}
        </span>
      )}
      <Button
        variant="outline"
        disabled={
          loading ||
          submitting ||
          !total ||
          !!unavailable ||
          (!ready && complete)
        }
        onClick={download}
      >
        {mobile && <Download />}
        {submitting
          ? "Queuing…"
          : total > 500
            ? "Download next 500"
            : mobile
              ? complete && ready === total && ready > 1
                ? "Download all"
                : "Download"
              : "Download tracks"}
      </Button>
    </div>
  );
}

function remainingProgress(
  shown: DownloadJob[],
  tracks: Track[],
  mobile: boolean,
  tab: string,
) {
  // On phones each visible row owns its trace. Keep other jobs reachable
  // when the user filters the list, switches tabs or has more pages to load.
  const inlineJobs = new Set(
    mobile && tab !== "history"
      ? tracks.map(
          (track) => rowState(null, track as ReadyTrack, shown).live?.id,
        )
      : [],
  );
  const remaining = shown.filter((job) => !inlineJobs.has(job.id));
  return {
    remaining,
    progressCount: mobile && remaining.length ? remaining.length : undefined,
    collapsed: mobile && tab === "history" && !remaining.length,
  };
}

function DownloadProgress({
  sections,
  setSections,
  mobile,
  tracks,
  controls,
  total,
  failed,
  tab,
  loading,
  unavailable,
  submitting,
  shown,
  connection,
  onConnections,
  action,
}: JobActions &
  Pick<ReturnType<typeof useDownloadVisit>, "sections" | "setSections"> &
  Omit<QueueControlProps, "ready" | "download"> & {
    controls: React.ReactNode;
    failed?: number;
    tracks: Track[];
    tab: string;
    shown: DownloadJob[];
    connection: string;
  }) {
  const covers = (mobile ? [] : tracks)
    .flatMap((track) => {
      const url = (track.links ?? track.facts?.links ?? []).find((link) =>
        artworkUrl(link.artwork_url),
      )?.artwork_url;
      return url ? [{ track, url }] : [];
    })
    .filter(
      (cover, index, covers) =>
        covers.findIndex((item) => item.url === cover.url) === index,
    )
    .slice(0, 16);
  const title = tab === "history" ? "History" : "Queue";
  const activeCount = shown.filter(activeDownload).length;
  const { remaining, progressCount, collapsed } = remainingProgress(
    shown,
    tracks,
    mobile,
    tab,
  );
  if (collapsed && !submitting) return null;
  return (
    <MobilePanel variant="stack" asChild>
      <section
        className="dig-run-panel"
        aria-label="Downloads overview"
        data-overview-pending={loading}
      >
        {!mobile && (
          <>
            <ProgressHeading
              title={title}
              description={
                tab === "history"
                  ? "Your download history."
                  : "Download tracks to your collection."
              }
              artwork={
                <ArtworkMural
                  seed={`downloads:${tab}`}
                  items={covers.map(({ track, url }) => ({
                    id: url,
                    name: track.title,
                    image: { url },
                  }))}
                />
              }
            />
            <ProgressCounts
              items={[
                {
                  label: total === 1 ? "Track" : "Tracks",
                  value: total,
                  loading: loading ? "Loading track count" : undefined,
                },
                ...(failed
                  ? [{ label: "Failed", value: failed }]
                  : activeCount
                    ? [{ label: "Active", value: activeCount }]
                    : []),
              ]}
            />
          </>
        )}
        {mobile && controls}
        <div className="dig-panel-content">
          {unavailable && (
            <Button variant="ghost" size="sm" onClick={onConnections}>
              Connection settings
            </Button>
          )}
          {shown.length > 0 && connection !== "live" && (
            <p role="status">Reconnecting… Downloads continue.</p>
          )}
          {(submitting || remaining.length > 0) && (
            <ProgressSections
              title="Download progress"
              value={sections ?? (mobile ? [] : ["Download progress"])}
              onValueChange={setSections}
              count={progressCount}
            >
              {!shown.length && (
                <p className="text-muted-foreground">Queuing downloads…</p>
              )}
              {remaining.map((job) => (
                <DownloadDetails
                  key={job.id}
                  job={job}
                  action={action}
                  onConnections={onConnections}
                />
              ))}
            </ProgressSections>
          )}
        </div>
      </section>
    </MobilePanel>
  );
}

function rowState(
  history: HistoryJob | null,
  track: ReadyTrack,
  jobs: DownloadJob[],
) {
  const live =
    history ??
    jobs.find(
      (job) => job.track_id === track.track_id && activeDownload(job),
    ) ??
    track.download ??
    jobs.find(
      (job) => job.track_id === track.track_id && attentionDownload(job),
    );
  return { live };
}

function downloadTrack(item: ReadyTrack | HistoryJob, tab: string): Track {
  if (tab !== "history") return item as ReadyTrack;
  return (
    (item as HistoryJob).track ?? {
      track_id: item.track_id,
      artist: item.artist ?? "",
      title: item.title ?? "",
    }
  );
}
function emptyMessage(tab: string, params: string) {
  if (params) return "No tracks match your filters.";
  return tab === "on-deck"
    ? "Tracks you like will appear here."
    : "Your download history will appear here.";
}

function DownloadDetails({
  job,
  action,
  onConnections,
  inline = false,
}: JobActions & { job: DownloadJob; inline?: boolean }) {
  const transfer = transferProgress(job);
  return (
    <article
      className={inline ? "download-details space-y-3" : "space-y-3 pb-4"}
      aria-label={
        inline ? `${job.title} · ${statusLabels[job.status]}` : undefined
      }
    >
      {!inline && (
        <>
          <h3 className="font-medium">
            {job.artist
              ? `${job.artist} — ${job.title}`
              : `Track ${job.track_id}`}
          </h3>
          <p className="text-sm text-muted-foreground">
            {statusLabels[job.status]}{" "}
          </p>
        </>
      )}
      {job.status !== "queued" && <RunTrace run={downloadRun(job)} />}
      {!inline && transfer && <p className="text-sm">{transfer} received</p>}
      {(attentionDownload(job) || activeDownload(job)) && (
        <div className="flex flex-wrap gap-2">
          {job.status === "blocked" && (
            <Button variant="ghost" size="sm" onClick={onConnections}>
              Connection settings
            </Button>
          )}
          {attentionDownload(job) && (
            <Button size="sm" onClick={() => void action(job, "retry")}>
              Retry
            </Button>
          )}
          {["queued", "running", "blocked"].includes(job.status) && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void action(job, "cancel")}
            >
              Cancel
            </Button>
          )}
        </div>
      )}
    </article>
  );
}
