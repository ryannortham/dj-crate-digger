import {
  Activity,
  useLayoutEffect,
  ViewTransition,
  useCallback,
  useContext,
  useRef,
  type ReactElement,
  type ReactNode,
} from "react";
import { ChevronDown, ChevronLeft, ChevronUp } from "lucide-react";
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
import { useSwipeDismiss } from "@/hooks/use-swipe";
import { PlayerPaletteContext } from "./player-colours";
import { rgb } from "./player-palette";
import { usePlayerGestures } from "./player-gestures";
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
type PlayerGestures = ReturnType<typeof usePlayerGestures>;

const titles = {
  details: "Track details",
  queue: "Play queue",
  player: "Now playing",
  genre: "Track genre",
};

function PlayerHeader({
  page,
  onPull,
}: {
  page: keyof typeof titles;
  onPull?: PlayerGestures["onTouchStart"];
}) {
  const title = titles[page];
  const modal = page === "genre" || page === "player";
  const dismiss = useSwipeDismiss(
    closePlayerPage,
    undefined,
    modal ? "down" : "right",
  );
  return (
    <div className="inspector-bar" onTouchStart={onPull ?? dismiss}>
      {modal ? <SheetTitle>{title}</SheetTitle> : <h1>{title}</h1>}
      {page !== "player" && (
        <Button
          className="player-back-button"
          id={page === "genre" ? undefined : "close-detail"}
          variant="ghost"
          size="icon"
          tooltip={false}
          aria-label={page === "queue" ? "Close play queue" : "Close"}
          onClick={closePlayerPage}
        >
          {page === "genre" || onPull ? <ChevronDown /> : <ChevronLeft />}
        </Button>
      )}
      <ScreenBrandMark />
    </div>
  );
}

function ListeningPage({
  covered,
  expanding,
  onPull,
  page,
  children,
}: {
  page: "queue" | "details";
  covered: boolean;
  expanding: boolean;
  onPull?: PlayerGestures["onTouchStart"];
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
      className={`absolute inset-0 flex min-h-0 flex-col bg-background outline-none ${expanding ? "opacity-0" : "inert:invisible"}`}
      id={expanding ? undefined : "inspector"}
      data-player-page={expanding ? "scroll" : page}
    >
      {!expanding && <PlayerHeader page={page} onPull={onPull} />}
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
          : from === "genre"
            ? ".genre-action"
            : from === "details" && navigation.back
              ? ".player-skip"
              : undefined;
      const target = selector && root.querySelector<HTMLElement>(selector);
      (target || root).focus({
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
        {!genreTrack && track && <PlayerBackdrop track={track} />}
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
  docked: boolean;
  library: LibraryState;
  navigation: Navigation;
  actions: ReturnType<typeof usePlaybackActions>;
  selectPerson: (id: number) => void;
  inspectTrack: (track: Track) => void;
  openPlayer: () => void;
  openPlayingTrack: (track: Track) => void;
};

function TrackViewport({
  detailsOpen,
  gestures,
  retaining,
  children,
}: {
  detailsOpen: boolean;
  gestures: PlayerGestures;
  retaining?: boolean;
  children: ReactNode;
}) {
  const restoreDetails = useCallback(
    (viewport: HTMLDivElement | null) => {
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
    <ViewTransition
      name={retaining ? "outgoing-scroll" : "player-body"}
      default="none"
      share={{
        default: "none",
        pull: detailsOpen ? "body-collapse" : "body-expand",
      }}
    >
      <ScrollArea
        id={retaining ? undefined : "sheet-detail"}
        type="scroll"
        viewportProps={{ ...gestures, ref: restoreDetails }}
        className="min-h-0 flex-1"
        viewportClassName="px-5"
      >
        <Activity mode={retaining ? "hidden" : "visible"}>{children}</Activity>
      </ScrollArea>
    </ViewTransition>
  );
}

function TrackContent({
  library,
  navigation,
  actions,
  selectPerson,
  inspectTrack,
  gestures,
  retaining,
  openPlayer,
  docked,
  openPlayingTrack,
}: ListeningProps & { gestures: PlayerGestures; retaining?: boolean }) {
  const palette = useContext(PlayerPaletteContext);
  const detailsOpen = retaining || navigation.destination === "details";
  const { playInspected, playRelated } = actions;
  const currentTrack = detailsOpen ? library.selected : library.playbackTrack;
  const currentDetail = detailsOpen ? library.detail : library.playbackDetail;
  const trackId = currentTrack?.track_id;
  const showDetails =
    currentTrack && !detailsOpen ? () => inspectTrack(currentTrack) : undefined;
  return (
    <TrackViewport
      detailsOpen={detailsOpen}
      gestures={gestures}
      retaining={retaining}
    >
      <div
        id={retaining ? undefined : "sheet-embed"}
        className="mobile-now-playing"
        style={
          docked && palette
            ? ({
                "--sleeve-accent": rgb(palette.control),
                "--sleeve-primary": rgb(palette.mesh[0]),
              } as React.CSSProperties)
            : undefined
        }
      >
        {currentTrack && (
          <TrackHeading
            track={currentTrack}
            detail={currentDetail.data}
            error={currentDetail.error}
            phone={
              detailsOpen
                ? {
                    library,
                    docked,
                    play: () => playInspected(currentTrack),
                    expand: openPlayer,
                  }
                : undefined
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
          <Player library={library} />
        )}
        {showDetails && (
          <button
            type="button"
            className="player-skip"
            aria-label="Track details"
            onClick={showDetails}
          >
            <ChevronUp aria-hidden />
          </button>
        )}
      </div>
      {detailsOpen && (
        <ErrorBoundary scope="track details" resetKey={trackId}>
          <Inspector
            library={library}
            onPerson={selectPerson}
            play={playRelated}
          />
        </ErrorBoundary>
      )}
    </TrackViewport>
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
  const { destination, modal, expanding } = navigation;
  const visible = expanding ? "details" : destination;
  // Keep the original touch target and expanded lists until the pull settles.
  const track = library.playbackTrack;
  const details = destination === "details";
  const expand = props.docked ? props.openPlayer : undefined;
  const collapse = track ? () => props.inspectTrack(track) : undefined;
  const gestures = usePlayerGestures(
    track?.track_id,
    details,
    navigation.beginPull,
    details ? expand : collapse,
  );
  const pullHeader = details && navigation.parent === "player" && expand;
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
          {visible && (
            <ListeningPage
              page={visible}
              expanding={expanding}
              covered={modal}
              onPull={pullHeader ? gestures.onTouchStart : undefined}
            >
              {visible === "details" ? (
                <TrackContent
                  {...props}
                  gestures={gestures}
                  docked={expanding || props.docked}
                  retaining={expanding}
                />
              ) : (
                <PlaybackQueue
                  library={library}
                  onSelect={(track) => {
                    actions.playFromQueue(track);
                    props.openPlayer();
                  }}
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
          <TrackContent {...props} gestures={gestures} />
        </PlayerSheet>
      )}
    </>
  );
}
