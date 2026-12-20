import { useMemo, type Dispatch, type SetStateAction } from "react";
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
  orderedScope?: string;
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
  listScope: string | undefined,
  awaitingList: boolean,
) {
  const detached =
    !!selection?.orderedScope && selection.orderedScope !== listScope;
  const contextTracks = useMemo(() => {
    if (!selection) return tracks;
    if (selection.related || detached || selection.backfill)
      return selection.tracks;
    return selection.orderedScope
      ? inPlaybackOrder(selection.tracks, tracks)
      : tracks;
  }, [selection, tracks, detached]);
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
  const playingRelated =
    lostPlaybackContext ||
    detached ||
    !!selection?.related ||
    !!selection?.backfill;

  const playbackScope = playingRelated ? undefined : listScope;
  return { playbackTracks, playbackScope, playingRelated, recommendations };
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
  const { scope, query, append } = pages;
  // A saved recording can load before its list. Wait for the first page
  // before deciding that it has disappeared and switching to New.
  const awaitingList = pages.listening && query.isPending;
  const listScope =
    awaitingList || tracks === query.data?.items ? scope : undefined;
  const { playbackTracks, playbackScope, playingRelated, recommendations } =
    usePlaybackTracks(selection, tracks, listScope, awaitingList);
  const index = (id: number) =>
    playbackTracks.findIndex((item) => item.track_id === id);
  const orderedScope = selection?.orderedScope ?? playbackScope;
  function reorderPlayback(fromId: number, toId: number) {
    if (!selection) return;
    const current = index(selection.track.track_id);
    const from = index(fromId);
    const to = index(toId);
    if (current < 0 || from <= current || to <= current || from === to) return;
    setSelection({
      ...selection,
      tracks: arrayMove(playbackTracks, from, to),
      orderedScope,
      related: !orderedScope,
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
      orderedScope,
      related: !orderedScope,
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
        return backfill ? pages.loadNew() : pages.loadMore();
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
