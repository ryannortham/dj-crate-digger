import { MobilePanel } from "@/components/screen";
import { LoadingTransition } from "@/components/loading-transition";
import {
  useAppendStagger,
  useInfiniteScroll,
} from "@/hooks/use-infinite-scroll";
import { providerLabel } from "@/lib/providers";
import { PlayingArtwork } from "@/components/artwork";
import { useMobile } from "@/hooks/use-mobile";
import { EmptyState, RetryState } from "@/components/empty-state";
import {
  LibraryTrackRow,
  LibraryTrackSkeleton,
  LibraryTrackHeading,
} from "@/components/library-track-row";
import { useTrackFilterWorkflow, trackFilterParams } from "./track-filters";
import { MediaCard } from "@/components/media-card";
import { TrackGenre } from "@/components/track-genre";
import { showErrorToast } from "@/components/error-toast";
import { ArtistLinks } from "@/components/artist-links";
import { ProviderIcon } from "@/components/provider-icon";
import { TrackTitle } from "@/components/track-title";
import { MobileSetList, SetLink } from "@/components/set-link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, type InfiniteData } from "@tanstack/react-query";
import {
  isPlayable,
  PlayerProviderLink,
  TrackPlaybackButton,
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
import { TrackTransition } from "@/components/track-transition";
import { ExternalLink, Failure } from "@/components/shared";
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

function selectedTrack(
  tracks: Track[],
  selection: Track | null,
  hidden?: number[],
) {
  if (!selection) return null;
  if (hidden?.includes(selection.track_id)) return tracks[0] ?? null;
  return (
    tracks.find((track) => track.track_id === selection.track_id) ?? selection
  );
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
function usePlaybackTracks(
  selection: { track: Track; tracks: Track[]; related: boolean } | null,
  tracks: Track[],
) {
  const contextTracks = selection?.related ? selection.tracks : tracks;
  const lostPlaybackContext =
    !!selection &&
    !contextTracks.some((track) => track.track_id === selection.track.track_id);
  const recommendations = useQuery({
    ...libraryQuery("queue"),
    enabled: lostPlaybackContext,
  });
  const playbackTracks = lostPlaybackContext
    ? [
        selection.track,
        ...(recommendations.data?.items ?? []).filter(
          (track) => track.track_id !== selection.track.track_id,
        ),
      ]
    : contextTracks;
  return {
    playbackTracks,
    playingRelated: lostPlaybackContext || (selection?.related ?? false),
  };
}
export function useLibrary(view: View) {
  const mobile = useMobile();
  const [savedPlayback] = useState(readPlaybackSession);
  const restoredTrack = useQuery({
    queryKey: ["track", savedPlayback?.trackId ?? null],
    queryFn: () => api<Track>(`/api/tracks/${savedPlayback!.trackId}`),
    enabled: savedPlayback != null,
    retry: false,
  });
  const [selection, setSelection] = useState<Track | null>(
    () => readLibraryLocation(view).selected ?? null,
  );
  const [reveal, setReveal] = useState<{
    track: Track;
    view: "queue" | "reviewed";
  } | null>(null);
  const [history, setHistory] = useState<Track[]>([]);
  const [playbackSelection, setPlaybackSelection] = useState<{
    track: Track;
    tracks: Track[];
    related: boolean;
    includeReviewed?: boolean;
  } | null>(() =>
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
  const { playbackTracks, playingRelated } = usePlaybackTracks(
    playbackSelection,
    tracks,
  );
  useEffect(() => {
    if (view === "queue" && genre == null && query.data && !query.isFetching)
      void requestArtwork(query.data.items);
  }, [view, query.data, query.isFetching, genre]);
  const records = useRef(tracks);
  records.current = tracks;
  const selected = selectedTrack(
    tracks,
    selection,
    view === "queue" ? query.data?.hidden : undefined,
  );
  const selectedId = selected?.track_id ?? null;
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
    if (saved) setSelection(saved);
  }, [view, listening]);
  useEffect(() => {
    if (!listening) return;
    saveLibraryLocation(listView, { search });
  }, [listening, listView, search]);
  useEffect(() => {
    if (savedPlayback && restoredTrack.isPending) return;
    const restored = restoredTrack.data;
    if (restored && !playbackSelection) {
      if (!selection) setSelection(restored);
      setPlaybackSelection({
        track: { ...restored, links: restored.links ?? restored.facts?.links },
        tracks: [restored],
        related: false,
      });
      return;
    }
    const first = query.data?.items[0];
    if (!first) return;
    if (!selection) setSelection(first);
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
  const select = (id: number | null) => {
    const track = tracks.find((track) => track.track_id === id) ?? null;
    setSelection(track);
    if (listening) {
      saveLibraryLocation(listView, { selected: track, sections: undefined });
      setHistory([]);
    }
  };
  const playTrack = (id: number) => {
    const track = tracks.find((track) => track.track_id === id);
    if (!track) return;
    select(id);
    setPlaybackSelection({
      track,
      tracks,
      related: false,
      includeReviewed: listening
        ? view === "reviewed"
        : playbackSelection?.includeReviewed,
    });
  };
  const detail = useQuery({
    queryKey: ["track", selectedId],
    queryFn: () => api<Track>(`/api/tracks/${selectedId}`),
    enabled: selectedId != null,
    refetchInterval: (query) =>
      query.state.data?.primary_genre ? false : 5000,
  });
  const playbackDetail = useQuery({
    queryKey: ["track", playbackSelection?.track.track_id ?? null],
    queryFn: () =>
      api<Track>(`/api/tracks/${playbackSelection!.track.track_id}`),
    enabled: playbackSelection != null,
  });
  const prefetch = useCallback(
    (target: View) => {
      if (target !== view && (target === "queue" || target === "reviewed"))
        void queryClient.prefetchQuery(libraryQuery(target));
    },
    [view],
  );
  const load = useCallback(
    async (more = false) => {
      if (!listening) return;
      const { queryKey } = libraryQuery(listView, search, genre);
      if (!more) {
        setUncertain(new Set());
        await queryClient.resetQueries({ queryKey, exact: true });
        return;
      }
      if (fetching.current.has(scope)) return;
      const current = queryClient.getQueryData<LibraryPage>(queryKey);
      if (!current) return;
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
    [listening, listView, scope, search, genre],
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
        setSelection((item) => (item ? change(item) : item));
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
  function playbackState() {
    return {
      playbackTrack: playbackSelection?.related
        ? {
            ...playbackSelection.track,
            ...playbackDetail.data,
            links:
              playbackDetail.data?.links ??
              playbackDetail.data?.facts?.links ??
              playbackSelection.track.links,
          }
        : (tracks.find(
            (track) => track.track_id === playbackSelection?.track.track_id,
          ) ??
          playbackSelection?.track ??
          null),
      playbackTracks,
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
      hasMore:
        !!query.data &&
        !query.data.exhausted &&
        query.data.scanned < (query.data.total ?? query.data.scanned),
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
      setSelection(track);
      setReveal({ track, view: target });
    },
    playTrack,
    review,
    pending,
    uncertain,
    inspectHistory: (track: Track, items: Track[]) => {
      setHistory(items);
      setSelection(track);
      saveLibraryLocation(view, { selected: track, sections: undefined });
    },
    playHistory: (track: Track, items: Track[]) => {
      setHistory(items);
      setSelection(track);
      setPlaybackSelection({
        track,
        tracks: items,
        related: view === "downloads",
        includeReviewed: view === "downloads",
      });
    },
    playRelated: (track: Track, items: Track[]) => {
      setPlaybackSelection({
        track,
        tracks: items,
        related: true,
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
  const enterDelay = useAppendStagger(library.tracks.length, scope);
  useInfiniteScroll(more, {
    scope,
    hasNextPage: hasMore,
    isFetching: loading,
    isError: !!error,
    onLoad: loadMore,
    waitForScroll: library.tracks.length <= initialSize,
  });
  const restoration = useRef<{
    scope: string;
    saved: ReturnType<typeof readLibraryLocation>;
    done: boolean;
  } | null>(null);
  if (restoration.current?.scope !== scope) {
    restoration.current = {
      scope,
      saved: readLibraryLocation(library.listView),
      done: false,
    };
  }
  useEffect(() => {
    const state = restoration.current;
    if (!state || library.listPending || loading || error || state.done) return;
    const matching = (state.saved.search ?? "").trim() === library.search;
    if (
      matching &&
      library.tracks.length < (state.saved.count ?? 0) &&
      hasMore
    ) {
      void load(true);
      return;
    }
    const frame = requestAnimationFrame(() => {
      const main = root.current?.closest("main");
      if (main) main.scrollTop = matching ? (state.saved.scrollTop ?? 0) : 0;
      state.done = true;
    });
    return () => cancelAnimationFrame(frame);
  }, [
    scope,
    library.listPending,
    library.search,
    library.tracks.length,
    loading,
    error,
    hasMore,
    load,
  ]);
  useEffect(() => {
    const main = root.current?.closest("main");
    const save = () => {
      if (!restoration.current?.done) return;
      saveLibraryLocation(library.listView, {
        scrollTop: main?.scrollTop ?? 0,
        count: library.tracks.length,
      });
    };
    main?.addEventListener("scroll", save, { passive: true });
    window.addEventListener("pagehide", save);
    return () => {
      main?.removeEventListener("scroll", save);
      window.removeEventListener("pagehide", save);
    };
  }, [library.listView, library.tracks.length]);
  useVisibleOutcomes(root, library.tracks, library.queue?.presentation_id);
  const renderTrackSkeleton = () => (
    <LibraryTrackSkeleton
      mobile={mobile}
      dateHeading={reviewed ? "Reviewed" : "Last played"}
    />
  );
  const renderTracks = () => (
    <LoadingTransition
      page
      loading={library.listPending && !library.error}
      fallback={
        <div id="tracks" ref={root} aria-label="Tracks" aria-busy="true">
          {renderTrackSkeleton()}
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
                  enterDelay={enterDelay(index)}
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
      {(library.hasMore || (library.appending && library.error)) && (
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
            library.loading && (
              <div className={mobile ? "mt-[var(--item-inset)]" : "mt-1"}>
                <LibraryTrackSkeleton
                  mobile={mobile}
                  count={mobile ? 1 : 2}
                  showHeading={false}
                  label="Loading more tracks"
                  dateHeading={reviewed ? "Reviewed" : "Last played"}
                  actionHeading={reviewed ? "" : "Review"}
                />
              </div>
            )
          )}
        </>
      )}
    </>
  );
}

function RelatedSets({
  appearances,
  signals = [],
}: {
  appearances: Appearance[];
  signals?: NonNullable<Track["facts"]>["signals"];
}) {
  const mobile = useMobile();
  const known = signals.filter((signal) => signal.value != null);
  const subtitle = known
    .map(({ source, name, label, value }) => {
      const provider =
        name === "plays" ? source : label.match(/^(.+) plays$/i)?.[1];
      if (!provider) return `${value} ${label}`;
      const display =
        provider === "1001tracklists" ? "1001Tracklists" : provider;
      return `${value} ${value === 1 ? "play" : "plays"} on ${display}`;
    })
    .join(" · ");
  return (
    <InspectorSection
      panel
      value="Related sets"
      title={
        mobile && appearances.length === 1 ? "Related set" : "Related sets"
      }
      className="fact-section"
      count={mobile && appearances.length > 1 ? appearances.length : undefined}
      subtitle={mobile && subtitle}
    >
      {!appearances.length ? (
        <EmptyState compact>
          <p>No set details available yet.</p>
        </EmptyState>
      ) : mobile ? (
        <MobileSetList items={appearances} />
      ) : (
        <ul className="list-disc space-y-3 pl-5">
          {appearances.map((item, index) => (
            <li key={index}>
              <SetLink item={item} />
            </li>
          ))}
        </ul>
      )}
      {!mobile && !!known.length && (
        <dl className="profile-metadata">
          {known.map((signal) => (
            <div key={signal.label}>
              <dt>{signal.label}:</dt>
              <dd>{signal.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </InspectorSection>
  );
}

function DetailSkeleton() {
  const mobile = useMobile();
  return (
    <MobilePanel variant="stack" asChild>
      <Accordion
        type="multiple"
        defaultValue={["Related sets", "Credits", "Related tracks"]}
        className="detail-skeleton pointer-events-none"
        aria-hidden="true"
        inert
      >
        <InspectorSection panel title="Related sets" className="fact-section">
          <ul data-mobile-rows className="list-disc space-y-3 pl-5">
            {[0, 1, 2].map((row) => (
              <li key={row}>
                {mobile ? (
                  <div className="set-row">
                    <div className="w-full space-y-1">
                      <Skeleton className="h-5 w-3/4" />
                      <Skeleton className="h-4 w-1/2" />
                    </div>
                  </div>
                ) : (
                  <Skeleton className="h-5 w-full" />
                )}
              </li>
            ))}
          </ul>
        </InspectorSection>
        <InspectorSection panel rows title="Credits" className="track-credits">
          {[0, 1, 2].map((row) => (
            <div className="credit-line" key={row}>
              <Skeleton className="portrait size-7" />
              <Skeleton className="h-4 w-24" />
            </div>
          ))}
        </InspectorSection>
        <InspectorSection
          panel
          title="Related tracks"
          className="related-tracks"
        >
          <ul data-mobile-rows className="related-track-cards">
            {[0, 1, 2].map((row) => (
              <MediaCard
                layout="compact"
                className="related-track"
                key={row}
                loading
              />
            ))}
          </ul>
        </InspectorSection>
      </Accordion>
    </MobilePanel>
  );
}

function DetailHeadingSkeleton() {
  return (
    <div id="detail-heading" className="detail-heading" aria-hidden="true">
      <Skeleton className="hero-cover" />
      <div className="detail-identity">
        <div className="detail-providers mb-2 flex min-h-9 items-center gap-1">
          {[0, 1, 2].map((provider) => (
            <Skeleton key={provider} className="size-9" />
          ))}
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

export function Inspector({
  section = "all",
  onPlayTrack,
  onPlayingTrack,
  library,
  onPerson,
  play,
}: {
  library: LibraryState;
  onPerson: (id: number) => void;
  play: (track: Track, tracks: Track[]) => void;
  section?: "all" | "heading" | "card" | "facts";
  onPlayTrack?: () => void;
  onPlayingTrack?: (track: Track) => void;
}) {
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
  const shown =
    (section === "all" || section === "facts") &&
    library.detail.isPending &&
    settled.data
      ? settled
      : incoming;
  const track = shown.track;
  const { link: playerLink, preview } = usePlayerLink(
    onPlayingTrack ? track : null,
  );
  if (!track)
    return (library.listPending || library.tracks?.length) && !library.error ? (
      <div id="detail" aria-busy="true">
        <TrackTransition trackId="pending" resetScroll>
          <div className="detail-display" inert>
            {section !== "facts" && <DetailHeadingSkeleton />}
            <div
              id="detail-content"
              className="detail-content mt-7 space-y-7"
              aria-busy="true"
            >
              <DetailSkeleton />
            </div>
          </div>
        </TrackTransition>
      </div>
    ) : null;
  function trackContext(track: Track) {
    const detail = shown.data,
      facts = detail?.facts || {},
      appearances = (detail?.appearances ?? []).filter(
        (item) => item.kind === "set",
      );
    const providerLinks = ["tidal", "beatport", "soundcloud"].flatMap(
      (provider) => {
        const link = [
          ...(detail?.links ?? []),
          ...(facts.links ?? []),
          ...(track.links ?? []),
        ].find((link) => link.provider === provider && link.url);
        return link ? [link] : [];
      },
    );
    return { detail, facts, appearances, providerLinks };
  }
  const { detail, facts, appearances, providerLinks } = trackContext(track);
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
  const renderProviderLinks = () => (
    <div className="detail-providers mb-2 flex min-h-9 items-center">
      {playerLink && <PlayerProviderLink link={playerLink} preview={preview} />}
      {!detail && !shown.error && section !== "card" ? (
        <div className="flex gap-1" aria-hidden="true">
          {[0, 1, 2].map((provider) => (
            <Skeleton key={provider} className="size-9" />
          ))}
        </div>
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
      {section === "all" &&
        track.track_id !== library.playbackTrack?.track_id &&
        !track.owned &&
        !detail?.owned && (
          <div className="ml-auto">
            <ReviewActions track={track} library={library} />
          </div>
        )}
    </div>
  );
  const renderCredits = () => (
    <InspectorSection panel rows title="Credits" className="track-credits">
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
  const renderDetailHeading = () => {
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
    if (section === "card") {
      const playable = isPlayable(track);
      return (
        <MediaCard
          id="detail-heading"
          layout="cover"
          data-size="featured"
          artwork={
            <>
              <PlayingArtwork track={track} />
              {onPlayTrack && playable && (
                <TrackPlaybackButton
                  track={track}
                  position={0}
                  subject="this track"
                  onPlay={onPlayTrack}
                />
              )}
            </>
          }
          identity={
            <div id={onPlayingTrack ? "playing" : undefined}>{identity}</div>
          }
          summary={
            <>
              {genre}
              {renderProviderLinks()}
            </>
          }
        />
      );
    }
    return (
      <div id="detail-heading" className="detail-heading">
        {section === "heading" ? (
          <PlayingArtwork track={track} />
        ) : (
          <Cover track={track} className="hero-cover" />
        )}
        <div
          className="detail-identity"
          id={onPlayingTrack ? "playing" : undefined}
        >
          {renderProviderLinks()}
          {identity}
          {genre}
        </div>
      </div>
    );
  };
  if (section === "heading" || section === "card") return renderDetailHeading();
  const renderDetailDisplay = () => (
    <div className="detail-display" inert={library.detail.isPending}>
      {section !== "facts" &&
        (!detail && !shown.error ? (
          <DetailHeadingSkeleton />
        ) : (
          renderDetailHeading()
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
              <RelatedSets appearances={appearances} signals={facts.signals} />
              {!!credits.size && renderCredits()}
              {!!detail.related_tracks?.length && (
                <InspectorSection
                  panel
                  title="Related tracks"
                  className="related-tracks"
                  help="Tracks in your collection that also appear in these sets."
                >
                  <ul data-mobile-rows className="related-track-cards">
                    {detail.related_tracks.map((related) => (
                      <MediaCard
                        layout="compact"
                        className="related-track"
                        key={related.track_id}
                        identity={
                          <TrackPlaybackButton
                            track={related}
                            position={0}
                            artwork
                            onPlay={() => play(related, detail.related_tracks!)}
                          >
                            <TrackTitle track={related} />
                          </TrackPlaybackButton>
                        }
                      />
                    ))}
                  </ul>
                </InspectorSection>
              )}
              {!!facts.charts?.length && (
                <InspectorSection panel rows title="Charts and playlists">
                  {facts.charts.map((chart) => (
                    <p key={chart}>{chart}</p>
                  ))}
                </InspectorSection>
              )}
            </Accordion>
          </MobilePanel>
        ) : (
          <DetailSkeleton />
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
