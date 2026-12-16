import { MobilePanel } from "@/components/screen";
import type { ReactNode } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PlayerTrackTransition } from "./track-transition";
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
    <MobilePanel className="mobile-mini">
      <Button
        variant="ghost"
        className="mini-identity"
        onClick={onOpen}
        aria-label={`Now playing: ${track.title}`}
        // oxlint-disable-next-line jsx-a11y/role-supports-aria-props -- ARIA 1.3 global description.
        aria-description={preview ? "Preview" : undefined}
      >
        <PlayerTrackTransition trackId={track.track_id}>
          <TrackIdentity
            track={track}
            artworkClassName="player-cover"
            player
            id="playing"
          />
        </PlayerTrackTransition>
      </Button>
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
      {children}
      {state && state.duration > 0 && (
        <progress
          className="mini-progress"
          aria-label="Playback progress"
          max={state.duration}
          value={state.time}
        />
      )}
    </MobilePanel>
  );
}
