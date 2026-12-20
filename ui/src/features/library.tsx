import { arrayMove } from "@dnd-kit/sortable";
import { useTrackDetail } from "@/hooks/use-track-detail";
import { MobilePanel } from "@/components/screen";
import { LoadingTransition } from "@/components/loading-transition";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import { providerLabel, providerLinksFor } from "@/lib/providers";
import { PlayingArtwork } from "@/components/artwork";
import { useMobile } from "@/hooks/use-mobile";
import { EmptyState, RetryState } from "@/components/empty-state";
import {
  LibraryTrackRow,
  LibraryTrackHeading,
} from "@/components/library-track-row";
import { useTrackFilterWorkflow, trackFilterParams } from "./track-filters";
import { Play } from "lucide-react";
import { TrackGenre } from "@/components/track-genre";
import { showErrorToast } from "@/components/error-toast";
import { ArtistLinks } from "@/components/artist-links";
import { ProviderIcon } from "@/components/provider-icon";
import { TrackListPanel } from "@/components/track-list-panel";
import { SetsPanel } from "@/components/sets-panel";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useQuery, type InfiniteData } from "@tanstack/react-query";
import {
  isPlayable,
  isQueuedTrack,
  PlayerProviderLink,
  PlaybackControls,
  primaryProviderLink,
  usePlayerLink,
} from "./playback";
import { DownloadShortcut } from "@/components/download-shortcut";
import { FeedbackActions } from "@/components/feedback-actions";
import { api, json, queryClient } from "@/lib/api";
import { dateLabel } from "@/lib/format";
import type {
  Appearance,
  Page,
  Person,
  PersonProfile,
  Queue,
  Track,
  Verdict,
  View,
} from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Hint } from "@/components/ui/tooltip";
import { Accordion } from "@/components/ui/accordion";
import { InspectorSection } from "@/components/inspector-section";
import { Cover, Portrait } from "@/components/artwork";
import {
  PlayerTrackTransition,
  TrackTransition,
} from "@/components/track-transition";
import {
  ExternalLink,
  Failure,
  ListLoading,
  Loading,
} from "@/components/shared";
import { requestArtwork } from "./artwork-loader";
import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";
import { readPlaybackSession } from "./playback-session";

export async function saveReview(id: number, verdict: Verdict | "clear") {
  const expected = verdict === "clear" ? null : verdict;
  try {
    await api(`/api/tracks/${id}/review`, json("POST", { verdict }));
    return { verdict: expected, saved: true, unknown: false };
  } catch {
    try {
      const track = await api<Track>(`/api/tracks/${id}`);
      return {
        verdict: track.review ?? null,
        saved: (track.review ?? null) === expected,
        unknown: false,
      };
    } catch {
      return { verdict: null, saved: false, unknown: true };
    }
  }
}
function randomId() {
  return (
    crypto.randomUUID?.() ||
    `${Date.now()}-${Math.random().toString(36).slice(2)}`
  );
}
function sessionId() {
  try {
    const key = "crate-digger-presentation-session";
    let value = sessionStorage.getItem(key);
    if (!value) {
      value = randomId();
      sessionStorage.setItem(key, value);
    }
    return value;
  } catch {
    return randomId();
  }
}
const presentationSession = sessionId();
const initialQueueSize = 12;
const initialReviewedSize = 15;
const continuationLibrarySize = 25;
const newScope = "queue::all";
const refillBelow = 10;
type LibraryPage = Queue & {
  scanned: number;
  exhausted: boolean;
  hidden?: number[];
  recheckOnReturn?: boolean;
};
function libraryQuery(view: View, search = "", genreId: number | null = null) {
  const queryKey = search ? ["library", view, search] : ["library", view];
  if (genreId != null) queryKey.push(`genre:${genreId}`);
  return {
    queryKey,
    queryFn: () => {
      const previous = queryClient.getQueryData<LibraryPage>(queryKey);
      return readLibraryPage(
        view,
        0,
        search,
        genreId,
        view === "queue" ? initialQueueSize : initialReviewedSize,
        previous?.recheckOnReturn ? undefined : previous,
      );
    },
  };
}
function hasLink(track: Track) {
  return !!(track?.links ?? track?.facts?.links)?.length;
}

function useSelectedTrack(
  tracks: Track[],
  selection: Track | null,
  hidden: number[] | undefined,
  detailTrack?: number,
) {
  // Back can reopen an older details page after a different row was selected.
  const visible =
    selection && hidden?.includes(selection.track_id) ? tracks[0] : selection;
  const id = detailTrack ?? visible?.track_id;
  const detail = useTrackDetail(id, true);
  const selected =
    tracks.find((track) => track.track_id === id) ??
    (visible?.track_id === id ? visible : detail.data) ??
    null;
  return { selected, detail };
}

