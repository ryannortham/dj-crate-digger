import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  type MouseEvent,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import { milliseconds } from "@/components/card-entrance";
import { MobilePanel } from "@/components/screen";
import { ListLoading } from "@/components/shared";
import { useInfiniteScroll } from "@/hooks/use-infinite-scroll";
import type { LibraryState } from "./library";
import { QueueSort } from "./queue-sort";
import { MobileListRow } from "@/components/mobile-list-row";
import { Cover } from "@/components/artwork";
import { providerLabel } from "@/lib/providers";
import { useMobile } from "@/hooks/use-mobile";
import { SidebarDrawer } from "@/components/ui/sidebar-drawer";
import { openPlayerPage, pageState } from "@/hooks/use-phone-navigation";
import { ListMusic, Pin, PinOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TrackIdentity, TrackTitle } from "@/components/track-title";
import type { Track } from "@/lib/types";
import { TrackTransition } from "@/components/track-transition";
import {
  isPlayable,
  isQueuedTrack,
  primaryProviderLink,
} from "./playback-tracks";
import { usePlayerLink } from "./playback";

type QueuePosition = RefObject<{ track: number; top: number } | null>;

type QueueProps = {
  tracks: Track[];
  includeReviewed?: boolean;
  continuation?: LibraryState["continuation"];
  current: Track;
  onSelect?: (track: Track) => void;
  onReorder?: (fromId: number, toId: number) => void;
};

type QueueFrame = { id: number; top: number; bottom: number };

function QueueFooter({
  page,
}: {
  page: NonNullable<QueueProps["continuation"]>;
}) {
  const sentinel = useRef<HTMLDivElement>(null);
  const { refill } = page;
  useEffect(() => {
    // Opening the queue should refill it even while playback is paused.
    void refill?.();
  }, [refill]);
  useInfiniteScroll(sentinel, {
    scope: page.scope,
    enabled: !refill,
    hasNextPage: page.more,
    isFetching: page.loading,
    waitForScroll: true,
    onLoad: page.loadMore,
  });
  return (
    <>
      <div ref={sentinel} className="h-px" aria-hidden="true" />
      {page.loading ? (
        <ListLoading label="Loading more tracks" />
      ) : page.failed ? (
        <Button
          variant="outline"
          className="w-full"
          onClick={() => void page.loadMore()}
        >
          Retry loading tracks
        </Button>
      ) : null}
    </>
  );
}

function promoteTrack(
  content: HTMLElement,
  outgoing: HTMLElement,
  frame: QueueFrame,
) {
  const card = content.querySelector<HTMLElement>(".queue-current")!;
  const heading = card.nextElementSibling!;
  const tail = heading.nextElementSibling!;
  const style = getComputedStyle(content);
  const timing = {
    duration: milliseconds(style, "--motion-player"),
    easing: style.getPropertyValue("--ease-standard").trim(),
    fill: "both" as const,
  };
  const from = frame.top - card.getBoundingClientRect().top;
  const shift = frame.bottom - tail.getBoundingClientRect().top;
  // Clip the old list just above the chosen card. The live card and the
  // remaining list travel independently to make room for the Next up heading.
  outgoing.style.height =
    Math.max(0, frame.top - content.getBoundingClientRect().top) + "px";
  outgoing.style.zIndex = "2";
  const previous = outgoing.lastElementChild as HTMLElement;
  outgoing.replaceChildren(previous);
  const chosen = previous.querySelector(`[data-queue-track="${frame.id}"]`);
  if (chosen)
    previous.style.translate = `0 ${frame.top - chosen.getBoundingClientRect().top}px`;
  const slide = card.animate(
    { transform: [`translateY(${from}px)`, "none"] },
    timing,
  );
  slide.id = "queue-promote";
  return [
    slide,
    tail.animate({ transform: [`translateY(${shift}px)`, "none"] }, timing),
    card.previousElementSibling!.animate({ opacity: [0, 0, 1] }, timing),
    heading.animate({ opacity: [0, 0, 1] }, timing),
    outgoing.animate(
      {
        transform: ["none", `translateY(-${Math.max(0, from)}px)`],
        opacity: [1, 0, 0],
      },
      timing,
    ),
  ];
}

