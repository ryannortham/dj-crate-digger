import {
  useLayoutEffect,
  useRef,
  type ComponentProps,
  type ReactNode,
} from "react";
import { ChevronDown, ChevronLeft } from "lucide-react";
import { ScreenBrandMark } from "@/components/brand-mark";
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import { GenreSelection } from "@/components/track-genre";
import { Button } from "@/components/ui/button";
import { usePhoneLayer } from "@/hooks/use-phone-navigation";
import type { Track } from "@/lib/types";
import type { LibraryState } from "./library";
import { PlaybackQueue } from "./playback";

function currentGenre(library: LibraryState) {
  const detail = library.detail.data;
  return detail && detail.track_id === library.selected?.track_id
    ? detail.primary_genre
    : library.selected?.primary_genre;
}

// One focus trap and one navigation step per screen. Keep the original
// viewport mounted so Back restores its scroll position and transport.
export function PlayerSheet({
  open,
  details,
  library,
  onQueueSelect,
  onClose,
  onCloseAutoFocus,
  children,
}: {
  open: boolean;
  details: boolean;
  library: LibraryState;
  onQueueSelect: (track: Track) => void;
  onClose: () => void;
  onCloseAutoFocus: ComponentProps<typeof SheetContent>["onCloseAutoFocus"];
  children: ReactNode;
}) {
  const [queue, changeQueue] = usePhoneLayer("queue");
  const [editing, changeGenre] = usePhoneLayer("genre");
  const track = library.selected;
  const genre = currentGenre(library);
  const picking =
    !!editing && !!track && editing === String(track.track_id) && !!genre;
  const page = queue ? "Play queue" : picking ? "Track genre" : undefined;
  const dialog = useRef<HTMLDivElement>(null);
  const screen = page ?? (details ? "Track details" : "Now playing");
  const previous = useRef<string | undefined>(undefined);
  useLayoutEffect(() => {
    const root = dialog.current;
    const from = previous.current;
    previous.current = open ? screen : undefined;
    if (!open || !root || !from || from === screen) return;
    if (page) root.focus();
    else {
      const selector =
        from === "Play queue"
          ? '[aria-label="Play queue"]'
          : from === "Track genre"
            ? ".genre-action"
            : details
              ? ".mini-identity"
              : '[aria-label="Track details"]';
      (
        root.querySelector<HTMLElement>(selector) ??
        root.querySelector<HTMLElement>("#close-detail")
      )?.focus({ preventScroll: true });
    }
  }, [open, page, details, screen]);
  function back() {
    if (queue) changeQueue();
    else if (editing) changeGenre();
    else onClose();
  }
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next) back();
      }}
    >
      <SheetContent
        ref={dialog}
        id="inspector"
        aria-modal="true"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          (page
            ? dialog.current
            : document.getElementById("close-detail")
          )?.focus();
        }}
        onCloseAutoFocus={onCloseAutoFocus}
        side="bottom"
        className="now-playing-sheet h-dvh gap-0"
        data-player-page={
          queue ? "queue" : picking ? "genre" : details ? "details" : "player"
        }
        showCloseButton={false}
      >
        <div className="inspector-bar">
          <SheetTitle>{screen}</SheetTitle>
          <Button
            id="close-detail"
            variant="ghost"
            size="icon"
            tooltip={false}
            aria-label={queue ? "Close play queue" : "Close"}
            onClick={back}
          >
            {page || details ? <ChevronLeft /> : <ChevronDown />}
          </Button>
          <ScreenBrandMark />
        </div>
        <SheetDescription className="sr-only">
          {queue
            ? "Previous, current and upcoming tracks in playback order."
            : picking
              ? "Select a genre for this track."
              : "Track details and playback controls"}
        </SheetDescription>
        <div className={page ? "hidden" : "contents"}>{children}</div>
        {queue && <PlaybackQueue library={library} onSelect={onQueueSelect} />}
        {!queue && picking && (
          <GenreSelection
            key={track.track_id}
            trackId={track.track_id}
            genre={genre}
          />
        )}
      </SheetContent>
    </Sheet>
  );
}
