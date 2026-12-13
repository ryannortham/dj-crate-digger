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
  inspecting,
  details,
  library,
  onQueueSelect,
  onClose,
  onCloseAutoFocus,
  children,
}: {
  open: boolean;
  inspecting: boolean;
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
  const previous = useRef<string | undefined>(undefined);
  useLayoutEffect(() => {
    const root = dialog.current;
    if (!open || !root) return;
    if (page) root.focus();
    else if (previous.current) {
      const selector =
        previous.current === "Play queue"
          ? '[aria-label="Play queue"]'
          : ".genre-action";
      (
        root.querySelector<HTMLElement>(selector) ??
        root.querySelector<HTMLElement>("#close-detail")
      )?.focus({ preventScroll: true });
    }
    previous.current = page;
  }, [open, page]);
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
        data-expanded={details}
        data-inspecting={inspecting}
        data-player-page={queue ? "queue" : picking ? "genre" : "track"}
        showCloseButton={false}
      >
        <div className="inspector-bar">
          <SheetTitle>
            {page ?? (details ? "Track details" : "Now playing")}
          </SheetTitle>
          <Button
            id="close-detail"
            variant="ghost"
            size="icon"
            tooltip={false}
            aria-label={queue ? "Close play queue" : "Close"}
            onClick={back}
          >
            {page ? <ChevronLeft /> : <ChevronDown />}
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
