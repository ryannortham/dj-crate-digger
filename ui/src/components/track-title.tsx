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
}: {
  as: "strong" | "span";
  text: string;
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
        <Tag ref={ref}>{text}</Tag>
      </TooltipTrigger>
      <TooltipContent>{text}</TooltipContent>
    </Tooltip>
  );
}

export function TrackTitle({
  track,
  id,
}: {
  id?: string;
  track: Pick<Track, "title" | "artist" | "track_id" | "primary_genre">;
}) {
  const ref = useVisibleGenre<HTMLSpanElement>(track);
  return (
    <span ref={ref} id={id} className="track-title">
      <TruncatedText as="strong" text={track.title} />
      <TruncatedText as="span" text={track.artist} />
    </span>
  );
}

export function TrackIdentity({
  track,
  artworkClassName = "row-cover",
  id,
}: {
  track: Track;
  artworkClassName?: string;
  id?: string;
}) {
  return (
    <>
      <Cover track={track} className={artworkClassName} />
      <TrackTitle track={track} id={id} />
    </>
  );
}
