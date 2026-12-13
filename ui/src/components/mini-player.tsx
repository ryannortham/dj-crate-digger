import type { ReactNode } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackIdentity } from "@/components/track-title";
import type { Track } from "@/lib/types";

export function MiniPlayer({
  track,
  preview,
  onOpen,
  onDismiss,
  state,
  children,
}: {
  track: Track;
  preview?: boolean;
  onOpen: () => void;
  onDismiss?: () => void;
  state?: {
    duration: number;
    time: number;
    playing: boolean;
    loading: boolean;
  };
  children: ReactNode;
}) {
  return (
    <div className="mobile-mini">
      <Button
        variant="ghost"
        className="mini-identity"
        onClick={onOpen}
        aria-label={`Now playing: ${track.title}`}
      >
        <TrackIdentity
          track={track}
          artworkClassName="player-cover"
          playbackLabel={preview ? "Preview" : undefined}
          id="playing"
        />
      </Button>
      {children}
      {onDismiss && !state?.playing && !state?.loading && (
        <Button
          variant="ghost"
          size="icon"
          className="size-11"
          aria-label="Dismiss player"
          onClick={onDismiss}
        >
          <X />
        </Button>
      )}
      {state && state.duration > 0 && (
        <progress
          className="mini-progress"
          aria-label="Playback progress"
          max={state.duration}
          value={state.time}
        />
      )}
    </div>
  );
}
