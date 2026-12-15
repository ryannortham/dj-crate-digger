import { MobilePanel, ScreenHeading, ScreenTabs } from "@/components/screen";
import { LoadingTransition } from "@/components/loading-transition";
import { pushTab, useTabBack } from "@/hooks/use-phone-navigation";
import { ChevronDown, Download } from "lucide-react";
import {
  useAppendStagger,
  useInfiniteScroll,
} from "@/hooks/use-infinite-scroll";
import { filterControlsDisabled } from "@/lib/filters";
import { Skeleton } from "@/components/ui/skeleton";
import { ArtworkMural } from "@/components/artwork-mural";
import { Accordion } from "@/components/ui/accordion";
import { InspectorSection } from "@/components/inspector-section";
import { artworkUrl } from "@/components/artwork";
import { useScreenTransition } from "@/components/screen-transition";
import { EmptyState, RetryState } from "@/components/empty-state";
import {
  useCallback,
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
  LibraryTrackSkeleton,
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
function flattenPages(data: InfiniteData<DownloadPage> | undefined) {
  if (!data) return undefined;
  return {
    items: data.pages.flatMap((page) => page.items),
    unavailable: data.pages[0]?.unavailable,
  };
}
function useSelectedJobs(chosen: string | null, jobs: DownloadJob[]) {
  const detail = useQuery({
    queryKey: ["downloads", "job", chosen],
    enabled: !!chosen && !jobs.some((job) => job.id === chosen),
    queryFn: () => api<DownloadJob>(`/api/downloads/${chosen}`),
  });
  return detail.data ? [detail.data, ...jobs] : jobs;
}
function useProgressJobs(
  jobs: DownloadJob[],
  chosen: string | null,
  inlineHistory: boolean,
) {
  const selected = useSelectedJobs(inlineHistory ? null : chosen, jobs);
  if (inlineHistory) return jobs.filter(activeDownload);
  const pending = selected.filter(
    (j) => activeDownload(j) || attentionDownload(j),
  );
  const chosenJob = selected.find((j) => j.id === chosen);
  if (chosenJob && !pending.some((j) => j.id === chosenJob.id))
    return [chosenJob, ...pending];
  return pending;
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

export function Downloads({
  onPanelHidden,
  sidebarTarget,
  mobile,
  play,
  select,
  onConnections,
  onPerson,
}: {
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
  const [highlighted, setHighlighted] = useState<number | null>(null);
  const selectTab = useCallback((value: string) => {
    setTab(value);
    setHighlighted(null);
  }, []);
  const commitTab = useScreenTransition(tab, selectTab);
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
  const requestedTab = useRef(tab);
  useTabBack("downloads", "on-deck", (value) => {
    requestedTab.current = value;
    commitTab(value);
  });
  async function changeTab(value: string) {
    requestedTab.current = value;
    if (value === tab) return;
    try {
      await queryClient.ensureInfiniteQueryData(tabQuery(value));
    } catch {
      // Commit the destination's error state so its Retry control stays available.
    }
    if (requestedTab.current !== value) return;
    commitTab(value);
    const params = new URLSearchParams(location.search);
    params.set("tab", value === "history" ? "history" : "queue");
    pushTab(params);
  }
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  const data = flattenPages(query.data);
  const tracks = (data?.items ?? []).map((item) => downloadTrack(item, tab));
  const downloadScope = `${tab}:${params}`;
  const enterDelay = useAppendStagger(tracks.length, downloadScope);
  useInfiniteScroll(sentinel, {
    scope: downloadScope,
    hasNextPage,
    isFetching,
    isError,
    onLoad: fetchNextPage,
    waitForScroll: waitForDownloadScroll(data),
  });
  const [submitting, setSubmitting] = useState(false);
  const [chosen, setChosen] = useState<string | null>(null);
  const inlineHistory = mobile && tab === "history";
  const shown = useProgressJobs(jobs, chosen, inlineHistory);
  async function action(job: DownloadJob, kind: "retry" | "cancel") {
    try {
      await mutateDownload(job.id, kind);
    } catch (error) {
      showErrorToast(error as Error, { title: `Couldn’t ${kind} download` });
    }
  }
  const total = query.data?.pages[0]?.total ?? 0;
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
        if (job && !mobile) setChosen(job.id);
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
      !!data?.unavailable
    );
  }
  const showOverview = needsOverview();
  useLayoutEffect(() => {
    onPanelHidden(!showOverview);
    return () => onPanelHidden(false);
  }, [showOverview, onPanelHidden]);
  const progress = showOverview && (
    <DownloadProgress
      mobile={mobile}
      tracks={tracks}
      ready={
        tracks.filter((track) => "downloadable" in track && track.downloadable)
          .length
      }
      total={total}
      tab={tab}
      loading={query.isPending}
      unavailable={data?.unavailable}
      submitting={submitting}
      download={() => void downloadQueue()}
      shown={shown}
      connection={connection}
      onConnections={onConnections}
      action={action}
    />
  );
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
              />
            </FilterPanel>
            <ScreenTabs aria-label="Downloads" id="downloads-tabs">
              <TabsTrigger
                value="on-deck"
                onMouseDown={() => {
                  requestedTab.current = "on-deck";
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ")
                    requestedTab.current = "on-deck";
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
                onMouseDown={() => {
                  requestedTab.current = "history";
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ")
                    requestedTab.current = "history";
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
      </WorkspaceHeader>
      {mobile && progress}
      <TabsContent value={tab} id="workspace" className="downloads-list">
        <LoadingTransition
          page={!shown.length}
          loading={query.isPending}
          fallback={
            <LibraryTrackSkeleton
              mobile={mobile}
              dateHeading="Reviewed"
              actionHeading=""
            />
          }
        >
          {query.isError && !data?.items.length ? (
            <RetryState retry={() => void query.refetch()} />
          ) : !data?.items.length ? (
            <EmptyState>
              <p>{emptyMessage(tab, params)}</p>
            </EmptyState>
          ) : (
            <MobilePanel variant="stack">
              <LibraryTrackHeading
                mobile={mobile}
                dateHeading="Reviewed"
                actionHeading=""
              />
              {data.items.map((item, index) => {
                const history = tab === "history" ? (item as HistoryJob) : null;
                const track = tracks[index];
                const readyTrack = item as ReadyTrack;
                const { live } = rowState(history, readyTrack, jobs);
                const expanded = mobile && !!live && live.id === chosen;
                const selectTrack = () => {
                  setHighlighted(track.track_id);
                  select(track, tracks);
                  if (!mobile && live) setChosen(live.id);
                };
                return (
                  <LibraryTrackRow
                    key={history?.id ?? track.track_id}
                    mobile={mobile}
                    track={track}
                    index={index}
                    enterDelay={enterDelay(index)}
                    selected={highlighted === track.track_id}
                    onSelect={selectTrack}
                    showVerdict={false}
                    onPlay={() => {
                      setHighlighted(track.track_id);
                      play(track, tracks);
                    }}
                    onPerson={onPerson}
                    secondary={
                      <div className="last-seen">
                        {track.reviewed_at
                          ? new Date(track.reviewed_at).toLocaleDateString(
                              "en-GB",
                            )
                          : "—"}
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
                          onClick={() => setChosen(expanded ? null : live.id)}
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
          )}
        </LoadingTransition>
        <DownloadPagination mobile={mobile} query={query} sentinel={sentinel} />
      </TabsContent>
      {!mobile && sidebarTarget && createPortal(progress, sidebarTarget)}
    </Tabs>
  );
}

function DownloadPagination({
  mobile,
  query,
  sentinel,
}: {
  mobile: boolean;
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
      {query.isFetchingNextPage && (
        <div className={mobile ? "mt-[var(--item-inset)]" : "mt-1"}>
          <LibraryTrackSkeleton
            mobile={mobile}
            count={mobile ? 1 : 2}
            showHeading={false}
            label="Loading more tracks"
            dateHeading="Reviewed"
            actionHeading=""
          />
        </div>
      )}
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
    <div className="dig-panel-controls">
      {mobile &&
        (loading ? (
          <Skeleton aria-label="Loading track count" className="h-5 w-20" />
        ) : (
          <span className="text-sm text-muted-foreground">
            {queueSummary(total, ready, complete && !unavailable)}
          </span>
        ))}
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
  mobile,
  tracks,
  ready,
  total,
  tab,
  loading,
  unavailable,
  submitting,
  download,
  shown,
  connection,
  onConnections,
  action,
}: JobActions &
  QueueControlProps & {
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
  const complete = tracks.length >= total;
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
            <header className="detail-heading dig-run-heading">
              <ArtworkMural
                seed={`downloads:${tab}`}
                items={covers.map(({ track, url }) => ({
                  id: url,
                  name: track.title,
                  image: { url },
                }))}
              />
              <div className="detail-identity">
                <h2>{title}</h2>
                <p className="text-sm text-muted-foreground">
                  {tab === "history"
                    ? "Your download history."
                    : "Download tracks to your collection."}
                </p>
              </div>
            </header>
            <dl className="dig-run-counts">
              <div className={activeCount ? undefined : "col-span-2"}>
                <dt>
                  {loading ? (
                    <Skeleton
                      aria-hidden="true"
                      className="mx-auto my-1 h-3 w-10"
                    />
                  ) : (
                    "Tracks"
                  )}
                </dt>
                <dd aria-busy={loading}>
                  {loading ? (
                    <Skeleton
                      aria-label="Loading track count"
                      className="mx-auto h-8 w-12"
                    />
                  ) : (
                    total
                  )}
                </dd>
              </div>
              {activeCount > 0 && (
                <div>
                  <dt>Active</dt>
                  <dd>{activeCount}</dd>
                </div>
              )}
            </dl>
          </>
        )}
        {tab !== "history" && (
          <QueueControls
            mobile={mobile}
            total={total}
            ready={ready}
            complete={complete}
            unavailable={unavailable}
            loading={loading}
            submitting={submitting}
            download={download}
          />
        )}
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
            <Accordion
              key={mobile ? "phone" : "sidebar"}
              type="multiple"
              defaultValue={mobile ? [] : ["Download progress"]}
              className="dig-completion-sections"
            >
              <InspectorSection
                panel
                title="Download progress"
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
              </InspectorSection>
            </Accordion>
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
      className={
        inline ? "download-details space-y-3" : "space-y-3 border-b pb-4"
      }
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