async function readLibraryPage(
  view: View,
  offset: number,
  search = "",
  genreId: number | null = null,
  limit = continuationLibrarySize,
  previous?: LibraryPage,
): Promise<LibraryPage> {
  const filter =
    (search ? `&${search}` : "") +
    (view === "queue" && genreId != null ? `&genre_id=${genreId}` : "");
  const hidden: number[] = [];
  const now = Date.now();
  for (;;) {
    const data = await api<Queue>(
      view === "reviewed"
        ? `/api/tracks/reviewed?limit=${limit}&offset=${offset}${filter}`
        : `/api/queue?limit=${limit}&offset=${offset}${filter}`,
      view === "queue"
        ? { headers: { "X-Presentation-Session": presentationSession } }
        : {},
    );
    // Only decide visibility on admission. A lookup finishing in this visit
    // can update links and placeholders but must never remove a loaded row.
    if (view === "queue" && previous && previous.order_key === data.order_key) {
      // A background refetch (e.g. reconnecting) must also keep appended pages.
      const fresh = new Map(data.items.map((track) => [track.track_id, track]));
      return {
        ...previous,
        items: previous.items.map(
          (track) => fresh.get(track.track_id) ?? track,
        ),
      };
    }
    const items =
      view === "queue"
        ? data.items.filter((track) => {
            if (
              track?.artwork_retry_at &&
              Date.parse(track.artwork_retry_at) > now &&
              !hasLink(track)
            ) {
              hidden.push(track.track_id);
              return false;
            }
            return true;
          })
        : data.items;
    // Offsets count the server's rows, including hidden recommendations.
    const scanned = offset + data.items.length;
    const exhausted = !data.items.length || scanned >= (data.total ?? scanned);
    if (items.length || exhausted)
      return { ...data, items, scanned, exhausted, hidden };
    offset = scanned;
    limit = continuationLibrarySize;
  }
}
async function nextLibraryPage(
  current: LibraryPage,
  listView: View,
  search: string,
  genre: number | null,
) {
  const offset =
    listView === "reviewed"
      ? current.items.length
      : current.order_key
        ? current.scanned
        : 0;
  const rescanLimit = Math.min(
    200,
    current.items.length + continuationLibrarySize,
  );
  let data = await readLibraryPage(
    listView,
    offset,
    search,
    genre,
    offset ? continuationLibrarySize : rescanLimit,
  );
  // A review or new dig can reorder the entire queue. Start from its new top
  // so an unseen recommendation cannot move behind our cursor and be skipped.
  if (listView === "queue" && offset && data.order_key !== current.order_key) {
    data = await readLibraryPage(listView, 0, search, genre, rescanLimit);
  }
  const existing = new Set(current.items.map((track) => track.track_id));
  const hidden = new Set(current.hidden);
  const additions = new Map<number, Track>();
  for (;;) {
    for (const id of data.hidden ?? []) {
      if (!existing.has(id)) hidden.add(id);
    }
    for (const track of data.items) {
      hidden.delete(track.track_id);
      if (!existing.has(track.track_id)) additions.set(track.track_id, track);
    }
    if (listView !== "queue" || data.exhausted || additions.size > 0) break;
    const next = await readLibraryPage(listView, data.scanned, search, genre);
    if (data.order_key && next.order_key !== data.order_key) {
      // Publish the progress already made. The next scroll will reconcile the new order.
      break;
    }
    data = next;
  }
  return { data: { ...data, hidden: [...hidden] }, additions };
}
type PlaybackSelection = {
  track: Track;
  tracks: Track[];
  related: boolean;
  includeReviewed?: boolean;
  orderedScope?: string;
  skipped?: Set<number>;
  // Reviewed downloads and other source tracks keep their original eligibility.
  backfill?: { scope: string; sourceIds: Set<number> };
};

function hasNextPage(page?: LibraryPage) {
  return (
    !!page && !page.exhausted && page.scanned < (page.total ?? page.scanned)
  );
}

function needsRefill(tracks: Track[], selection: PlaybackSelection) {
  const index = tracks.findIndex(
    (t) => t.track_id === selection.track.track_id,
  );
  let remaining = 0;
  for (let i = index + 1; i < tracks.length; i++) {
    if (
      isQueuedTrack(tracks[i], selection.includeReviewed) &&
      ++remaining >= refillBelow
    )
      return false;
  }
  return true;
}

// A manual play order belongs to this playback session. Keep fresh metadata
// and append later pages without changing the library's ranked rows.
function inPlaybackOrder(ordered: Track[], tracks: Track[]) {
  const fresh = new Map(tracks.map((track) => [track.track_id, track]));
  const result = ordered.map((track) => {
    const current = fresh.get(track.track_id);
    fresh.delete(track.track_id);
    return current ?? track;
  });
  return result.concat([...fresh.values()]);
}

