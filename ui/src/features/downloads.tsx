import { pushTab, useTabBack } from "@/hooks/use-phone-navigation";
import { ChevronDown } from "lucide-react";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { filterControlsDisabled } from "@/lib/filters";
import { Skeleton } from "@/components/ui/skeleton";
import { ArtworkMural } from "@/components/artwork-mural";
import { Accordion } from "@/components/ui/accordion";
import { InspectorSection } from "@/components/inspector-section";
import { artworkUrl } from "@/components/artwork";
import { useScreenTransition } from "@/components/screen-transition";
import { EmptyState, RetryState } from "@/components/empty-state";
import {
  Fragment,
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
import { api } from "@/lib/api";
import type { Track } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Collapsible } from "@/components/ui/collapsible";
import {
  MobileSettingsButton,
  WorkspaceHeader,
} from "@/components/workspace-panel";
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
import { Artwork } from "@/components/artwork";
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
function downloadQuery(tab: string, params: string) {
  return infiniteQueryOptions({
    queryKey: ["downloads", tab, params],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      api<DownloadPage>(
        `/api/downloads?tab=${tab}&limit=50&offset=${pageParam}&${params}`,
      ),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce(
        (total, page) => total + page.items.length,
        0,
      );
      return last.items.length && loaded < last.total ? loaded : undefined;
    },
  });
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
  useInfiniteScroll(sentinel, {
    scope: `${tab}:${params}`,
    hasNextPage,
    isFetching,
    isError,
    onLoad: fetchNextPage,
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
  const tracks = (data?.items ?? []).map((item) => downloadTrack(item, tab));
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
        if (job) setChosen(job.id);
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
            <div className="page-heading">
              <h1 id="heading">
                {mobile ? "Downloads" : tab === "history" ? "History" : "Queue"}
              </h1>
              <MobileSettingsButton />
            </div>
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
            <TabsList aria-label="Downloads" id="downloads-tabs">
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
            </TabsList>
          </header>
        </Collapsible>
      </WorkspaceHeader>
      {mobile && progress}
      <TabsContent value={tab} id="workspace" className="downloads-list">
        {query.isPending ? (
          <LibraryTrackSkeleton dateHeading="Reviewed" actionHeading="" />
        ) : query.isError && !data?.items.length ? (
          <RetryState retry={() => void query.refetch()} />
        ) : !data?.items.length ? (
          <EmptyState>
            <p>{emptyMessage(tab, params)}</p>
          </EmptyState>
        ) : (
          <>
            <LibraryTrackHeading dateHeading="Reviewed" actionHeading="" />
            {data.items.map((item, index) => {
              const history = tab === "history" ? (item as HistoryJob) : null;
              const track = tracks[index];
              const readyTrack = item as ReadyTrack;
              const { live } = rowState(history, readyTrack, jobs);
              const expanded = !!history && history.id === chosen;
              const toggleHistory = () => {
                if (history) setChosen(expanded ? null : history.id);
              };
              return (
                <Fragment key={history?.id ?? track.track_id}>
                  <LibraryTrackRow
                    track={track}
                    index={index}
                    selected={highlighted === track.track_id}
                    onSelect={() => {
                      setHighlighted(track.track_id);
                      select(track, tracks);
                      if (!mobile && live) setChosen(live.id);
                    }}
                    onPlay={() => {
                      setHighlighted(track.track_id);
                      play(track, tracks);
                    }}
                    onPerson={onPerson}
                    cover={
                      <Artwork
                        name={track.title}
                        url={
                          (track.links ?? track.facts?.links ?? []).find(
                            (link) => link.artwork_url,
                          )?.artwork_url
                        }
                        className="row-cover"
                      />
                    }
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
                      inlineHistory && history ? (
                        <Button
                          variant="ghost"
                          className="download-status"
                          aria-expanded={expanded}
                          aria-label={`${track.title} · ${statusLabels[history.status]}`}
                          onClick={toggleHistory}
                        >
                          {statusLabels[history.status]}
                          <ChevronDown
                            className={expanded ? "rotate-180" : undefined}
                          />
                        </Button>
                      ) : mobile && live ? (
                        <span className="download-status">
                          {statusLabels[live.status]}
                        </span>
                      ) : null
                    }
                  />
                  {inlineHistory && history && expanded && (
                    <DownloadDetails
                      job={history}
                      action={action}
                      onConnections={onConnections}
                    />
                  )}
                </Fragment>
              );
            })}
          </>
        )}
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
      {query.isFetchingNextPage && (
        <LibraryTrackSkeleton dateHeading="Reviewed" actionHeading="" />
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
            {total} {total === 1 ? "track" : "tracks"}
            {!unavailable && (
              <span className="block text-foreground">
                {ready} ready{!complete && " so far"}
              </span>
            )}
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
        {submitting
          ? "Queuing…"
          : total > 500
            ? "Download next 500"
            : mobile
              ? complete
                ? ready === 1
                  ? "Download 1 track"
                  : "Download all " + ready
                : "Download all ready"
              : "Download tracks"}
      </Button>
    </div>
  );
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
  if (mobile && tab === "history" && !activeCount && !submitting) return null;
  return (
    <section className="dig-run-panel" aria-label="Downloads overview">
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
        {(submitting || shown.length > 0) && (
          <Accordion
            type="multiple"
            defaultValue={["Download progress"]}
            className="dig-completion-sections"
          >
            <InspectorSection title="Download progress">
              {shown.length > 0 && connection !== "live" && (
                <p role="status">Reconnecting… Downloads continue.</p>
              )}
              {!shown.length && (
                <p className="text-muted-foreground">Queuing downloads…</p>
              )}
              {shown.map((job) => (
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
    track.download;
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
}: JobActions & { job: DownloadJob }) {
  return (
    <article className="space-y-3 border-b pb-4">
      <h3 className="font-medium">
        {job.artist ? `${job.artist} — ${job.title}` : `Track ${job.track_id}`}
      </h3>
      <p className="text-sm text-muted-foreground">
        {statusLabels[job.status]}{" "}
      </p>
      {job.status !== "queued" && <RunTrace run={downloadRun(job)} />}
      {!!job.detail.transfer && job.status === "running" && (
        <p className="text-sm">
          {job.detail.transfer.total_bytes
            ? `${Math.min(100, Math.round((job.detail.transfer.bytes / job.detail.transfer.total_bytes) * 100))}% received`
            : `${(job.detail.transfer.bytes / 1_000_000).toFixed(1)} MB received`}
        </p>
      )}
      <div className="flex gap-2">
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
    </article>
  );
}