export function QueueList({
  tracks,
  continuation,
  current,
  onSelect,
  onReorder,
  includeReviewed = false,
  position,
}: QueueProps & { position?: QueuePosition }) {
  const mobile = useMobile();
  const viewport = useRef<HTMLDivElement>(null);
  const previousTrack = useRef(current.track_id);
  const pending = useRef<QueueFrame | null>(null);
  useLayoutEffect(() => {
    // Only restore a browsing position when Back returns to the same song.
    const saved =
      mobile && previousTrack.current === current.track_id ? pageState() : null;
    previousTrack.current = current.track_id;
    const list = viewport.current;
    if (!list) return;
    const docked = position?.current;
    list.scrollTop =
      docked?.track === current.track_id
        ? docked.top
        : saved?.queueScrollTrack === current.track_id
          ? (saved.playerScroll ?? 0)
          : 0;
    if (pending.current?.id === current.track_id) {
      viewport.current
        ?.querySelector<HTMLElement>(
          ".track-transition > .track-transition-content .play-queue-track[aria-current]",
        )
        ?.focus({ preventScroll: true });
      pending.current = null;
    }
    // A route change can replace the portal host without changing the song.
    return () => {
      if (position)
        position.current = { track: current.track_id, top: list.scrollTop };
    };
  }, [current.track_id, mobile, position]);
  function animateChange(content: HTMLElement, outgoing: HTMLElement) {
    const frame = pending.current;
    if (frame?.id === current.track_id)
      return promoteTrack(content, outgoing, frame);
  }
  const currentSource = usePlayerLink(current);
  const index = tracks.findIndex(
    (track) => track.track_id === current.track_id,
  );
  const upcoming = useMemo(
    () =>
      tracks
        .slice(index < 0 ? 0 : index + 1)
        .filter((track) => isQueuedTrack(track, includeReviewed)),
    [tracks, index, includeReviewed],
  );
  const row = (track: Track, active = false) => {
    const link = active ? currentSource.link : primaryProviderLink(track);
    const preview = active
      ? currentSource.preview
      : link?.playback_mode === "preview";
    const controls = {
      className: "play-queue-track",
      "data-queue-track": track.track_id,
      "data-playback-shortcuts": true,
      "aria-current": active || undefined,
      "aria-description": link
        ? providerLabel(link.provider, link.label) + (preview ? " preview" : "")
        : undefined,
      disabled: !onSelect || !isPlayable(track),
      onClick: (event: MouseEvent<HTMLButtonElement>) => {
        const list = viewport.current;
        if (!mobile && list && !active) {
          const { top, bottom } = event.currentTarget.getBoundingClientRect();
          pending.current = {
            id: track.track_id,
            top,
            bottom,
          };
          list.scrollTop = 0;
        }
        onSelect?.(track);
      },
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
    <div
      className="play-queue-scroll"
      data-infinite-scroll-root=""
      ref={viewport}
    >
      <TrackTransition trackId={current.track_id} animateChange={animateChange}>
        <div>
          <h3>Now playing</h3>
          <MobilePanel variant="list" className="queue-current">
            {row(current, true)}
          </MobilePanel>
          <h3>
            Next up{" "}
            <span className="text-muted-foreground">· {upcoming.length}</span>
          </h3>
          <div>
            {upcoming.length ? (
              <MobilePanel variant="list">
                {onReorder && upcoming.length > 1 ? (
                  <QueueSort
                    key={current.track_id}
                    tracks={upcoming}
                    row={row}
                    onReorder={onReorder}
                  />
                ) : (
                  upcoming.map((track) => row(track))
                )}
              </MobilePanel>
            ) : !continuation?.more && !continuation?.failed ? (
              <p className="px-2 text-sm text-muted-foreground">
                You’ve reached the end of this queue.
              </p>
            ) : null}
          </div>
        </div>
      </TrackTransition>
      {continuation && (
        <QueueFooter key={current.track_id} page={continuation} />
      )}
    </div>
  );
}

export function PhoneQueueButton() {
  return (
    <Button
      variant="ghost"
      size="icon"
      className="player-queue-action"
      aria-label="Play queue"
      onClick={() => openPlayerPage("queue")}
    >
      <ListMusic />
    </Button>
  );
}

export const QueueDock = createContext<{
  pinned: boolean;
  target: HTMLElement | null;
  setPinned: (pin: boolean) => void;
} | null>(null);

export function PlayQueue(props: QueueProps) {
  const dock = useContext(QueueDock);
  const position = useRef<QueuePosition["current"]>(null);
  if (dock?.pinned) {
    return (
      <>
        <Button
          variant="ghost"
          size="icon"
          className="rounded-full bg-accent text-primary"
          tooltip="Unpin play queue"
          aria-label="Play queue"
          aria-pressed="true"
          onClick={() => dock.setPinned(false)}
        >
          <ListMusic />
        </Button>
        {dock.target &&
          createPortal(
            <>
              <div className="flex items-center justify-between px-5 py-4">
                <h2 className="text-lg font-semibold">Play queue</h2>
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label="Unpin play queue"
                  className="queue-unpin"
                  tooltip="Unpin play queue"
                  onClick={() => dock.setPinned(false)}
                >
                  <PinOff />
                </Button>
              </div>
              <QueueList {...props} position={position} />
            </>,
            dock.target,
          )}
      </>
    );
  }
  return (
    <SidebarDrawer
      title="Play queue"
      slot="play-queue"
      icon={<ListMusic />}
      action={
        dock && (
          <Button
            size="icon"
            variant="ghost"
            aria-label="Pin play queue"
            tooltip="Pin play queue"
            onClick={() => dock.setPinned(true)}
          >
            <Pin />
          </Button>
        )
      }
      description="Current and upcoming tracks in playback order."
    >
      <QueueList {...props} />
    </SidebarDrawer>
  );
}
