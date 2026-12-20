import type { Track } from "@/lib/types";
import { canPlay } from "@/lib/providers";

export const isPlayable = (track: Track) => !!track.links?.some(canPlay);
export const isQueuedTrack = (track: Track, includeReviewed = false) =>
  isPlayable(track) &&
  (includeReviewed ||
    !(track.verdict !== undefined ? track.verdict : track.review));
export const primaryProviderLink = (track: Track) =>
  track.links?.find(canPlay) || track.links?.[0];

export function adjacentPlayableTrack(
  tracks: Track[],
  trackId: number | undefined,
  direction: -1 | 1,
  includeReviewed = false,
) {
  const current = tracks.findIndex((track) => track.track_id === trackId);
  if (current < 0) return;
  for (
    let index = current + direction;
    index >= 0 && index < tracks.length;
    index += direction
  ) {
    if (
      direction === 1
        ? isQueuedTrack(tracks[index], includeReviewed)
        : isPlayable(tracks[index])
    )
      return tracks[index];
  }
}
