import { MobilePanel } from "@/components/screen";
import { MobileListRow } from "@/components/mobile-list-row";
import { Cover } from "@/components/artwork";
import { useMobile } from "@/hooks/use-mobile";
import { SidebarDrawer } from "@/components/ui/sidebar-drawer";
import { usePhoneLayer } from "@/hooks/use-phone-navigation";
import { ChevronDown, ChevronUp, ListMusic } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackIdentity, TrackTitle } from "@/components/track-title";
import type { Track } from "@/lib/types";
import { TrackTransition } from "@/components/track-transition";
import {
  isPlayable,
  isQueuedTrack,
  primaryProviderLink,
  usePlayerLink,
} from "./playback";

type QueueProps = {
  tracks: Track[];
  includeReviewed?: boolean;
  previous?: Track | null;
  current: Track;
  onSelect?: (track: Track) => void;
};

export function QueueList({
  tracks,
  previous,
  current,
  onSelect,
  includeReviewed = false,
}: QueueProps) {
  const mobile = useMobile();
  const { preview: currentPreview } = usePlayerLink(current);
  const index = tracks.findIndex(
    (track) => track.track_id === current.track_id,
  );
  const upcoming = tracks
    .slice(index < 0 ? 0 : index + 1)
    .filter((track) => isQueuedTrack(track, includeReviewed));
  const row = (track: Track, active = false) => {
    const preview = active
      ? currentPreview
      : primaryProviderLink(track)?.playback_mode === "preview";
    const controls = {
      className: "play-queue-track",
      "data-playback-shortcuts": true,
      "aria-current": active || undefined,
      "aria-description": preview ? "Preview" : undefined,
      disabled: !onSelect || !isPlayable(track),
      onClick: () => onSelect?.(track),
    };
    return mobile ? (
      <MobileListRow
        key={track.track_id}
        variant="cover"
        chevron={false}
        leading={<Cover track={track} className="play-queue-cover" />}
        {...controls}
      >
        <TrackTitle track={track} />
      </MobileListRow>
    ) : (
      <Button key={track.track_id} variant="ghost" type="button" {...controls}>
        <TrackIdentity track={track} artworkClassName="play-queue-cover" />
      </Button>
    );
  };
  return (
    <div className="play-queue-scroll">
      <TrackTransition trackId={current.track_id}>
        <div>
          {previous && (
            <>
              <h3>Previous</h3>
              <MobilePanel variant="list">{row(previous)}</MobilePanel>
            </>
          )}
          <h3>Now playing</h3>
          <MobilePanel variant="list">{row(current, true)}</MobilePanel>
          <h3>
            Next up{" "}
            <span className="text-muted-foreground">· {upcoming.length}</span>
          </h3>
          {upcoming.length ? (
            <MobilePanel variant="list">
              {upcoming.map((track) => row(track))}
            </MobilePanel>
          ) : (
            <p className="px-2 text-sm text-muted-foreground">
              You’ve reached the end of this queue.
            </p>
          )}
        </div>
      </TrackTransition>
    </div>
  );
}

export function PhonePlayerNavigation({
  expanded,
  onToggle,
}: {
  expanded: boolean;
  onToggle: () => void;
}) {
  const [, changeQueue] = usePhoneLayer("queue");
  const Chevron = expanded ? ChevronUp : ChevronDown;
  return (
    <div className="player-navigation">
      <Button variant="ghost" aria-expanded={expanded} onClick={onToggle}>
        <Chevron /> {expanded ? "Now playing" : "Track details"}
      </Button>
      <Button
        variant="ghost"
        aria-label="Play queue"
        onClick={() => changeQueue("open")}
      >
        <ListMusic /> Queue
      </Button>
    </div>
  );
}

export function PlayQueue(props: QueueProps) {
  return (
    <SidebarDrawer
      title="Play queue"
      slot="play-queue"
      icon={<ListMusic />}
      description="Previous, current and upcoming tracks in playback order."
    >
      <QueueList {...props} />
    </SidebarDrawer>
  );
}