function usePlaybackTracks(
  selection: PlaybackSelection | null,
  tracks: Track[],
  scope: string,
  page?: LibraryPage,
) {
  const listScope = tracks === page?.items ? scope : undefined;
  const orderedScope = selection?.orderedScope;
  const detached = !!orderedScope && orderedScope !== listScope;
  const contextTracks = useMemo(() => {
    if (!selection) return tracks;
    if (selection.related || detached || selection.backfill)
      return selection.tracks;
    return orderedScope ? inPlaybackOrder(selection.tracks, tracks) : tracks;
  }, [selection, tracks, orderedScope, detached]);
  const lostPlaybackContext =
    !!selection &&
    !contextTracks.some((track) => track.track_id === selection.track.track_id);
  const recommendations = useQuery({
    ...libraryQuery("queue"),
    enabled: lostPlaybackContext || !!selection?.backfill,
    staleTime: 30_000,
  });
  const newTracks = recommendations.data?.items;
  const playbackTracks = useMemo(() => {
    if (!selection) return contextTracks;
    let items = contextTracks;
    if (lostPlaybackContext || selection.backfill) {
      const source = lostPlaybackContext ? [selection.track] : contextTracks;
      const seen = new Set(source.map((item) => item.track_id));
      items = source.concat(
        (newTracks ?? []).filter(
          (item) => !seen.has(item.track_id) && isQueuedTrack(item),
        ),
      );
    }
    if (!selection.skipped && !selection.backfill) return items;
    return items.filter(
      (item) =>
        !selection.skipped?.has(item.track_id) &&
        (!selection.backfill ||
          selection.backfill.sourceIds.has(item.track_id) ||
          item.track_id === selection.track.track_id ||
          isQueuedTrack(item)),
    );
  }, [contextTracks, lostPlaybackContext, newTracks, selection]);
  const playingRelated =
    lostPlaybackContext ||
    detached ||
    !!selection?.related ||
    !!selection?.backfill;
  return {
    playbackTracks,
    playingRelated,
    playbackScope: playingRelated ? undefined : listScope,
    recommendations,
  };
}
export function useLibrary(view: View, detailTrack?: number | "playing") {
  const mobile = useMobile();
  const [savedPlayback] = useState(readPlaybackSession);
  const restoredTrack = useTrackDetail(savedPlayback?.trackId);
  // A transport command follows the queue until the listener inspects a
  // recording. Keep this choice with the selection across layout changes.
  const [{ track: selection, pinned }, setSelection] = useState(() => ({
    track: readLibraryLocation(view).selected ?? null,
    pinned: false,
  }));
  const [reveal, setReveal] = useState<{
    track: Track;
    view: "queue" | "reviewed";
  } | null>(null);
  const [history, setHistory] = useState<Track[]>([]);
  const [playbackSelection, setPlaybackSelection] =
    useState<PlaybackSelection | null>(() =>
      view === "people" && selection && !savedPlayback
        ? { track: selection, tracks: [selection], related: false }
        : null,
    );
  const [pending, setPending] = useState(new Set<number>());
  const [uncertain, setUncertain] = useState(new Set<number>());
  const [append, setAppend] = useState({
    scope: "",
    loading: false,
    error: "",
  });
  const locks = useRef(new Set<number>());
  const fetching = useRef(new Set<string>());
  const listening = view === "queue" || view === "reviewed";
  const lastView = useRef<"queue" | "reviewed">("queue");
  if (listening) lastView.current = view;
  const listView = lastView.current;
  const workflow = useTrackFilterWorkflow(listView);
  const { filters, setFilters } = workflow;
  const genre = null;
  const search = trackFilterParams(workflow.appliedFilters);
  const scope = `${listView}:${search}:${genre ?? "all"}`;
  const query = useQuery({
    ...libraryQuery(listView, search, genre),
    enabled: listening,
    staleTime: (query) => (query.state.data?.recheckOnReturn ? 0 : 30_000),
    select: (page) => (page.recheckOnReturn ? undefined : page),
  });
  useEffect(() => {
    if (view !== "queue") return;
    const { queryKey } = libraryQuery(view, search, genre);
    return () => {
      // Keep the player's queue available, but don't flash unresolved rows on return.
      const page = queryClient.getQueryData<LibraryPage>(queryKey);
      if (page?.hidden?.length || page?.items.some((track) => !hasLink(track)))
        queryClient.setQueryData(queryKey, { ...page, recheckOnReturn: true });
    };
  }, [view, search, genre]);
  const tracks =
    !listening && history.length ? history : (query.data?.items ?? []);
  const { playbackTracks, playingRelated, playbackScope, recommendations } =
    usePlaybackTracks(playbackSelection, tracks, scope, query.data);
  function reorderPlayback(fromId: number, toId: number) {
    if (!playbackSelection) return;
    const index = (id: number) =>
      playbackTracks.findIndex((item) => item.track_id === id);
    const current = index(playbackSelection.track.track_id);
    const from = index(fromId);
    const to = index(toId);
    if (current < 0 || from <= current || to <= current || from === to) return;
    const orderedScope = playbackSelection.orderedScope ?? playbackScope;
    setPlaybackSelection({
      ...playbackSelection,
      tracks: arrayMove(playbackTracks, from, to),
      orderedScope,
      related: !orderedScope,
    });
  }
  function playFromQueue(track: Track) {
    if (!playbackSelection) return;
    const index = (id: number) =>
      playbackTracks.findIndex((item) => item.track_id === id);
    const from = index(playbackSelection.track.track_id);
    const to = index(track.track_id);
    if (to < from || to < 0) return;
    const skipped = new Set(playbackSelection.skipped);
    for (const item of playbackTracks.slice(from + 1, to))
      skipped.add(item.track_id);
    const orderedScope = playbackSelection.orderedScope ?? playbackScope;
    if (!pinned && !playingRelated) {
      setSelection({ track, pinned: false });
      if (listening)
        saveLibraryLocation(listView, { selected: track, sections: undefined });
    }
    setPlaybackSelection({
      ...playbackSelection,
      track,
      tracks: playbackTracks,
      skipped,
      orderedScope,
      related: !orderedScope,
    });
  }
  useEffect(() => {
    if (view === "queue" && genre == null && query.data && !query.isFetching)
      void requestArtwork(query.data.items);
  }, [view, query.data, query.isFetching, genre]);
  const records = useRef(tracks);
  records.current = tracks;
  const { selected, detail } = useSelectedTrack(
    tracks,
    detailTrack === "playing"
      ? (playbackSelection?.track ?? selection)
      : selection,
    view === "queue" ? query.data?.hidden : undefined,
    detailTrack === "playing" ? playbackSelection?.track.track_id : detailTrack,
  );
  const playbackDetail = useTrackDetail(playbackSelection?.track.track_id);
  useEffect(() => {
    if (view === "people") {
      const previous = readLibraryLocation("people").selected;
      saveLibraryLocation("people", {
        selected,
        ...(previous?.track_id !== selected?.track_id
          ? { sections: undefined }
          : {}),
      });
    }
  }, [view, selected]);
  useEffect(() => {
    if (!listening) return;
    const saved = readLibraryLocation(view).selected;
    if (saved)
      setSelection((current) =>
        current.track?.track_id === saved.track_id
          ? current
          : { track: saved, pinned: true },
      );
  }, [view, listening]);
  useEffect(() => {
    if (!listening) return;
    saveLibraryLocation(listView, { search });
  }, [listening, listView, search]);
  useEffect(() => {
    if (savedPlayback && restoredTrack.isPending) return;
    const restored = restoredTrack.data;
    if (restored && !playbackSelection) {
      if (!selection) setSelection({ track: restored, pinned: false });
      setPlaybackSelection({
        track: { ...restored, links: restored.links ?? restored.facts?.links },
        tracks: [restored],
        related: false,
      });
      return;
    }
    const first = query.data?.items[0];
    if (!first) return;
    if (!selection) setSelection({ track: first, pinned: false });
    if (!playbackSelection)
      setPlaybackSelection({
        track: first,
        tracks: query.data!.items,
        related: false,
      });
  }, [
    selection,
    playbackSelection,
    query.data,
    savedPlayback,
    restoredTrack.isPending,
    restoredTrack.data,
  ]);
  function inspect(track: Track, items?: Track[]) {
    if (items) setHistory(items);
    setSelection({ track, pinned: true });
    saveLibraryLocation(view, { selected: track, sections: undefined });
  }
  const select = (id: number) => {
    const track = tracks.find((track) => track.track_id === id);
    if (track) inspect(track);
  };
  const playTrack = (id: number, source: "list" | "transport" = "list") => {
    const orderedScope =
      source === "transport" ? playbackSelection?.orderedScope : undefined;
    const items = orderedScope ? playbackTracks : tracks;
    const track = items.find((track) => track.track_id === id);
    if (!track) return;
    if (source === "list" || !pinned) {
      setSelection({ track, pinned: false });
      if (listening) {
        saveLibraryLocation(listView, { selected: track, sections: undefined });
        setHistory([]);
      }
    }
    setPlaybackSelection({
      track,
      tracks: items,
      orderedScope,
      skipped: source === "transport" ? playbackSelection?.skipped : undefined,
      related: false,
      includeReviewed: listening
        ? view === "reviewed"
        : playbackSelection?.includeReviewed,
    });
  };
  const prefetch = useCallback(
    (target: View) => {
      if (target !== view && (target === "queue" || target === "reviewed"))
        void queryClient.prefetchQuery(libraryQuery(target));
    },
    [view],
  );
  const appendPage = useCallback(
    async (
      scope: string,
      listView: "queue" | "reviewed",
      search: string,
      genre: number | null,
    ) => {
      const { queryKey } = libraryQuery(listView, search, genre);
      if (fetching.current.has(scope)) return;
      const current = queryClient.getQueryData<LibraryPage>(queryKey);
      if (!current || !hasNextPage(current)) return;
      fetching.current.add(scope);
      setAppend({ scope, loading: true, error: "" });
      try {
        const { data, additions } = await nextLibraryPage(
          current,
          listView,
          search,
          genre,
        );
        queryClient.setQueryData<LibraryPage>(queryKey, (latest) => ({
          ...data,
          items: [...(latest?.items ?? current.items), ...additions.values()],
        }));
        setAppend({ scope, loading: false, error: "" });
      } catch (error) {
        setAppend({ scope, loading: false, error: (error as Error).message });
      } finally {
        fetching.current.delete(scope);
      }
    },
    [],
  );
  const load = useCallback(
    async (more = false) => {
      if (more) return appendPage(scope, listView, search, genre);
      if (!listening) return;
      const { queryKey } = libraryQuery(listView, search, genre);
      setUncertain(new Set());
      await queryClient.resetQueries({ queryKey, exact: true });
    },
    [listening, listView, scope, search, genre, appendPage],
  );
  const review = useCallback(
    async (track: Track, choice: Verdict | "clear") => {
      const id = track.track_id;
      if (locks.current.has(id) || uncertain.has(id)) return;
      const actual = listening
        ? records.current.find((item) => item.track_id === id) || track
        : track;
      if (
        track.owned ||
        actual.owned ||
        queryClient.getQueryData<Track>(["track", id])?.owned
      )
        return;
      const previous = actual.verdict;
      const verdict = choice === previous ? "clear" : choice;
      const stamp = new Date().toISOString();
      const update = (
        value: Verdict | null | undefined,
        reviewedAt: string | null | undefined,
      ) => {
        queryClient.setQueryData<
          Record<number, { verdict: Verdict | null | undefined }>
        >(["track-reviews"], (data) => ({ ...data, [id]: { verdict: value } }));
        const change = (item: Track) =>
          item.track_id === id
            ? { ...item, verdict: value, reviewed_at: reviewedAt }
            : item;
        queryClient.setQueriesData<LibraryPage>(
          { queryKey: ["library"] },
          (data) =>
            data
              ? { ...data, order_key: undefined, items: data.items.map(change) }
              : data,
        );
        const profile = (data: PersonProfile): PersonProfile =>
          data.recommendations
            ? {
                ...data,
                recommendations: {
                  ...data.recommendations,
                  items: data.recommendations.items.map(change),
                },
              }
            : data;
        queryClient.setQueriesData<
          PersonProfile | InfiniteData<PersonProfile | Page<Track | Appearance>>
        >({ queryKey: ["people"] }, (data) =>
          !data
            ? data
            : "pages" in data
              ? {
                  ...data,
                  pages: data.pages.map((page) =>
                    "items" in page
                      ? {
                          ...page,
                          items: page.items.map((item) =>
                            "track_id" in item ? change(item) : item,
                          ),
                        }
                      : profile(page),
                  ),
                }
              : profile(data),
        );
        setSelection((item) =>
          item.track ? { ...item, track: change(item.track) } : item,
        );
        setPlaybackSelection((item) =>
          item
            ? {
                ...item,
                track: change(item.track),
                tracks: item.tracks.map(change),
              }
            : item,
        );
        setHistory((items) => items.map(change));
      };
      locks.current.add(id);
      setPending(new Set(locks.current));
      await queryClient.cancelQueries({ queryKey: ["library"] });
      await queryClient.cancelQueries({ queryKey: ["people"] });
      update(
        verdict === "clear" ? null : verdict,
        verdict === "clear" ? null : stamp,
      );
      const result = await saveReview(id, verdict);
      locks.current.delete(id);
      setPending(new Set(locks.current));
      if (!result.saved)
        showErrorToast(
          result.unknown
            ? "Could not confirm your review. Reload to check the saved verdict before trying again."
            : "Your review was not saved. Please try again.",
          {
            title: `Couldn’t save review for ${track.title}`,
            ...(result.unknown
              ? { retry: () => location.reload(), retryLabel: "Reload" }
              : {}),
          },
        );
      if (result.unknown) {
        update(previous, actual.reviewed_at);
        setUncertain((ids) => new Set([...ids, id]));
      } else {
        update(
          result.verdict,
          result.saved ? (result.verdict ? stamp : null) : actual.reviewed_at,
        );
        queryClient.setQueryData<Track>(["track", id], (detail) =>
          detail ? { ...detail, review: result.verdict } : detail,
        );
      }
      // Refresh membership on the next visit without removing the row being reviewed.
      void queryClient.invalidateQueries({
        queryKey: ["library"],
        refetchType: "none",
      });
      void queryClient.invalidateQueries({
        queryKey: ["people"],
        refetchType: "none",
      });
      void queryClient.invalidateQueries({ queryKey: ["affinities"] });
    },
    [uncertain, listening],
  );
  function queueContinuation() {
    if (!playbackSelection) return;
    const backfill = playbackSelection.backfill;
    const origin = backfill?.scope ?? playbackScope ?? newScope;
    // Exhaust the original list first. A queue opened from another screen
    // continues from the top of unfiltered Listen → New.
    const originalList =
      playbackScope && (playbackScope === newScope || hasNextPage(query.data));
    if (!backfill && !originalList) {
      // Keep the same cursor if the last source page arrives after audio ends.
      const start = () =>
        setPlaybackSelection((current) =>
          current !== playbackSelection
            ? current
            : {
                ...current,
                tracks: playbackTracks,
                backfill: {
                  scope: origin,
                  sourceIds: new Set(
                    playbackTracks.map((track) => track.track_id),
                  ),
                },
              },
        );
      return {
        scope: origin,
        more: true,
        loading: false,
        failed: false,
        loadMore: start,
      };
    }
    const source = backfill ? recommendations : query;
    const pageScope = backfill ? newScope : origin;
    const loading =
      source.isFetching || (append.scope === pageScope && append.loading);
    const failed =
      source.isError || (append.scope === pageScope && !!append.error);
    return {
      scope: origin,
      more: !failed && (loading || hasNextPage(source.data)),
      loading,
      failed,
      loadMore: () => {
        if (source.isError) return source.refetch();
        return backfill ? appendPage(newScope, "queue", "", null) : load(true);
      },
    };
  }
  function playbackState() {
    const page = queueContinuation();
    // Scrolling can request any remaining page. Unattended playback only
    // needs to fetch when there are fewer than ten playable tracks ahead.
    const refill =
      page?.more &&
      !page.loading &&
      playbackSelection &&
      needsRefill(playbackTracks, playbackSelection)
        ? page.loadMore
        : undefined;
    const detailLinks =
      playbackDetail.data?.links ?? playbackDetail.data?.facts?.links;
    return {
      playbackTrack: playbackSelection?.related
        ? {
            ...playbackSelection.track,
            ...playbackDetail.data,
            // An artist card can have a newer listening link than its cached detail.
            links: detailLinks?.length
              ? detailLinks
              : playbackSelection.track.links,
          }
        : (tracks.find(
            (track) => track.track_id === playbackSelection?.track.track_id,
          ) ??
          playbackSelection?.track ??
          null),
      playbackTracks,
      reorderPlayback,
      playFromQueue,
      continuation: page && { ...page, refill },
      playbackScope,
      playbackIncludesReviewed: playbackSelection?.includeReviewed ?? false,
    };
  }
  function listState() {
    const page = query.data;
    return {
      queue: page?.hidden?.length
        ? {
            ...page,
            total: Math.max(page.items.length, page.total - page.hidden.length),
          }
        : (page ?? null),
      loading: query.isFetching || (append.scope === scope && append.loading),
      listPending: !query.data,
      hasMore: hasNextPage(query.data),
      appending,
      error:
        (append.scope === scope && append.error) || query.error?.message || "",
    };
  }
  const suspendFilters = workflow.setEnabled;
  useEffect(() => {
    if (!reveal || view !== reveal.view) return;
    if (mobile && search) {
      setReveal(null);
      return;
    }
    suspendFilters(false);
    if (search || query.isFetching || !query.data) return;
    const row = document.querySelector(
      `[data-track-id="${reveal.track.track_id}"]`,
    );
    if (row) {
      row.scrollIntoView({ block: "center" });
      setReveal(null);
    } else if (
      !query.data.exhausted &&
      query.data.scanned < (query.data.total ?? 0) &&
      !append.loading &&
      !append.error
    ) {
      void load(true);
    } else if (!append.loading) setReveal(null);
  }, [
    reveal,
    view,
    search,
    query.data,
    query.isFetching,
    append,
    load,
    suspendFilters,
    mobile,
  ]);
  const appending =
    append.scope === scope && (append.loading || !!append.error);
  return {
    hasSession: !!savedPlayback,
    contextView: listening ? listView : view,
    listView,
    search,
    filters,
    setFilters,
    filtersOpen: workflow.enabled,
    setFiltersOpen: workflow.setEnabled,
    tracks,
    selected,
    detail,
    ...playbackState(),
    playbackDetail,
    playingRelated,
    ...listState(),
    load,
    prefetch,
    select,
    revealTrack: (track: Track, target: "queue" | "reviewed") => {
      saveLibraryLocation(target, { selected: track, sections: undefined });
      setSelection({ track, pinned: true });
      setReveal({ track, view: target });
    },
    playTrack,
    review,
    pending,
    uncertain,
    inspect,
    playHistory: (
      track: Track,
      items: Track[],
      source: "list" | "details" = "list",
    ) => {
      setHistory(items);
      setSelection({ track, pinned: source === "details" });
      setPlaybackSelection({
        track,
        tracks: items,
        related: view === "downloads",
        includeReviewed: view === "downloads",
      });
    },
    playRelated: (track: Track, items: Track[]) => {
      const orderedScope =
        items === playbackTracks ? playbackSelection?.orderedScope : undefined;
      setPlaybackSelection({
        ...(items === playbackTracks ? playbackSelection : null),
        track,
        tracks: items,
        orderedScope,
        related: !orderedScope,
        includeReviewed:
          items === playbackTracks && playbackSelection?.includeReviewed,
      });
    },
  };
}
export type LibraryState = ReturnType<typeof useLibrary>;
export function ReviewActions({
  track,
  library,
  orientation,
  labelled,
}: {
  track: Track;
  library: LibraryState;
  orientation?: "horizontal" | "vertical";
  labelled?: boolean;
}) {
  return (
    <FeedbackActions
      name={track.title}
      orientation={orientation}
      labelled={labelled}
      verdict={track.verdict}
      pending={
        library.pending.has(track.track_id) ||
        library.uncertain.has(track.track_id)
      }
      onReview={(verdict) => void library.review(track, verdict)}
    />
  );
}
function useVisibleOutcomes(
  root: React.RefObject<HTMLDivElement | null>,
  tracks: Track[],
  presentation?: string,
) {
  const sent = useRef(new Set<string>()),
    pending = useRef(new Set<string>());
  useEffect(() => {
    if (!presentation || !root.current) return;
    const visible = new Set<number>();
    async function send(ids: number[]) {
      if (document.visibilityState !== "visible") return;
      const unsent = ids.filter((id) => {
        const key = `${presentation}:${id}`;
        return !sent.current.has(key) && !pending.current.has(key);
      });
      for (let offset = 0; offset < unsent.length; offset += 500) {
        const batch = unsent.slice(offset, offset + 500);
        const keys = batch.map((id) => `${presentation}:${id}`);
        keys.forEach((key) => pending.current.add(key));
        try {
          await api(
            "/api/outcomes/display",
            json("POST", { presentation_id: presentation, track_ids: batch }),
          );
          keys.forEach((key) => sent.current.add(key));
        } catch {
          /* A later observation retries; the server also deduplicates. */
        } finally {
          keys.forEach((key) => pending.current.delete(key));
        }
      }
    }
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          const id = Number(
            (entry.target as HTMLElement).dataset.outcomeTrackId,
          );
          if (entry.isIntersecting && entry.intersectionRatio >= 0.5) {
            visible.add(id);
          } else visible.delete(id);
        });
        void send([...visible]);
      },
      { threshold: 0.5 },
    );
    root.current
      .querySelectorAll<HTMLElement>(".track-row")
      .forEach((node) => observer.observe(node));
    const resume = () => void send([...visible]);
    document.addEventListener("visibilitychange", resume);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", resume);
    };
  }, [root, tracks, presentation]);
}
function useListRestoration(
  root: React.RefObject<HTMLDivElement | null>,
  scope: string,
  library: LibraryState,
) {
  const {
    listView,
    search,
    tracks,
    hasMore,
    listPending,
    loading,
    error,
    load,
  } = library;
  const restoration = useRef<{
    scope: string;
    scrollTop: number;
    count: number;
    done: boolean;
  } | null>(null);
  if (restoration.current?.scope !== scope) {
    const saved = readLibraryLocation(listView);
    const matching = (saved.search ?? "").trim() === search;
    restoration.current = {
      scope,
      scrollTop: matching ? (saved.scrollTop ?? 0) : 0,
      count: saved.count ?? 0,
      done: false,
    };
  }

  // New can recheck link availability on return, rebuilding the list a page
  // at a time. Keep those batches out of the DOM until we can restore the view.
  const state = restoration.current;
  const restoring = !state.done && state.scrollTop > 0;
  const needsPages = restoring && hasMore && tracks.length < state.count;
  // A stale cached list may still be replaced by a fresh first page.
  const pending = listPending || needsPages || (restoring && loading);
  useEffect(() => {
    if (needsPages && !loading && !error) void load(true);
  }, [needsPages, tracks.length, loading, error, load]);

  useLayoutEffect(() => {
    if (state.done || pending) return;
    const main = root.current?.closest("main");
    if (!main) return;
    main.scrollTop = state.scrollTop;
    state.done = true;
  }, [root, state, pending]);

  useEffect(() => {
    const main = root.current?.closest("main");
    const save = () => {
      if (!restoration.current?.done) return;
      saveLibraryLocation(listView, {
        scrollTop: main?.scrollTop ?? 0,
        count: tracks.length,
      });
    };
    main?.addEventListener("scroll", save, { passive: true });
    window.addEventListener("pagehide", save);
    return () => {
      main?.removeEventListener("scroll", save);
      window.removeEventListener("pagehide", save);
    };
  }, [root, listView, tracks.length]);

  return { restoring, waiting: pending && !error };
}

