import type { MouseEvent } from "react";
import type { Track } from "@/lib/types";
import { useVisibleGenre } from "@/lib/visible-genres";

function revealTruncatedText(event: MouseEvent<HTMLElement>) {
  const element = event.currentTarget;
  element.title =
    element.scrollWidth > element.clientWidth ? element.textContent || "" : "";
}

export function TrackTitle({
  track,
}: {
  track: Pick<Track, "title" | "artist" | "track_id" | "primary_genre">;
}) {
  const ref = useVisibleGenre<HTMLSpanElement>(track);
  return (
    <span ref={ref} className="track-title">
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Native hover text only; the full text is already available to assistive technology. */}
      <strong onMouseEnter={revealTruncatedText}>{track.title}</strong>
      <span onMouseEnter={revealTruncatedText}>{track.artist}</span>
    </span>
  );
}
