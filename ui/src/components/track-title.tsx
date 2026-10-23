import type { Track } from "@/lib/types";

export function TrackTitle({
  track,
}: {
  track: Pick<Track, "title" | "artist">;
}) {
  return (
    <span className="track-title">
      <strong>{track.title}</strong>
      <span>{track.artist}</span>
    </span>
  );
}