export function TrackList({
  library,
  reviewed,
  onOpen,
  onStartDig,
  onPlay,
  onPerson,
}: {
  library: LibraryState;
  reviewed: boolean;
  onOpen: (track: Track) => void;
  onStartDig: () => void;
  onPlay: (id: number) => void;
  onPerson: (id: number) => void;
}) {
  const mobile = useMobile();
  const root = useRef<HTMLDivElement>(null);
  const more = useRef<HTMLDivElement>(null);
  const { hasMore, loading, error, load } = library;
  const loadMore = useCallback(() => load(true), [load]);
  const initialSize = reviewed ? initialReviewedSize : initialQueueSize;
  const scope = `${library.listView}:${library.search}`;
  const { restoring, waiting } = useListRestoration(root, scope, library);
  useInfiniteScroll(more, {
    scope,
    enabled: !waiting,
    hasNextPage: hasMore,
    isFetching: loading,
    isError: !!error,
    onLoad: loadMore,
    waitForScroll: library.tracks.length <= initialSize,
  });
  useVisibleOutcomes(
    root,
    library.tracks,
    waiting ? undefined : library.queue?.presentation_id,
  );
  const renderTracks = () => (
    <LoadingTransition
      page
      cardCount={library.tracks.length}
      cardScope={scope}
      loading={waiting}
      animateOnLoad={!restoring}
      fallback={
        <div id="tracks" ref={root} aria-label="Tracks" aria-busy="true">
          <ListLoading label="Preparing your tracks" />
        </div>
      }
    >
      <MobilePanel asChild variant="stack">
        <div id="tracks" ref={root} aria-label="Tracks" aria-busy={false}>
          {library.listPending && library.error ? (
            <RetryState retry={() => void library.load()} />
          ) : !library.tracks.length && library.search ? (
            <EmptyState>
              <p>No tracks match your search.</p>
              {mobile &&
                library.filters.some(
                  (filter) => filter.kind !== "contains",
                ) && (
                  <Button
                    variant="outline"
                    onClick={() =>
                      library.setFilters(
                        library.filters.filter(
                          (filter) => filter.kind === "contains",
                        ),
                      )
                    }
                  >
                    Clear other filters
                  </Button>
                )}
            </EmptyState>
          ) : !library.tracks.length ? (
            <EmptyState title={reviewed ? undefined : "No new tracks"}>
              {reviewed ? (
                <p>Tracks you review will appear here.</p>
              ) : (
                <Button onClick={onStartDig}>Start a dig</Button>
              )}
            </EmptyState>
          ) : (
            <>
              <LibraryTrackHeading
                mobile={mobile}
                dateHeading={reviewed ? "Reviewed" : "Last played"}
              />
              {library.tracks.map((track, index) => (
                <LibraryTrackRow
                  key={track.track_id}
                  track={track}
                  index={index}
                  selected={library.selected?.track_id === track.track_id}
                  onSelect={() => {
                    library.select(track.track_id);
                    onOpen(track);
                  }}
                  mobile={mobile}
                  onPlay={onPlay}
                  onPerson={onPerson}
                  secondary={
                    <time className="last-seen">
                      {dateLabel(
                        reviewed ? track.reviewed_at : track.facts?.last_seen,
                      )}
                    </time>
                  }
                  actions={
                    mobile ? null : (
                      <ReviewActions track={track} library={library} />
                    )
                  }
                />
              ))}
            </>
          )}
        </div>
      </MobilePanel>
    </LoadingTransition>
  );
  return (
    <>
      {library.error && !library.listPending && !library.appending && (
        <Failure error={library.error} retry={() => void library.load()} />
      )}
      {renderTracks()}
      {!waiting &&
        (library.hasMore || (library.appending && library.error)) && (
          <>
            <div ref={more} className="h-px" aria-hidden="true" />
            {library.appending && library.error ? (
              <div className={mobile ? "mt-[var(--item-inset)]" : "mt-1"}>
                <Failure
                  error={library.error}
                  retry={() => void library.load(true)}
                />
              </div>
            ) : (
              library.appending &&
              library.loading && <ListLoading label="Loading more tracks" />
            )}
          </>
        )}
    </>
  );
}

