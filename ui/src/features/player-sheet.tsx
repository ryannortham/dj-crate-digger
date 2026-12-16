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
import { ToastContainer } from "@/components/ui/toast";
import {
  closePlayerPage,
  type usePlayerNavigation,
} from "@/hooks/use-phone-navigation";
import { ScreenTransition } from "@/components/screen-transition";
import type { Track } from "@/lib/types";
import type { LibraryState } from "./library";
import { PlaybackQueue } from "./playback";

// One focus trap and one navigation step per screen. Keep the original
// viewport mounted so Back restores its scroll position and transport.
export function PlayerSheet({
  navigation,
  library,
  onQueueSelect,
  onCloseAutoFocus,
  children,
}: {
  navigation: ReturnType<typeof usePlayerNavigation>;
  library: LibraryState;
  onQueueSelect: (track: Track) => void;
  onCloseAutoFocus: ComponentProps<typeof SheetContent>["onCloseAutoFocus"];
  children: ReactNode;
}) {
  const { open, details } = navigation;
  const queue = navigation.page === "queue";
  const picking = navigation.genreTrack;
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
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next) closePlayerPage();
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
        data-player-page={navigation.page}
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
            onClick={closePlayerPage}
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
        <ScreenTransition
          playerDirection={navigation.back ? "back" : "forward"}
        >
          <div className="player-pages flex min-h-0 flex-1 flex-col">
            <div className={page ? "hidden" : "contents"}>{children}</div>
            {queue && (
              <PlaybackQueue library={library} onSelect={onQueueSelect} />
            )}
            {picking && <GenreSelection key={picking} trackId={picking} />}
          </div>
        </ScreenTransition>
        {navigation.page === "player" && <ToastContainer />}
      </SheetContent>
    </Sheet>
  );
}
