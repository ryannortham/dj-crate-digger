import { MediaCard } from "@/components/media-card";
import { TrackGenre } from "@/components/track-genre";
import { showErrorToast } from "@/components/error-toast";
import { ArtistLinks } from "@/components/artist-links";
import { ProviderIcon } from "@/components/provider-icon";
import { TrackTitle } from "@/components/track-title";
import { SetLink } from "@/components/set-link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, type InfiniteData } from "@tanstack/react-query";
import {
  isPlayable,
  primaryProviderLink,
  TrackPlaybackButton,
} from "./playback";
import { FeedbackActions } from "@/components/feedback-actions";
import { api, json, queryClient } from "@/lib/api";
import { dateLabel, queueNotice } from "@/lib/format";
import type {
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
import { useDebounced } from "@/hooks/use-debounced";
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
type LibraryPage = Queue & { scanned: number; exhausted: boolean };
function libraryQuery(view: View, search = "", genreId: number | null = null) {
  const queryKey = search ? ["library", view, search] : ["library", view];
  if (genreId != null) queryKey.push(`genre:${genreId}`);
  return {
    queryKey,
    queryFn: async (): Promise<LibraryPage> => {
      const data = await readLibraryPage(view, 0, search, genreId);
      return {
        ...data,
        scanned: data.items.length,
        exhausted: !data.items.length,
      };
    },
  };
}
function readLibraryPage(
  view: View,
  offset: number,
  search = "",
  genreId: number | null = null,
) {
  const filter =
    (search ? `&search=${encodeURIComponent(search)}` : "") +
    (view === "queue" && genreId != null ? `&genre_id=${genreId}` : "");
  return api<Queue>(
    view === "reviewed"
      ? `/api/tracks/reviewed?limit=50&offset=${offset}${filter}`
      : `/api/queue?limit=50&offset=${offset}${filter}`,
    view === "queue"
      ? { headers: { "X-Presentation-Session": presentationSession } }
      : {},
  );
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
  const [history, setHistory] = useState<Track[]>([]);
  const [playbackSelection, setPlaybackSelection] = useState<{
    track: Track;
    tracks: Track[];
    related: boolean;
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
  const lastView = useRef<View>("queue");
  if (listening) lastView.current = view;
  const listView = lastView.current;
  const [searches, setSearches] = useState<Record<string, string>>(() => ({
    queue: readLibraryLocation("queue").search ?? "",
    reviewed: readLibraryLocation("reviewed").search ?? "",
  }));
  const searchText = searches[listView] || "";
  const [genreId, setGenreId] = useState<number | null>(
    () => readLibraryLocation("queue").genreId ?? null,
  );
  const genre = listView === "queue" ? genreId : null;
  const search = useDebounced(searchText.trim());
  const scope = `${listView}:${search}:${genre ?? "all"}`;
  const query = useQuery({
    ...libraryQuery(listView, search, genre),
    enabled: listening,
  });
  const tracks =
    !listening && history.length ? history : (query.data?.items ?? []);
  const { playbackTracks, playingRelated } = usePlaybackTracks(
    playbackSelection,
    tracks,
  );
  useEffect(() => {
    if (view === "queue" && genre == null && query.data)
      void requestArtwork(query.data.items);
  }, [view, query.data, genre]);
  const records = useRef(tracks);
  records.current = tracks;
  const selected =
    tracks.find((track) => track.track_id === selection?.track_id) ?? selection;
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
    saveLibraryLocation(listView, { search: searchText });
  }, [listening, listView, searchText]);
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
    setPlaybackSelection({ track, tracks, related: false });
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
  const prefetch = useCallback((target: View) => {
    if (target === "queue" || target === "reviewed")
      void queryClient.prefetchQuery(libraryQuery(target));
  }, []);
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
        const offset = listView === "reviewed" ? current.items.length : 0;
        const data = await readLibraryPage(listView, offset, search, genre);
        const existing = new Set(current.items.map((track) => track.track_id));
        let scanned = offset + data.items.length;
        let exhausted = !data.items.length;
        if (listView === "queue")
          while (
            data.items.filter((track) => !existing.has(track.track_id)).length <
              50 &&
            scanned < (data.total || scanned)
          ) {
            const next = await readLibraryPage(
              listView,
              scanned,
              search,
              genre,
            );
            if (!next.items.length) {
              exhausted = true;
              break;
            }
            scanned += next.items.length;
            data.items.push(...next.items);
            data.total = next.total;
          }
        queryClient.setQueryData<LibraryPage>(queryKey, (latest) => ({
          ...data,
          items: [
            ...(latest?.items ?? current.items),
            ...data.items.filter((track) => !existing.has(track.track_id)),
          ],
          scanned,
          exhausted,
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
          (data) => (data ? { ...data, items: data.items.map(change) } : data),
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
        queryClient.setQueriesData<PersonProfile | InfiniteData<PersonProfile>>(
          { queryKey: ["people"] },
          (data) =>
            !data
              ? data
              : "pages" in data
                ? { ...data, pages: data.pages.map(profile) }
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
    };
  }
  function listState() {
    return {
      queue: query.data ?? null,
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
  const appending =
    append.scope === scope && (append.loading || !!append.error);
  return {
    contextView: listening ? listView : view,
    listView,
    searchText,
    search,
    genreId,
    setGenreId: (value: number | null) => {
      setGenreId(value);
      setSelection(null);
      setHistory([]);
      saveLibraryLocation("queue", {
        genreId: value,
        selected: null,
        scrollTop: 0,
        count: 0,
      });
    },
    setSearchText: (value: string) => {
      if (value !== searchText)
        saveLibraryLocation(listView, {
          search: value,
          scrollTop: 0,
          count: 0,
        });
      setSearches((current) => ({ ...current, [listView]: value }));
    },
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
    playTrack,
    review,
    pending,
    uncertain,
    playHistory: (track: Track, items: Track[]) => {
      setHistory(items);
      setSelection(track);
      setPlaybackSelection({ track, tracks: items, related: false });
    },
    playRelated: (track: Track, items: Track[]) => {
      setPlaybackSelection({ track, tracks: items, related: true });
    },
  };
}
export type LibraryState = ReturnType<typeof useLibrary>;
export function ReviewActions({
  track,
  library,
  orientation,
}: {
  track: Track;
  library: LibraryState;
  orientation?: "horizontal" | "vertical";
}) {
  return (
    <FeedbackActions
      name={track.title}
      orientation={orientation}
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
    async function send(id: number) {
      const key = `${presentation}:${id}`;
      if (
        document.visibilityState !== "visible" ||
        sent.current.has(key) ||
        pending.current.has(key)
      )
        return;
      pending.current.add(key);
      try {
        await api(
          "/api/outcomes/display",
          json("POST", { presentation_id: presentation, track_ids: [id] }),
        );
        sent.current.add(key);
      } catch {
        /* A later observation retries; the server also deduplicates. */
      } finally {
        pending.current.delete(key);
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
            void send(id);
          } else visible.delete(id);
        });
      },
      { threshold: 0.5 },
    );
    root.current
      .querySelectorAll<HTMLElement>(".track-row")
      .forEach((node) => observer.observe(node));
    const resume = () => visible.forEach((id) => void send(id));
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
  onPlay,
  onPerson,
}: {
  library: LibraryState;
  reviewed: boolean;
  onOpen: () => void;
  onPlay: (id: number) => void;
  onPerson: (id: number) => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const more = useRef<HTMLDivElement>(null);
  const { hasMore, loading, error, load } = library;
  useEffect(() => {
    const sentinel = more.current;
    if (!sentinel || !hasMore || loading || error) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          observer.disconnect();
          void load(true);
        }
      },
      { root: sentinel.closest("main"), rootMargin: "0px 0px 400px 0px" },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [hasMore, loading, error, load]);
  const scope = `${library.listView}:${library.search}`;
  const restoration = useRef({
    scope,
    saved: readLibraryLocation(library.listView),
    done: false,
  });
  if (restoration.current.scope !== scope) {
    restoration.current = {
      scope,
      saved: readLibraryLocation(library.listView),
      done: false,
    };
  }
  useEffect(() => {
    const state = restoration.current;
    if (library.listPending || loading || error || state.done) return;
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
      if (!restoration.current.done) return;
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
  const notice = queueNotice(library.queue?.assessment);
  const renderTrackSkeleton = () => (
    <div
      role="status"
      aria-label="Preparing your tracks"
      className="track-skeleton"
    >
      <span className="sr-only">Preparing your tracks…</span>
      <div className="list-heading" aria-hidden="true">
        <span className="column-track">Track</span>
        <span className="column-genre">Genre</span>
        <span className="column-djs">Played by</span>
        <span className="column-set">Latest sets</span>
        <span id="date-heading">{reviewed ? "Reviewed" : "Last played"}</span>
        <span>Review</span>
      </div>
      {Array.from({ length: 6 }, (_, index) => (
        <div
          className="track-row-skeleton pointer-events-none"
          aria-hidden="true"
          key={index}
        >
          <div className="track-entry">
            <Skeleton className="track-number mx-auto size-4" />
            <div className="track-providers">
              <Skeleton className="size-9" />
            </div>
            <div className="track-select-skeleton items-center">
              <Skeleton className="row-cover rounded-md" />
              <div className="space-y-2 min-w-0">
                <Skeleton className="h-4 w-2/3" />
                <Skeleton className="h-3 w-1/3" />
              </div>
            </div>
          </div>
          <div className="track-genre">
            <Skeleton className="h-[1.625rem] w-20 max-w-full rounded-full" />
          </div>
          <div className="track-facts">
            {[0, 1, 2].map((person) => (
              <Skeleton key={person} className="portrait size-9 rounded-full" />
            ))}
          </div>
          <div className="latest-set space-y-2">
            <Skeleton className="h-3 w-full" />
            <Skeleton className="h-3 w-2/3" />
          </div>
          <div className="last-seen">
            <Skeleton className="h-3 w-16 max-w-full" />
          </div>
          <div className="review-actions flex shrink-0 gap-1">
            {[0, 1, 2].map((action) => (
              <Skeleton key={action} className="size-8" />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
  const renderTracks = () => (
    <div
      id="tracks"
      ref={root}
      aria-label="Tracks"
      aria-busy={library.listPending && !library.error}
    >
      {library.listPending ? (
        library.error ? null : (
          renderTrackSkeleton()
        )
      ) : !library.tracks.length && library.search ? (
        <div className="empty-state">
          <h2>No matching tracks</h2>
          <p>Try another track title or artist.</p>
        </div>
      ) : !library.tracks.length ? (
        <div className="empty-state">
          <h2>
            {reviewed
              ? "No reviews here yet"
              : library.queue?.assessment?.withheld &&
                  !library.queue.assessment.ready
                ? "Waiting for taste assessments"
                : "Nothing to recommend yet"}
          </h2>
          <p>
            {library.queue?.assessment?.withheld &&
            !library.queue.assessment.ready
              ? "Your tracks are still here. Complete the assessments to see your recommendations."
              : library.queue?.assessment?.not_recommended
                ? "None of the assessed tracks are expected to suit your current taste."
                : "Start a dig to find what DJs are playing."}
          </p>
        </div>
      ) : (
        <>
          <div className="list-heading">
            <span className="column-track">Track</span>
            <span className="column-genre">Genre</span>
            <span className="column-djs">Played by</span>
            <span className="column-set">Latest sets</span>
            <span id="date-heading">
              {reviewed ? "Reviewed" : "Last played"}
            </span>
            <span>Review</span>
          </div>
          {library.tracks.map((track, index) => {
            const people = track.facts?.dj_people || [];
            const provider = primaryProviderLink(track);
            const providerLabel =
              provider?.label ||
              ({
                tidal: "Tidal",
                beatport: "Beatport",
                soundcloud: "SoundCloud",
              }[provider?.provider ?? ""] ??
                provider?.provider);
            const latestSets = (
              track.facts?.latest_sets ??
              (track.facts?.latest_set ? [track.facts.latest_set] : [])
            ).slice(0, 3);
            const moreSets =
              latestSets.length === 3
                ? Math.max(0, (track.facts?.sets || 0) - 3)
                : 0;
            const renderGenre = () => (
              <div className="track-genre">
                {track.primary_genre ? (
                  <Badge
                    variant="secondary"
                    className="max-w-full whitespace-normal break-words"
                  >
                    {track.primary_genre.label}
                  </Badge>
                ) : (
                  "—"
                )}
              </div>
            );
            const renderSelectorFacts = () => (
              <div className="track-facts">
                {people.slice(0, 5).map((person) => (
                  <Hint
                    key={person.person_id || person.name}
                    content={person.name}
                  >
                    <a
                      className="dj-profile"
                      href={`?view=people&person=${person.person_id}`}
                      aria-label={`Open ${person.name} profile`}
                      onClick={(event) => {
                        if (event.metaKey || event.ctrlKey) return;
                        event.preventDefault();
                        if (person.person_id) onPerson(person.person_id);
                      }}
                    >
                      <Portrait person={person} />
                    </a>
                  </Hint>
                ))}
                {people.length > 5 && (
                  <Hint
                    content={people
                      .slice(5)
                      .map((person) => person.name)
                      .join(", ")}
                  >
                    <span
                      className="portrait-count"
                      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text or a scrollable region.
                      tabIndex={0}
                      aria-label={`${people.length - 5} more DJs`}
                    >
                      +{people.length - 5}
                    </span>
                  </Hint>
                )}
                {!people.length && (track.facts?.djs?.join(", ") || "—")}
              </div>
            );
            const renderLatestSets = () => (
              <div className="latest-set">
                {latestSets.length
                  ? latestSets.map((set, index) => (
                      <span className="latest-set-entry" key={index}>
                        <Hint content={set}>
                          <span
                            className="set-name"
                            // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to the full set name tooltip.
                            tabIndex={0}
                          >
                            {set}
                          </span>
                        </Hint>
                        {index === 2 && moreSets > 0 && (
                          <span
                            className="set-count"
                            aria-label={`${moreSets} more sets`}
                          >
                            +{moreSets}
                          </span>
                        )}
                      </span>
                    ))
                  : "—"}
              </div>
            );
            const renderTrackEntry = () => (
              <div className="track-entry">
                <TrackPlaybackButton
                  track={track}
                  position={index + 1}
                  onPlay={onPlay}
                />
                <div className="track-providers">
                  {provider?.url && (
                    <Hint content={`Open in ${providerLabel}`}>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-9"
                        asChild
                      >
                        <ExternalLink
                          href={provider.url}
                          aria-label={`Open ${track.title} in ${providerLabel}`}
                        >
                          <ProviderIcon provider={provider.provider} />
                        </ExternalLink>
                      </Button>
                    </Hint>
                  )}
                </div>
                <Button
                  variant="ghost"
                  className="track-select"
                  data-track-id={track.track_id}
                  aria-current={
                    library.selected?.track_id === track.track_id
                      ? "true"
                      : "false"
                  }
                  onClick={() => {
                    library.select(track.track_id);
                    onOpen();
                  }}
                >
                  <Cover track={track} className="row-cover" />
                  <TrackTitle track={track} />
                </Button>
              </div>
            );
            return (
              // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Row clicks mirror the native select and play buttons inside.
              <div
                key={track.track_id}
                className={`track-row ${library.selected?.track_id === track.track_id ? "selected" : ""}`}
                data-outcome-track-id={track.track_id}
                onDoubleClick={(event) => {
                  const target = event.target;
                  if (
                    event.defaultPrevented ||
                    !(target instanceof Element) ||
                    !event.currentTarget.contains(target) ||
                    target.closest(
                      "a,button:not(.track-select),input,select,textarea,[role=button],[role=link],[role=checkbox],[role=combobox],[role=menuitem],[contenteditable]",
                    )
                  )
                    return;
                  if (isPlayable(track)) onPlay(track.track_id);
                }}
                onClick={(event) => {
                  const target = event.target;
                  if (
                    event.defaultPrevented ||
                    !(target instanceof Element) ||
                    !event.currentTarget.contains(target) ||
                    target.closest(
                      "a,button,input,select,textarea,[role=button],[role=link],[role=checkbox],[role=combobox],[role=menuitem],[contenteditable]",
                    )
                  )
                    return;
                  library.select(track.track_id);
                  onOpen();
                }}
              >
                {renderTrackEntry()}
                {renderGenre()}
                {renderSelectorFacts()}
                {renderLatestSets()}
                <time className="last-seen">
                  {dateLabel(
                    reviewed ? track.reviewed_at : track.facts?.last_seen,
                  )}
                </time>
                <ReviewActions track={track} library={library} />
              </div>
            );
          })}
        </>
      )}
    </div>
  );
  return (
    <>
      {notice && (
        <p id="notice" className="mb-5 text-sm text-muted-foreground">
          {notice}
        </p>
      )}
      <div id="error" hidden={!library.error || library.appending}>
        {library.error && !library.appending && (
          <Failure error={library.error} retry={() => void library.load()} />
        )}
      </div>
      {renderTracks()}
      {(library.hasMore || (library.appending && library.error)) && (
        <div ref={more} className="mt-5 min-h-8">
          {library.appending && library.error ? (
            <Failure
              error={library.error}
              retry={() => void library.load(true)}
            />
          ) : (
            <p role="status" className="text-sm text-muted-foreground">
              {library.loading ? "Loading more tracks…" : ""}
            </p>
          )}
        </div>
      )}
    </>
  );
}
function DetailSkeleton() {
  return (
    <Accordion
      type="multiple"
      defaultValue={["Related sets", "Credits", "Related tracks"]}
      className="detail-skeleton pointer-events-none"
      aria-hidden="true"
      inert
    >
      <InspectorSection title="Related sets" className="fact-section">
        <ul className="list-disc space-y-3 pl-5">
          {[0, 1, 2].map((row) => (
            <li key={row}>
              <Skeleton className="h-5 w-full" />
            </li>
          ))}
        </ul>
      </InspectorSection>
      <InspectorSection title="Credits" className="track-credits">
        {[0, 1, 2].map((row) => (
          <div className="credit-line" key={row}>
            <Skeleton className="portrait size-7" />
            <Skeleton className="h-4 w-24" />
          </div>
        ))}
      </InspectorSection>
      <InspectorSection title="Related tracks" className="related-tracks">
        <ul className="related-track-cards">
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
  library,
  onPerson,
  play,
}: {
  library: LibraryState;
  onPerson: (id: number) => void;
  play: (track: Track, tracks: Track[]) => void;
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
  const shown = library.detail.isPending && settled.data ? settled : incoming;
  const track = shown.track;
  if (!track)
    return (library.listPending || library.tracks?.length) && !library.error ? (
      <div id="detail" aria-busy="true">
        <TrackTransition trackId="pending" resetScroll>
          <div className="detail-display" inert>
            <DetailHeadingSkeleton />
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
        const link = (detail?.links ?? facts.links ?? track.links ?? []).find(
          (link) => link.provider === provider && link.url,
        );
        return link ? [link] : [];
      },
    );
    return { detail, facts, appearances, providerLinks };
  }
  const { detail, facts, appearances, providerLinks } = trackContext(track);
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
  const renderProviderLinks = () => (
    <div className="detail-providers mb-2 flex min-h-9 items-center">
      {!detail && !shown.error ? (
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
          {providerLinks.map((link) => {
            const label =
              link.label ||
              ({
                tidal: "Tidal",
                beatport: "Beatport",
                soundcloud: "SoundCloud",
              }[link.provider] ??
                link.provider);
            return (
              <Hint key={link.provider} content={`Open in ${label}`}>
                <Button variant="ghost" size="icon" className="size-9" asChild>
                  <ExternalLink
                    href={link.url}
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
    </div>
  );
  const renderRelatedSets = () => (
    <InspectorSection title="Related sets" className="fact-section">
      {!appearances.length && (
        <p className="mt-3 text-sm text-muted-foreground">
          No set details available yet.
        </p>
      )}
      {!!appearances.length && (
        <ul className="list-disc space-y-3 pl-5">
          {appearances.map((item, index) => (
            <li key={index}>
              <SetLink item={item} />
            </li>
          ))}
        </ul>
      )}
      {facts.signals?.some((signal) => signal.value != null) && (
        <dl className="profile-metadata">
          {facts.signals
            .filter((signal) => signal.value != null)
            .map((signal) => (
              <div key={signal.label}>
                <dt>{signal.label}:</dt>
                <dd>{signal.value}</dd>
              </div>
            ))}
        </dl>
      )}
    </InspectorSection>
  );
  const renderCredits = () => (
    <InspectorSection title="Credits" className="track-credits">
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
  const renderDetailHeading = () => (
    <div id="detail-heading" className="detail-heading">
      <Cover track={track} className="hero-cover" />
      <div className="detail-identity">
        {renderProviderLinks()}
        <h2>{track.title}</h2>
        <p className="text-muted-foreground">
          <ArtistLinks track={track} detail={detail} onPerson={onPerson} />
        </p>
        <TrackGenre
          key={track.track_id}
          trackId={track.track_id}
          owned={!!(track.owned || detail?.owned)}
          genre={detail ? detail.primary_genre : track.primary_genre}
        />
      </div>
    </div>
  );
  const renderDetailDisplay = () => (
    <div className="detail-display" inert={library.detail.isPending}>
      {!detail && !shown.error ? (
        <DetailHeadingSkeleton />
      ) : (
        renderDetailHeading()
      )}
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
            {renderRelatedSets()}
            {!!credits.size && renderCredits()}
            {!!detail.related_tracks?.length && (
              <InspectorSection
                title="Related tracks"
                className="related-tracks"
                help="Tracks in your collection that also appear in these sets."
              >
                <ul className="related-track-cards">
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
              <InspectorSection title="Charts and playlists">
                {facts.charts.map((chart) => (
                  <p key={chart}>{chart}</p>
                ))}
              </InspectorSection>
            )}
          </Accordion>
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
