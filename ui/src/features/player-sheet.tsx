import {
  useLayoutEffect,
  useCallback,
  useRef,
  type ReactElement,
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
  pageState,
  type usePlayerNavigation,
} from "@/hooks/use-phone-navigation";
import { ScreenTransition } from "@/components/screen-transition";
import { ErrorBoundary } from "@/components/error-boundary";
import { ScrollArea } from "@/components/ui/scroll-area";
import type { Track } from "@/lib/types";
import { PhonePlayerNavigation } from "./play-queue";
import {
  Inspector,
  ReviewActions,
  TrackHeading,
  type LibraryState,
} from "./library";
import {
  PlaybackQueue,
  PlayerBackdrop,
  Player,
  type usePlaybackActions,
} from "./playback";

type Navigation = ReturnType<typeof usePlayerNavigation>;

const titles = {
  details: "Track details",
  queue: "Play queue",
  player: "Now playing",
  genre: "Track genre",
};

function PlayerHeader({ page }: { page: keyof typeof titles }) {
  const title = titles[page];
  const modal = page === "genre" || page === "player";
  const start = useRef<number | null>(null);
  return (
    <div
      className="inspector-bar"
      onTouchStart={
        modal
          ? undefined
          : (event) => {
              start.current = event.changedTouches[0].clientY;
            }
      }
      onTouchEnd={
        modal
          ? undefined
          : (event) => {
              if (
                start.current !== null &&
                event.changedTouches[0].clientY - start.current > 72
              )
                closePlayerPage();
              start.current = null;
            }
      }
    >
      {modal ? <SheetTitle>{title}</SheetTitle> : <h1>{title}</h1>}
      <Button
        id={page === "genre" ? undefined : "close-detail"}
        variant="ghost"
        size="icon"
        tooltip={false}
        aria-label={page === "queue" ? "Close play queue" : "Close"}
        onClick={closePlayerPage}
      >
        {page === "player" ? <ChevronDown /> : <ChevronLeft />}
      </Button>
      <ScreenBrandMark />
    </div>
  );
}

function ListeningPage({
  covered,
  page,
  children,
}: {
  page: "queue" | "details";
  covered: boolean;
  children: ReactNode;
}) {
  const root = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    root.current?.focus({ preventScroll: true });
  }, [page]);
  return (
    <div
      ref={root}
      role="main"
      inert={covered}
      aria-label={titles[page]}
      tabIndex={-1}
      className="absolute inset-0 flex min-h-0 flex-col bg-background outline-none inert:invisible"
      id="inspector"
      data-player-page={page}
    >
      <PlayerHeader page={page} />
      {children}
    </div>
  );
}

