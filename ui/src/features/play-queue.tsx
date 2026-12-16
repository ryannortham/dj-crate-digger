import { MobilePanel } from "@/components/screen";
import { MobileListRow } from "@/components/mobile-list-row";
import { Cover } from "@/components/artwork";
import { ProviderIcon } from "@/components/provider-icon";
import { providerLabel } from "@/lib/providers";
import { useMobile } from "@/hooks/use-mobile";
import { SidebarDrawer } from "@/components/ui/sidebar-drawer";
import { openPlayerPage, pageState } from "@/hooks/use-phone-navigation";
import { Info, ListMusic } from "lucide-react";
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

function restoreQueueScroll(viewport: HTMLDivElement | null) {
  if (viewport) viewport.scrollTop = pageState()?.playerScroll ?? 0;
}

export function QueueList({
  tracks,
  previous,
  current,
  onSelect,
  includeReviewed = false,
}: QueueProps) {
  const mobile = useMobile();
  const currentSource = usePlayerLink(current);
  const index = tracks.findIndex(
    (track) => track.track_id === current.track_id,
  );
  const upcoming = tracks
    .slice(index < 0 ? 0 : index + 1)
    .filter((track) => isQueuedTrack(track, includeReviewed));
  const row = (track: Track, active = false) => {
    const link = active ? currentSource.link : primaryProviderLink(track);
    const preview = active
      ? currentSource.preview
      : link?.playback_mode === "preview";
    const provider = link && (
      <ProviderIcon
        provider={link.provider}
        className={
          active ? "size-5 text-primary" : "size-5 text-muted-foreground"
        }
      />
    );
    const controls = {
      className: "play-queue-track",
      "data-playback-shortcuts": true,
      "aria-current": active || undefined,
      "aria-description": link
        ? providerLabel(link.provider, link.label) + (preview ? " preview" : "")
        : undefined,
      disabled: !onSelect || !isPlayable(track),
      onClick: () => onSelect?.(track),
    };
    return mobile ? (
      <MobileListRow
        key={track.track_id}
        variant="cover"
        chevron={false}
        leading={<Cover track={track} className="play-queue-cover" />}
        trailing={provider}
        {...controls}
      >
        <TrackTitle track={track} />
      </MobileListRow>
    ) : (
      <Button key={track.track_id} variant="ghost" type="button" {...controls}>
        <TrackIdentity track={track} artworkClassName="play-queue-cover" />
        {provider}
      </Button>
    );
  };
  return (
    <div
      className="play-queue-scroll"
      ref={mobile ? restoreQueueScroll : undefined}
    >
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
  onDetails,
}: {
  onDetails: () => void;
}) {
  return (
    <div className="player-navigation">
      <Button variant="ghost" aria-label="Track details" onClick={onDetails}>
        <Info /> Details
      </Button>
      <Button
        variant="ghost"
        aria-label="Play queue"
        onClick={() => openPlayerPage("queue")}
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
