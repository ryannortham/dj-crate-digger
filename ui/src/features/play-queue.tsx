import { useLayoutEffect, useRef, useState } from "react";
import { usePhoneLayer } from "@/hooks/use-phone-navigation";
import { useMobile } from "@/hooks/use-mobile";
import { Drawer } from "@base-ui/react/drawer";
import { ChevronDown, ListMusic, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Cover } from "@/components/artwork";
import type { Track } from "@/lib/types";
import { useSidebarOverlayStyle } from "@/hooks/use-sidebar-overlay-style";
import { TrackTransition } from "@/components/track-transition";
import { isPlayable, isQueuedTrack } from "./playback";

export function PlayQueue({
  tracks,
  previous,
  current,
  onSelect,
  includeReviewed = false,
}: {
  tracks: Track[];
  includeReviewed?: boolean;
  previous?: Track | null;
  current: Track;
  onSelect?: (track: Track) => void;
}) {
  const sidebarStyle = useSidebarOverlayStyle();
  const mobile = useMobile();
  const [queue, changeQueue] = usePhoneLayer("queue");
  const [desktopOpen, setDesktopOpen] = useState(false);
  const open = mobile ? !!queue : desktopOpen;
  const [sheetContainer, setSheetContainer] = useState<HTMLElement | null>(
    null,
  );
  const [bottom, setBottom] = useState(0);
  const popup = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const player = trigger.current?.closest("footer, #sheet-embed");
    if (!player) return;
    const measure = () =>
      setBottom(
        player.id === "sheet-embed"
          ? 0
          : window.innerHeight - player.getBoundingClientRect().top,
      );
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(player);
    window.addEventListener("resize", measure);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [open]);
  const index = tracks.findIndex(
    (track) => track.track_id === current.track_id,
  );
  const upcoming = tracks
    .slice(index < 0 ? 0 : index + 1)
    .filter((track) => isQueuedTrack(track, includeReviewed));
  const row = (track: Track, active = false) => (
    <button
      key={track.track_id}
      type="button"
      className="play-queue-track"
      data-playback-shortcuts
      aria-current={active ? "true" : undefined}
      disabled={!onSelect || !isPlayable(track)}
      onClick={() => onSelect?.(track)}
    >
      <Cover track={track} className="play-queue-cover" />
      <span className="min-w-0">
        <strong className="block truncate">{track.title}</strong>
        <span className="block truncate text-muted-foreground">
          {track.artist}
        </span>
      </span>
    </button>
  );
  return (
    <Drawer.Root
      open={open}
      onOpenChange={(next) => {
        if (next)
          setSheetContainer(
            trigger.current?.closest<HTMLElement>(
              '[data-slot="sheet-content"]',
            ) ?? null,
          );
        if (mobile) changeQueue(next ? "open" : undefined);
        else setDesktopOpen(next);
      }}
      swipeDirection={mobile ? "down" : "right"}
      modal="trap-focus"
    >
      <Drawer.Trigger
        render={
          <Button
            ref={trigger}
            variant="ghost"
            size="icon"
            className="rounded-full"
            tooltip="Play queue"
            aria-label="Play queue"
          />
        }
      >
        <ListMusic />
      </Drawer.Trigger>
      <Drawer.Portal container={sheetContainer ?? undefined}>
        <Drawer.Backdrop className="play-queue-backdrop" style={{ bottom }} />
        <Drawer.Viewport
          className="play-queue-viewport"
          style={{
            ...sidebarStyle,
            bottom: sidebarStyle?.width ? sidebarStyle.bottom : bottom,
          }}
        >
          <Drawer.Popup
            ref={popup}
            data-slot="play-queue"
            className="play-queue-drawer"
            initialFocus={() => popup.current}
            finalFocus={trigger}
          >
            <div
              className={
                mobile
                  ? "phone-sheet-heading"
                  : "flex items-center justify-between px-5 py-4"
              }
            >
              <Drawer.Title className="text-lg font-semibold">
                Play queue
              </Drawer.Title>
              <Drawer.Close
                render={
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Close play queue"
                  />
                }
              >
                {mobile ? <ChevronDown /> : <X />}
              </Drawer.Close>
            </div>
            <Drawer.Description className="sr-only">
              Previous, current and upcoming tracks in playback order.
            </Drawer.Description>
            <div className="play-queue-scroll">
              <TrackTransition trackId={current.track_id}>
                <div>
                  {previous && (
                    <>
                      <h3>Previous</h3>
                      {row(previous)}
                    </>
                  )}
                  <h3>Now playing</h3>
                  {row(current, true)}
                  <h3>
                    Next up{" "}
                    <span className="text-muted-foreground">
                      · {upcoming.length}
                    </span>
                  </h3>
                  {upcoming.length ? (
                    upcoming.map((track) => row(track))
                  ) : (
                    <p className="px-2 text-sm text-muted-foreground">
                      You’ve reached the end of this queue.
                    </p>
                  )}
                </div>
              </TrackTransition>
            </div>
          </Drawer.Popup>
        </Drawer.Viewport>
      </Drawer.Portal>
    </Drawer.Root>
  );
}