function DetailLoading() {
  const sections = ["Related sets", "Credits", "Related tracks"];
  return (
    <Loading text="Loading track details">
      <MobilePanel variant="stack" asChild>
        <Accordion type="multiple" defaultValue={sections} inert>
          <SetsPanel value="Related sets" loading />
          {sections.slice(1).map((title) => (
            <InspectorSection key={title} title={title}>
              <ListLoading label={`Loading ${title.toLowerCase()}`} />
            </InspectorSection>
          ))}
        </Accordion>
      </MobilePanel>
    </Loading>
  );
}

function DetailHeadingSkeleton() {
  return (
    <div id="detail-heading" className="detail-heading" aria-hidden="true">
      <Skeleton className="hero-cover" />
      <div className="detail-identity">
        <div className="detail-providers mb-2 flex min-h-9 items-center gap-1">
          <ListLoading inline label="Loading providers" />
        </div>
        <h2>
          <Skeleton className="h-[1.15em] w-3/4" />
        </h2>
        <p>
          <Skeleton className="h-[1lh] w-1/2" />
        </p>
        <Skeleton className="detail-genre-skeleton h-[1.625rem] w-20 max-w-full rounded-full" />
      </div>
    </div>
  );
}

type PhoneDetails = {
  library: LibraryState;
  docked: boolean;
  play: () => void;
  expand: () => void;
};

