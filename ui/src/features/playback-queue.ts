import { useEffect, useMemo, type Dispatch, type SetStateAction } from "react";
import { useQuery } from "@tanstack/react-query";
import { arrayMove } from "@dnd-kit/sortable";
import type { Track } from "@/lib/types";
import {
  hasNextPage,
  libraryQuery,
  newScope,
  type useLibraryPages,
} from "./library-pages";
import { isQueuedTrack } from "./playback-tracks";

const refillBelow = 10;

export type PlaybackSelection = {
  track: Track;
  tracks: Track[];
  related: boolean;
  includeReviewed: boolean;
  source?: ReturnType<typeof useLibraryPages>["source"];
  skipped?: Set<number>;
  // Reviewed downloads and other source tracks keep their original eligibility.
  backfill?: { scope: string; sourceIds: Set<number> };
};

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

// Refresh metadata and append newly loaded tracks in source order without
// moving earlier tracks ahead of the current song when the library refreshes.
function inPlaybackOrder(ordered: Track[], tracks: Track[]) {
  if (!ordered.length || ordered === tracks) return tracks;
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
  pages: ReturnType<typeof useLibraryPages>,
  setSelection: Dispatch<SetStateAction<PlaybackSelection | null>>,
) {
  // The visible list can change filters, unmount or withhold rows during
  // artwork rechecks. Observe the original pages independently of that view.
  const source = selection?.source;
  const query = useQuery({
    ...(source ?? pages.source).options,
    enabled: false,
  });
  const awaitingList = !!source && query.isPending;
  const contextTracks = useMemo(() => {
    if (!selection) return tracks;
    if (!source || selection.backfill || !query.data) return selection.tracks;
    return inPlaybackOrder(selection.tracks, query.data.items);
  }, [selection, source, query.data, tracks]);

  const lostPlaybackContext =
    !awaitingList &&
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
  // A list refresh may replace the cache with only its first page. Retain
  // appended and backfilled tracks in the session before that happens.
  useEffect(() => {
    if (
      selection &&
      !lostPlaybackContext &&
      playbackTracks.length > selection.tracks.length
    ) {
      setSelection((current) =>
        current === selection
          ? { ...current, tracks: playbackTracks }
          : current,
      );
    }
  }, [playbackTracks, selection, setSelection, lostPlaybackContext]);
  const playbackScope = lostPlaybackContext ? undefined : source?.scope;
  const playingRelated =
    !playbackScope ||
    playbackScope !== pages.scope ||
    !pages.listening ||
    !!selection?.backfill;
  return {
    playbackTracks,
    playbackScope,
    playingRelated,
    recommendations,
    query,
    awaitingList,
  };
}

export function usePlaybackQueue({
  selection,
  setSelection,
  tracks,
  pages,
  followTrack,
}: {
  selection: PlaybackSelection | null;
  setSelection: Dispatch<SetStateAction<PlaybackSelection | null>>;
  tracks: Track[];
  pages: ReturnType<typeof useLibraryPages>;
  followTrack: (track: Track) => void;
}) {
  const { append } = pages;
  const {
    playbackTracks,
    playbackScope,
    playingRelated,
    recommendations,
    query,
    awaitingList,
  } = usePlaybackTracks(selection, tracks, pages, setSelection);
  const index = (id: number) =>
    playbackTracks.findIndex((item) => item.track_id === id);
  function reorderPlayback(fromId: number, toId: number) {
    if (!selection) return;
    const current = index(selection.track.track_id);
    const from = index(fromId);
    const to = index(toId);
    if (current < 0 || from <= current || to <= current || from === to) return;
    setSelection({
      ...selection,
      tracks: arrayMove(playbackTracks, from, to),
    });
  }
  function playFromQueue(track: Track) {
    if (!selection) return;
    const from = index(selection.track.track_id);
    const to = index(track.track_id);
    if (to < from || to < 0) return;
    const skipped = new Set(selection.skipped);
    for (const item of playbackTracks.slice(from + 1, to))
      skipped.add(item.track_id);
    if (!playingRelated) followTrack(track);
    setSelection({
      ...selection,
      track,
      tracks: playbackTracks,
      skipped,
    });
  }
  function queueContinuation() {
    if (!selection) return;
    const backfill = selection.backfill;
    const origin = backfill?.scope ?? playbackScope ?? newScope;
    // Exhaust the original list first. A queue opened from another screen
    // continues from the top of unfiltered Listen → New.
    const originalList =
      playbackScope &&
      (awaitingList || playbackScope === newScope || hasNextPage(query.data));
    if (!backfill && !originalList) {
      // Keep the same cursor if the last source page arrives after audio ends.
      const start = () =>
        setSelection((current) =>
          current !== selection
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
      (!backfill && awaitingList) ||
      source.isFetching ||
      (append.scope === pageScope && append.loading);
    const failed =
      source.isError || (append.scope === pageScope && !!append.error);
    return {
      scope: origin,
      more: !failed && (loading || hasNextPage(source.data)),
      loading,
      failed,
      loadMore: () => {
        if (source.isError) return source.refetch();
        return backfill ? pages.loadNew() : selection.source?.loadMore();
      },
    };
  }
  const page = queueContinuation();
  // Scrolling can request any remaining page. Unattended playback only
  // needs to fetch when there are fewer than ten playable tracks ahead.
  const refill =
    page?.more &&
    !page.loading &&
    selection &&
    needsRefill(playbackTracks, selection)
      ? page.loadMore
      : undefined;

  return {
    playbackTracks,
    playingRelated,
    playbackScope,
    reorderPlayback,
    playFromQueue,
    continuation: page && { ...page, refill },
    playbackIncludesReviewed: selection?.includeReviewed ?? false,
  };
}
