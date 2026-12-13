import { Cover } from "@/components/artwork";
import { useRef, useState } from "react";
import type { Track } from "@/lib/types";
import { useVisibleGenre } from "@/lib/visible-genres";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

function TruncatedText({
  as: Tag,
  text,
  prefix,
}: {
  as: "strong" | "span";
  text: string;
  prefix?: string;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <Tooltip
      disableHoverableContent
      open={open}
      onOpenChange={(next) => {
        const element = ref.current;
        setOpen(
          !!(next && element && element.scrollWidth > element.clientWidth),
        );
      }}
    >
      <TooltipTrigger asChild>
        <Tag ref={ref}>
          {prefix && <small className="row-listening-mode">{prefix} · </small>}
          {text}
        </Tag>
      </TooltipTrigger>
      <TooltipContent>{text}</TooltipContent>
    </Tooltip>
  );
}

export function TrackTitle({
  track,
  playbackLabel,
  id,
}: {
  id?: string;
  playbackLabel?: string;
  track: Pick<Track, "title" | "artist" | "track_id" | "primary_genre">;
}) {
  const ref = useVisibleGenre<HTMLSpanElement>(track);
  return (
    <span ref={ref} id={id} className="track-title">
      <TruncatedText as="strong" text={track.title} />
      <TruncatedText as="span" text={track.artist} prefix={playbackLabel} />
    </span>
  );
}

export function TrackIdentity({
  track,
  playbackLabel,
  artworkClassName = "row-cover",
  id,
}: {
  track: Track;
  playbackLabel?: string;
  artworkClassName?: string;
  id?: string;
}) {
  return (
    <>
      <Cover track={track} className={artworkClassName} />
      <TrackTitle track={track} playbackLabel={playbackLabel} id={id} />
    </>
  );
}