function DetailDock({
  track,
  phone,
  children,
}: {
  track: Track;
  phone: PhoneDetails;
  children: React.ReactNode;
}) {
  return (
    <div id="detail-heading" className="detail-dock" data-docked={phone.docked}>
      <div className="dock-row">
        <div className="dock-cover">
          <PlayingArtwork
            key={String(phone.docked)}
            track={track}
            player={phone.docked}
          />
          {phone.docked && (
            <button
              type="button"
              onClick={phone.expand}
              aria-label={`Now playing: ${track.title}`}
            />
          )}
        </div>
        <div className="dock-identity">{children}</div>
        {phone.docked ? (
          <PlaybackControls library={phone.library} />
        ) : (
          isPlayable(track) && (
            <Button
              size="icon"
              className="dock-play rounded-full"
              aria-label="Play this track"
              // oxlint-disable-next-line jsx-a11y/role-supports-aria-props -- ARIA 1.3 global description.
              aria-description={
                primaryProviderLink(track)?.playback_mode === "preview"
                  ? "Preview"
                  : undefined
              }
              onClick={phone.play}
            >
              <Play />
            </Button>
          )
        )}
      </div>
    </div>
  );
}

export function TrackHeading({
  track,
  detail,
  onPerson,
  onPlayingTrack,
  phone,
  error,
  children,
}: {
  track: Track;
  detail?: Track;
  error?: Error | null;
  onPerson: (id: number) => void;
  onPlayingTrack?: (track: Track) => void;
  phone?: PhoneDetails;
  children?: React.ReactNode;
}) {
  const { link: playerLink, preview } = usePlayerLink(
    onPlayingTrack ? track : null,
  );
  const facts = detail?.facts ?? {};
  const providerLinks = providerLinksFor([
    ...(detail?.links ?? []),
    ...(facts.links ?? []),
    ...(track.links ?? []),
  ]);
  const renderProviderLinks = () => (
    <div className="detail-providers mb-2 flex min-h-9 items-center">
      {playerLink && <PlayerProviderLink link={playerLink} preview={preview} />}
      {!detail && !error && !phone && !onPlayingTrack ? (
        <ListLoading inline label="Loading providers" />
      ) : providerLinks.length ? (
        <nav
          aria-label="Listen on providers"
          className="flex items-center gap-1"
        >
          {providerLinks
            .filter((link) => link.provider !== playerLink?.provider)
            .map((link) => {
              const label = providerLabel(link.provider, link.label);
              return (
                <Hint key={link.provider} content={`Open in ${label}`}>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-9"
                    asChild
                  >
                    <ExternalLink
                      href={link.url}
                      aria-description={
                        link.playback_mode === "preview" ? "Preview" : undefined
                      }
                      aria-label={`Open ${track.title} in ${label}`}
                    >
                      <ProviderIcon provider={link.provider} />
                    </ExternalLink>
                  </Button>
                </Hint>
              );
            })}
        </nav>
      ) : null}
      <DownloadShortcut
        track={{ ...track, review: detail?.review ?? track.review }}
      />
      {children}
    </div>
  );
  const identity = (
    <>
      <h2>
        {onPlayingTrack ? (
          <button type="button" onClick={() => onPlayingTrack(track)}>
            <strong>{track.title}</strong>
          </button>
        ) : (
          track.title
        )}
      </h2>
      <p className="text-muted-foreground">
        <ArtistLinks track={track} detail={detail} onPerson={onPerson} />
      </p>
    </>
  );
  const genre = (
    <TrackGenre
      key={track.track_id}
      trackId={track.track_id}
      owned={!!(track.owned || detail?.owned)}
      genre={detail ? detail.primary_genre : track.primary_genre}
    />
  );
  if (phone) {
    return (
      <>
        <DetailDock track={track} phone={phone}>
          {identity}
        </DetailDock>
        <div className="detail-summary">
          {genre}
          {renderProviderLinks()}
        </div>
      </>
    );
  }
  const heading = (
    <div id="detail-heading" className="detail-heading">
      {onPlayingTrack ? (
        <PlayingArtwork track={track} player swipeable />
      ) : (
        <Cover track={track} className="hero-cover" />
      )}
      <div
        className="detail-identity"
        id={onPlayingTrack ? "playing" : undefined}
        data-track-motion={onPlayingTrack ? "metadata" : undefined}
      >
        {renderProviderLinks()}
        {identity}
        {genre}
      </div>
    </div>
  );
  return onPlayingTrack ? (
    <PlayerTrackTransition trackId={track.track_id}>
      {heading}
    </PlayerTrackTransition>
  ) : (
    heading
  );
}

