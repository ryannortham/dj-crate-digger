import { Cover } from "@/components/artwork";
import { ScrollingTitle } from "@/components/scrolling-title";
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
  scroll,
}: {
  as: "strong" | "span";
  text: string;
  scroll?: boolean;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <Tooltip
      disableHoverableContent
      open={open}
      onOpenChange={(next) => {
        const element = scroll ? ref.current?.firstElementChild : ref.current;
        setOpen(
          !!(next && element && element.scrollWidth > element.clientWidth),
        );
      }}
    >
      <TooltipTrigger asChild>
        <Tag ref={ref}>{scroll ? <ScrollingTitle text={text} /> : text}</Tag>
      </TooltipTrigger>
      <TooltipContent>{text}</TooltipContent>
    </Tooltip>
  );
}

export function TrackTitle({
  track,
  id,
  miniPlayer,
}: {
  miniPlayer?: boolean;
  id?: string;
  track: Pick<Track, "title" | "artist" | "track_id" | "primary_genre">;
}) {
  const ref = useVisibleGenre<HTMLSpanElement>(track);
  return (
    <span
      ref={ref}
      id={id}
      className="track-title"
      data-track-motion={miniPlayer ? "metadata" : undefined}
    >
      <TruncatedText as="strong" text={track.title} scroll={miniPlayer} />
      <TruncatedText as="span" text={track.artist} />
    </span>
  );
}

export function TrackIdentity({
  track,
  artworkClassName = "row-cover",
  player,
  id,
}: {
  track: Track;
  artworkClassName?: string;
  player?: boolean;
  id?: string;
}) {
  return (
    <>
      <Cover
        track={track}
        className={artworkClassName}
        player={player ? "compact" : undefined}
      />
      <TrackTitle track={track} id={id} miniPlayer={player} />
    </>
  );
}