function PlayerSheet({
  track,
  navigation,
  container,
  children,
}: {
  track: Track | null;
  navigation: Navigation;
  container: HTMLDivElement | null;
  children: ReactNode;
}) {
  const { modal, from, genreTrack } = navigation;
  const dialog = useRef<HTMLDivElement>(null);
  const focusSheet = useCallback(() => {
    const root = dialog.current;
    if (!root) return;
    if (genreTrack) root.focus();
    else {
      const selector =
        from === "queue"
          ? '[aria-label="Play queue"]'
          : from === "details" && navigation.back
            ? '[aria-label="Track details"]'
            : from === "genre"
              ? ".genre-action"
              : "#close-detail";
      (root.querySelector<HTMLElement>(selector) ?? root).focus({
        preventScroll: true,
      });
    }
  }, [genreTrack, from, navigation.back]);
  useLayoutEffect(() => {
    if (modal) focusSheet();
  }, [modal, focusSheet]);
  return (
    <Sheet
      open={modal}
      onOpenChange={(next) => {
        if (!next) closePlayerPage();
      }}
    >
      <SheetContent
        container={container}
        ref={dialog}
        id={genreTrack ? "genre-picker" : "inspector"}
        aria-modal="true"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          focusSheet();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (!pageState()?.player)
            document
              .querySelector<HTMLButtonElement>(".mini-identity")
              ?.focus({ preventScroll: true });
        }}
        side="bottom"
        className="now-playing-sheet h-dvh gap-0"
        data-player-page={genreTrack ? "genre" : "player"}
        showCloseButton={false}
      >
        {!genreTrack && track && (
          <PlayerBackdrop track={track} layout="sheet" />
        )}
        <PlayerHeader page={genreTrack ? "genre" : "player"} />
        <SheetDescription className="sr-only">
          {genreTrack
            ? "Select a genre for this track."
            : "Track details and playback controls"}
        </SheetDescription>
        {genreTrack ? (
          <GenreSelection key={genreTrack} trackId={genreTrack} />
        ) : (
          <>
            {children}
            <ToastContainer />
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

type ListeningProps = {
  library: LibraryState;
  navigation: Navigation;
  actions: ReturnType<typeof usePlaybackActions>;
  selectPerson: (id: number) => void;
  inspectTrack: (track: Track) => void;
  openPlayingTrack: (track: Track) => void;
};

function TrackContent({
  library,
  navigation,
  actions,
  selectPerson,
  inspectTrack,
  openPlayingTrack,
}: ListeningProps) {
  const detailsOpen = navigation.destination === "details";
  const { playInspected, playRelated, navigatePlayback } = actions;
  const currentTrack = detailsOpen ? library.selected : library.playbackTrack;
  const currentDetail = detailsOpen ? library.detail : library.playbackDetail;
  const restoreDetails = useCallback(
    (root: HTMLDivElement | null) => {
      const viewport = root?.querySelector<HTMLElement>(
        '[data-slot="scroll-area-viewport"]',
      );
      if (!viewport) return;
      const top = detailsOpen ? (pageState()?.playerScroll ?? 0) : 0;
      viewport.scrollTop = top;
      if (!top || !viewport.firstElementChild) return;
      const observer = new ResizeObserver(() => {
        viewport.scrollTop = top;
        if (viewport.scrollTop >= top - 1) observer.disconnect();
      });
      observer.observe(viewport.firstElementChild);
      const stop = () => observer.disconnect();
      viewport.addEventListener("pointerdown", stop, { once: true });
      return () => {
        observer.disconnect();
        viewport.removeEventListener("pointerdown", stop);
      };
    },
    [detailsOpen],
  );
  return (
    <ScrollArea
      id="sheet-detail"
      type="scroll"
      ref={restoreDetails}
      className="min-h-0 flex-1"
      viewportClassName="px-5"
    >
      <div id="sheet-embed" className="mobile-now-playing">
        {currentTrack && (
          <TrackHeading
            track={currentTrack}
            detail={currentDetail.data}
            error={currentDetail.error}
            onPlayTrack={
              detailsOpen ? () => playInspected(currentTrack) : undefined
            }
            onPlayingTrack={detailsOpen ? undefined : openPlayingTrack}
            onPerson={selectPerson}
          />
        )}
        {detailsOpen ? (
          currentTrack &&
          !currentTrack.owned &&
          !library.detail.data?.owned && (
            <ReviewActions track={currentTrack} library={library} labelled />
          )
        ) : (
          <Player library={library} navigate={navigatePlayback} />
        )}
      </div>
      {!detailsOpen && currentTrack && (
        <PhonePlayerNavigation onDetails={() => inspectTrack(currentTrack)} />
      )}
      {detailsOpen && (
        <ErrorBoundary scope="track details" resetKey={currentTrack?.track_id}>
          <Inspector
            library={library}
            onPerson={selectPerson}
            play={playRelated}
          />
        </ErrorBoundary>
      )}
    </ScrollArea>
  );
}

// The list stays mounted at its original height. Only the foreground page
// participates in keyboard navigation, alongside the shared footer and tabs.
export function PhoneListening({
  children,
  container,
  ...props
}: ListeningProps & {
  children: ReactElement;
  container: HTMLDivElement | null;
}) {
  const { navigation, actions, library } = props;
  const { destination, modal } = navigation;
  return (
    <>
      <ScreenTransition>
        <div className="relative flex min-h-0 flex-1">
          <div
            className="flex min-w-0 flex-1 inert:invisible"
            inert={!!destination}
          >
            {children}
          </div>
          {destination && (
            <ListeningPage page={destination} covered={modal}>
              {destination === "details" ? (
                <TrackContent {...props} />
              ) : (
                <PlaybackQueue
                  library={library}
                  onSelect={actions.selectPlaybackTrack}
                />
              )}
            </ListeningPage>
          )}
        </div>
      </ScreenTransition>
      {/* Portal inside the captured phone shell so an outgoing sheet never
          reveals the library underneath during the transition. */}
      {container && (!destination || modal) && (
        <PlayerSheet
          track={library.playbackTrack}
          navigation={navigation}
          container={container}
        >
          <TrackContent {...props} />
        </PlayerSheet>
      )}
    </>
  );
}
