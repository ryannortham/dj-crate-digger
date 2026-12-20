import type { ReactNode } from "react";
import { LoaderCircle, Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export function PlaybackIcon({
  loading,
  playing,
  nowPlaying,
  className,
}: {
  loading: boolean;
  playing: boolean;
  nowPlaying?: boolean;
  className?: string;
}) {
  const Icon = loading ? LoaderCircle : playing ? Pause : Play;
  if (nowPlaying) {
    // Keep the layers mounted so an interrupted fade reverses from its current frame.
    return (
      <span className="now-playing-icon" aria-hidden="true">
        <Play data-active={Icon === Play} />
        <Pause data-active={Icon === Pause} />
        <LoaderCircle
          data-active={loading}
          className="motion-safe:animate-spin"
        />
      </span>
    );
  }
  return (
    <Icon
      aria-hidden="true"
      className={cn(className, loading && "motion-safe:animate-spin")}
    />
  );
}

export function Transport({
  preview,
  nowPlaying,
  loading,
  showSpinner = loading,
  playing,
  previous,
  play,
  next,
  trailing,
}: {
  loading: boolean;
  showSpinner?: boolean;
  playing: boolean;
  preview?: boolean;
  nowPlaying?: boolean;
  previous?: () => void;
  play?: () => void;
  next?: () => void;
  trailing?: ReactNode;
}) {
  const controls = (
    <div className="transport flex flex-wrap items-center justify-center gap-2">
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
        // oxlint-disable-next-line jsx-a11y/role-supports-aria-props -- ARIA 1.3 global description.
        aria-description={preview ? "Preview" : undefined}
        tooltip="Play/pause (Space)"
        aria-label={loading ? "Loading…" : playing ? "Pause" : "Play"}
        disabled={loading || !play}
        onClick={play}
      >
        <PlaybackIcon
          loading={showSpinner}
          playing={playing}
          nowPlaying={nowPlaying}
        />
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
    </div>
  );
  if (!trailing) return controls;
  return (
    <div className="transport-row">
      {controls}
      {trailing}
    </div>
  );
}
