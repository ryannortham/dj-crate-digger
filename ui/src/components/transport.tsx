import type { ReactNode } from "react";
import { LoaderCircle, Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export function PlaybackIcon({
  loading,
  playing,
  className,
}: {
  loading: boolean;
  playing: boolean;
  className?: string;
}) {
  const Icon = loading ? LoaderCircle : playing ? Pause : Play;
  return (
    <Icon
      aria-hidden="true"
      className={cn(className, loading && "motion-safe:animate-spin")}
    />
  );
}

export function Transport({
  queue,
  volume,
  loading,
  playing,
  previous,
  play,
  next,
}: {
  queue?: ReactNode;
  volume?: ReactNode;
  loading: boolean;
  playing: boolean;
  previous?: () => void;
  play?: () => void;
  next?: () => void;
}) {
  return (
    <div className="transport flex flex-wrap items-center justify-center gap-2">
      {queue}
      <Button
        variant="ghost"
        size="icon-sm"
        className="transport-secondary rounded-full"
        aria-label="Previous track"
        disabled={!previous}
        onClick={previous}
      >
        <SkipBack />
      </Button>
      <Button
        variant="ghost"
        size="icon"
        className="rounded-full bg-muted"
        aria-busy={loading}
        data-playback-toggle
        aria-keyshortcuts="Space"
        tooltip="Play/pause (Space)"
        aria-label={loading ? "Loading…" : playing ? "Pause" : "Play"}
        disabled={loading || !play}
        onClick={play}
      >
        <PlaybackIcon loading={loading} playing={playing} />
      </Button>
      <Button
        variant="ghost"
        size="icon-sm"
        className="transport-secondary rounded-full"
        aria-label="Next track"
        disabled={!next}
        onClick={next}
      >
        <SkipForward />
      </Button>
      {volume}
    </div>
  );
}
