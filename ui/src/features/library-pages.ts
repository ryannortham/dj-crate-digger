import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, type QueryFunctionContext } from "@tanstack/react-query";
import { api, queryClient } from "@/lib/api";
import type { Queue, Track, View } from "@/lib/types";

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
export const initialQueueSize = 12;
export const initialReviewedSize = 15;
const continuationLibrarySize = 25;
const maxPageSize = 200;
export const newScope = "queue::all";
export type LibraryPage = Queue & {
  scanned: number;
  exhausted: boolean;
  hidden?: number[];
  recheckOnReturn?: boolean;
};
export function libraryQuery(
  view: View,
  search = "",
  genreId: number | null = null,
) {
  const queryKey = search ? ["library", view, search] : ["library", view];
  if (genreId != null) queryKey.push(`genre:${genreId}`);
  return {
    queryKey,
    queryFn: async ({ signal }: QueryFunctionContext) => {
      const previous = queryClient.getQueryData<LibraryPage>(queryKey);
      const initial = view === "queue" ? initialQueueSize : initialReviewedSize;
      // Replace the loaded range in one cache update, so a returning listener
      // never falls back to the first page while we refresh the rest.
      const through = previous?.scanned ?? 0;
      let page = await readLibraryPage(
        view,
        0,
        search,
        genreId,
        Math.min(maxPageSize, Math.max(initial, through)),
        previous?.recheckOnReturn ? undefined : previous,
        signal,
      );
      while (through > initial && page.scanned < through && hasNextPage(page)) {
        const next = await readLibraryPage(
          view,
          page.scanned,
          search,
          genreId,
          Math.min(maxPageSize, through - page.scanned),
          undefined,
          signal,
        );
        if (next.order_key !== page.order_key) break;
        page = {
          ...next,
          items: [...page.items, ...next.items],
          hidden: [...(page.hidden ?? []), ...(next.hidden ?? [])],
        };
      }
      return page;
    },
  };
}
function hasLink(track: Track) {
  return !!(track?.links ?? track?.facts?.links)?.length;
}

function visibleTracks(tracks: Track[], hidden: number[]) {
  const now = Date.now();
  return tracks.filter((track) => {
    if (
      track?.artwork_retry_at &&
      Date.parse(track.artwork_retry_at) > now &&
      !hasLink(track)
    ) {
      hidden.push(track.track_id);
      return false;
    }
    return true;
  });
}

function returningPage(page: LibraryPage) {
  if (!page.recheckOnReturn) return page;
  // Apply known misses immediately without changing the player's cached queue.
  const hidden = [...(page.hidden ?? [])];
  const items = visibleTracks(page.items, hidden);
  return items.length ? { ...page, items, hidden } : undefined;
}

async function readLibraryPage(
  view: View,
  offset: number,
  search = "",
  genreId: number | null = null,
  limit = continuationLibrarySize,
  previous?: LibraryPage,
  signal?: AbortSignal,
): Promise<LibraryPage> {
  const filter =
    (search ? `&${search}` : "") +
    (view === "queue" && genreId != null ? `&genre_id=${genreId}` : "");
  const hidden: number[] = [];
  for (;;) {
    const data = await api<Queue>(
      view === "reviewed"
        ? `/api/tracks/reviewed?limit=${limit}&offset=${offset}${filter}`
        : `/api/queue?limit=${limit}&offset=${offset}${filter}`,
      {
        signal,
        headers:
          view === "queue"
            ? { "X-Presentation-Session": presentationSession }
            : undefined,
      },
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
      view === "queue" ? visibleTracks(data.items, hidden) : data.items;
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
    maxPageSize,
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
export function hasNextPage(page?: LibraryPage) {
  return (
    !!page && !page.exhausted && page.scanned < (page.total ?? page.scanned)
  );
}

export function useLibraryPages(
  listView: "queue" | "reviewed",
  search: string,
  genre: number | null,
  listening: boolean,
) {
  const [append, setAppend] = useState({
    scope: "",
    loading: false,
    error: "",
  });
  const fetching = useRef(new Set<string>());
  const scope = `${listView}:${search}:${genre ?? "all"}`;
  const options = libraryQuery(listView, search, genre);
  const query = useQuery({
    ...options,
    enabled: listening,
    staleTime: (query) => (query.state.data?.recheckOnReturn ? 0 : 30_000),
    select: returningPage,
  });
  useEffect(() => {
    const { queryKey } = libraryQuery(listView, search, genre);
    // The player can keep a disabled observer attached after navigation.
    // Stop a long refresh unless another active consumer still needs it.
    if (!listening) {
      void queryClient.cancelQueries({
        queryKey,
        exact: true,
        type: "inactive",
      });
      return;
    }
    if (listView !== "queue") return;
    return () => {
      // Keep the player's queue available, but don't flash unresolved rows on return.
      const page = queryClient.getQueryData<LibraryPage>(queryKey);
      if (page?.hidden?.length || page?.items.some((track) => !hasLink(track)))
        queryClient.setQueryData(queryKey, { ...page, recheckOnReturn: true });
    };
  }, [listening, listView, search, genre]);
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

  // A deliberate refresh starts a new visit at offset zero. Keep the old
  // rows mounted until the replacement arrives, including on failure.
  async function refreshQueue() {
    if (listView !== "queue" || fetching.current.has(scope)) return;
    setAppend({ scope, loading: false, error: "" });
    try {
      await queryClient.fetchQuery({
        queryKey: options.queryKey,
        staleTime: 0,
        networkMode: "offlineFirst",
        queryFn: ({ signal }) =>
          readLibraryPage(
            "queue",
            0,
            search,
            genre,
            initialQueueSize,
            undefined,
            signal,
          ),
      });
    } catch {
      // The list already reports fetch errors. A review can also cancel the read.
    }
  }

  const loadMore = useCallback(
    () => appendPage(scope, listView, search, genre),
    [appendPage, scope, listView, search, genre],
  );
  return {
    scope,
    query,
    source: { scope, options, loadMore },
    append,
    listening,
    refreshQueue,
    loadMore,
    loadNew: () => appendPage(newScope, "queue", "", null),
  };
}