export function Inspector({
  library,
  onPerson,
  play,
}: {
  library: LibraryState;
  onPerson: (id: number) => void;
  play: (track: Track, tracks: Track[]) => void;
}) {
  const mobile = useMobile();
  const incoming = useMemo(
    () => ({
      track: library.selected,
      data: library.detail.data,
      error: library.detail.data ? null : library.detail.error,
    }),
    [library.selected, library.detail.data, library.detail.error],
  );
  const [settled, setSettled] = useState(incoming);
  if (!library.detail.isPending && settled !== incoming) setSettled(incoming);
  // Keep the previous title, artwork and facts together until the next response
  // is complete. A loading skeleton between them creates two visible swaps.
  const shown = library.detail.isPending && settled.data ? settled : incoming;
  const track = shown.track;
  if (!track)
    return (library.listPending || library.tracks?.length) && !library.error ? (
      <div id="detail" aria-busy="true">
        <TrackTransition trackId="pending" resetScroll>
          <div className="detail-display" inert>
            {!mobile && <DetailHeadingSkeleton />}
            <div
              id="detail-content"
              className="detail-content mt-7 space-y-7"
              aria-busy="true"
            >
              <DetailLoading />
            </div>
          </div>
        </TrackTransition>
      </div>
    ) : null;
  const detail = shown.data;
  const facts = detail?.facts ?? {};
  const appearances = (detail?.appearances ?? []).filter(
    (item) => item.kind === "set",
  );
  function trackCredits() {
    type CreditPerson = Pick<Person, "person_id" | "name" | "artwork">;
    const credits = new Map<
      number,
      { person: CreditPerson; roles: Set<string> }
    >();
    const addCredit = (person: CreditPerson, role: string) => {
      if (person.person_id == null) return;
      let credit = credits.get(person.person_id);
      if (!credit) {
        credit = { person, roles: new Set() };
        credits.set(person.person_id, credit);
      }
      credit.roles.add(role);
    };
    for (const credit of facts.credits ?? []) addCredit(credit, credit.role);
    for (const appearance of appearances)
      for (const person of appearance.curator_people ?? [])
        addCredit(person, "selector");
    return credits;
  }
  const credits = trackCredits();
  const renderCredits = () => (
    <InspectorSection
      rows
      title="Credits"
      count={credits.size}
      className="track-credits"
    >
      {[...credits].map(([id, { person, roles }]) => (
        <div key={id} className="credit-line">
          <a
            className="credit-person"
            href={`?view=people&person=${id}`}
            onClick={(event) => {
              if (
                event.metaKey ||
                event.ctrlKey ||
                event.shiftKey ||
                event.altKey
              )
                return;
              event.preventDefault();
              onPerson(id);
            }}
          >
            <Portrait person={person} />
            <span>{person.name}</span>
          </a>
          <div className="credit-roles">
            {[...roles].map((role) => (
              <Badge
                key={role}
                variant="outline"
                className="text-muted-foreground"
              >
                {role}
              </Badge>
            ))}
          </div>
        </div>
      ))}
    </InspectorSection>
  );
  const renderDetailDisplay = () => (
    <div className="detail-display" inert={library.detail.isPending}>
      {!mobile &&
        (!detail && !shown.error ? (
          <DetailHeadingSkeleton />
        ) : (
          <TrackHeading
            track={track}
            detail={detail}
            error={shown.error}
            onPerson={onPerson}
          >
            {track.track_id !== library.playbackTrack?.track_id &&
              !track.owned &&
              !detail?.owned && (
                <div className="ml-auto">
                  <ReviewActions track={track} library={library} />
                </div>
              )}
          </TrackHeading>
        ))}
      <div
        id="detail-content"
        className="detail-content mt-7 space-y-7"
        aria-busy={library.detail.isPending}
      >
        {shown.error ? (
          <Failure
            error={shown.error}
            retry={() => void library.detail.refetch()}
          />
        ) : detail ? (
          <MobilePanel variant="stack" asChild>
            <Accordion
              key={track.track_id}
              type="multiple"
              onValueChange={(sections) =>
                saveLibraryLocation(library.contextView, { sections })
              }
              defaultValue={
                readLibraryLocation(library.contextView).sections ?? [
                  "Related sets",
                  "Credits",
                  "Related tracks",
                  "Charts and playlists",
                ]
              }
              className="detail-ready"
            >
              <SetsPanel
                value="Related sets"
                className="fact-section"
                items={appearances}
                signals={facts.signals}
                emptyMessage="No set details available yet."
              />
              {!!credits.size && renderCredits()}
              {!!detail.related_tracks?.length && (
                <TrackListPanel
                  variant="related"
                  title="Related tracks"
                  className="related-tracks"
                  help="Tracks in your collection that also appear in these sets."
                  tracks={detail.related_tracks}
                  total={detail.related_tracks.length}
                  play={play}
                  locationKey={`track-${track.track_id}-related`}
                />
              )}
              {!!facts.charts?.length && (
                <InspectorSection
                  rows
                  title="Charts and playlists"
                  count={facts.charts.length}
                >
                  {facts.charts.map((chart) => (
                    <p key={chart}>{chart}</p>
                  ))}
                </InspectorSection>
              )}
            </Accordion>
          </MobilePanel>
        ) : (
          <DetailLoading />
        )}
      </div>
    </div>
  );
  return (
    <div id="detail" aria-busy={library.detail.isPending}>
      <TrackTransition
        trackId={
          detail
            ? `${track.track_id}:ready`
            : shown.error
              ? `${track.track_id}:error`
              : "pending"
        }
        resetScroll
      >
        {renderDetailDisplay()}
      </TrackTransition>
    </div>
  );
}
