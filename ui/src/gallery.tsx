// Vite development route. All actions stay in memory, including reviews.
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./styles.css";
import "./features/compact-settings.css";
import "./features/compact-listening.css";
import "./features/compact-people.css";
import { useLayoutEffect, useState } from "react";
import { ChevronRight, ListMusic, Pickaxe, Volume2, X } from "lucide-react";
import { useMobile } from "@/hooks/use-mobile";
import { PlaybackProvider } from "@/features/playback";
import { highlights } from "@/components/highlight-provider";
import { TooltipProvider } from "@/components/ui/tooltip";
import { InputGroupInput, InputGroupAddon } from "@/components/ui/input-group";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Sheet, SheetTrigger } from "@/components/ui/sheet";
import { Slider } from "@/components/ui/slider";
import { EmptyState } from "@/components/empty-state";
import { FeedbackActions } from "@/components/feedback-actions";
import { PlayingArtwork } from "@/components/artwork";
import { MediaCard } from "@/components/media-card";
import { MiniPlayer } from "@/components/mini-player";
import { Transport } from "@/components/transport";
import {
  MobilePanel,
  ScreenHeading,
  ScreenTabs,
  SearchField,
  SelectionScreen,
} from "@/components/screen";
import {
  LibraryTrackHeading,
  LibraryTrackRow,
  LibraryTrackSkeleton,
} from "@/components/library-track-row";
import { QueueList } from "@/features/play-queue";
import type { Track, Verdict } from "@/lib/types";

const tracks: Track[] = [
  ["Parallel Lines", "Alba Lake"],
  ["Slow Light (Extended Warehouse Mix)", "Vela & Morningside"],
  ["No Signal", "Glass Patterns"],
].map(([title, artist], i) => ({
  title,
  artist,
  track_id: i + 1,
  primary_genre: { id: 1, label: "House", basis: "personal" },
  links: [{ provider: "sample", playback_mode: i === 1 ? "preview" : "full" }],
}));

function ArtistSamples({ inspect }: { inspect: (track: Track) => void }) {
  const [included, setIncluded] = useState(true);
  const track = tracks[1];
  const person = {
    name: track.artist,
    genre_tags: ["House", "Tech House", "UK Garage", "Breaks", "Deep House"],
  };
  return (
    <Tabs defaultValue="deck">
      <ScreenTabs aria-label="Artist samples">
        <TabsTrigger value="deck">On Deck</TabsTrigger>
        <TabsTrigger value="history">History</TabsTrigger>
        <TabsTrigger value="loading">Loading</TabsTrigger>
      </ScreenTabs>
      <TabsContent value="deck">
        <MediaCard
          layout="portrait"
          person={person}
          summary="2 sets"
          actions={(className) => (
            <Button
              variant="ghost"
              size="icon"
              className={`dig-membership-toggle ${className}`}
              aria-label={`Include ${person.name} in this dig`}
              aria-pressed={included}
              onClick={() => setIncluded(!included)}
            >
              <Pickaxe />
            </Button>
          )}
        />
      </TabsContent>
      <TabsContent value="history">
        <MediaCard
          layout="portrait"
          person={person}
          summary={
            <span className="portrait-card-facts">
              <span>1 track</span>
              <time dateTime="2026-12-13">13 Dec</time>
            </span>
          }
          selection={
            <button
              type="button"
              aria-label={`View last dig for ${person.name}`}
              onClick={() => inspect(track)}
            />
          }
          actions={() => (
            <ChevronRight
              aria-hidden="true"
              className="portrait-card-chevron"
            />
          )}
        />
      </TabsContent>
      <TabsContent value="loading">
        <MediaCard layout="portrait" loading />
      </TabsContent>
    </Tabs>
  );
}

function Samples() {
  const mobile = useMobile();
  const [current, select] = useState(tracks[0]);
  const [query, search] = useState("");
  const [playing, setPlaying] = useState(false);
  const [muted, mute] = useState(false);
  const [queue, showQueue] = useState(false);
  const [progress, seek] = useState(36);
  const [reviews, review] = useState<Record<number, Verdict | undefined>>({});
  const [loading, load] = useState(false);
  const index = tracks.indexOf(current);
  function feedback(track: Track, labelled = false) {
    const verdict = reviews[track.track_id];
    return (
      <FeedbackActions
        name={track.title}
        labelled={labelled}
        verdict={verdict}
        onReview={(value) =>
          review({
            ...reviews,
            [track.track_id]: value === verdict ? undefined : value,
          })
        }
      />
    );
  }
  function choose(track: Track) {
    select(track);
    seek(0);
    showQueue(false);
  }
  function inspect(track: Track) {
    choose(track);
    document.getElementById("gallery-player")?.scrollIntoView();
  }
  const results = tracks.filter((t) =>
    (t.title + " " + t.artist).toLowerCase().includes(query.toLowerCase()),
  );
  const transport = (
    <Transport
      playing={playing}
      loading={loading}
      play={() => setPlaying(!playing)}
      previous={index ? () => choose(tracks[index - 1]) : undefined}
      next={
        index < tracks.length - 1 ? () => choose(tracks[index + 1]) : undefined
      }
      queue={
        mobile && (
          <Button
            variant="ghost"
            size="icon"
            aria-label="Show queue"
            onClick={() => showQueue(true)}
          >
            <ListMusic />
          </Button>
        )
      }
      volume={
        mobile && (
          <Button
            variant="ghost"
            size="icon"
            aria-label="Mute"
            aria-pressed={muted}
            onClick={() => mute(!muted)}
          >
            <Volume2 />
          </Button>
        )
      }
    />
  );
  return (
    <TooltipProvider>
      <div className="mx-auto max-w-7xl space-y-5 p-4">
        <ScreenHeading>Library components</ScreenHeading>
        <p className="text-sm text-muted-foreground">
          Sample artists, tracks and simulated playback. Resize the viewport to
          check the responsive layout.
        </p>
        {mobile && <ArtistSamples inspect={inspect} />}
        <Tabs defaultValue="tracks" className="gap-4">
          <ScreenTabs aria-label="List state">
            <TabsTrigger value="tracks">Tracks</TabsTrigger>
            <TabsTrigger value="loading">Loading</TabsTrigger>
            <TabsTrigger value="empty">Empty</TabsTrigger>
          </ScreenTabs>
          <TabsContent value="tracks">
            <SearchField>
              <InputGroupInput
                aria-label="Search tracks"
                placeholder="Search tracks…"
                value={query}
                onChange={(e) => search(e.target.value)}
              />
              {query && (
                <InputGroupAddon align="inline-end">
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label="Clear search"
                    onClick={() => search("")}
                  >
                    <X />
                  </Button>
                </InputGroupAddon>
              )}
            </SearchField>
            {results.length ? (
              <PlaybackProvider track={null} autoplay={0}>
                <MobilePanel variant="stack" id="tracks" className="mt-4">
                  <LibraryTrackHeading mobile={mobile} />
                  {results.map((track, i) => (
                    <LibraryTrackRow
                      key={track.track_id}
                      index={i}
                      track={{ ...track, verdict: reviews[track.track_id] }}
                      selected={current === track}
                      onPerson={() => {}}
                      mobile={mobile}
                      onSelect={() => (mobile ? inspect(track) : choose(track))}
                      onPlay={() => {
                        choose(track);
                        setPlaying(true);
                      }}
                      actions={mobile ? null : feedback(track)}
                      secondary={<span className="last-seen">Today</span>}
                    />
                  ))}
                </MobilePanel>
              </PlaybackProvider>
            ) : (
              <EmptyState title="No matching tracks" />
            )}
          </TabsContent>
          <TabsContent value="loading">
            <div id="tracks">
              <LibraryTrackSkeleton mobile={mobile} />
            </div>
          </TabsContent>
          <TabsContent value="empty">
            <EmptyState title="No new tracks">
              <Button variant="primary" onClick={() => load(true)}>
                Start a dig
              </Button>
            </EmptyState>
          </TabsContent>
        </Tabs>
        {mobile && (
          <MiniPlayer
            track={current}
            preview={index === 1}
            state={{ time: progress, duration: 100, playing, loading }}
            onOpen={() =>
              document.getElementById("gallery-player")?.scrollIntoView()
            }
          >
            <div className="audio-player">
              <Transport
                playing={playing}
                loading={loading}
                play={() => setPlaying(!playing)}
              />
            </div>
          </MiniPlayer>
        )}
        <div id="gallery-player">
          <div className="mobile-now-playing mx-auto max-w-sm space-y-4">
            <div className="grid gap-4">
              {mobile && (
                <div className="grid h-56">
                  <PlayingArtwork track={current} />
                </div>
              )}
              <div>
                <h2>{current.title}</h2>
                <p>{current.artist}</p>
              </div>
            </div>
            <div className="player-sheet space-y-4">
              <Slider
                aria-label="Playback position"
                value={[progress]}
                onValueChange={([value]) => seek(value)}
              />
              {transport}
              {feedback(current, mobile)}
            </div>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => load(!loading)}>
            {loading ? "Stop loading" : "Simulate loading"}
          </Button>
          <Sheet open={queue} onOpenChange={showQueue}>
            <SheetTrigger asChild>
              <Button variant="secondary">Open selection</Button>
            </SheetTrigger>
            <SelectionScreen title="Play queue">
              <QueueList current={current} tracks={tracks} onSelect={choose} />
            </SelectionScreen>
          </Sheet>
          <Button variant="primary" onClick={() => review({})}>
            Reset reviews
          </Button>
        </div>
      </div>
    </TooltipProvider>
  );
}

function Gallery() {
  const params = new URLSearchParams(location.search);
  const sample = params.has("sample");
  const [width, setWidth] = useState(390);
  const [dark, setDark] = useState(true);
  const [colour, setColour] = useState<string>(highlights[0]);
  useLayoutEffect(() => {
    document.documentElement.classList.toggle(
      "dark",
      new URLSearchParams(location.search).get("theme") !== "light",
    );
    document.documentElement.dataset.highlight =
      new URLSearchParams(location.search).get("accent") ?? "violet";
    document.body.style.overflow = "auto";
  }, []);
  if (sample) return <Samples />;
  return (
    <TooltipProvider>
      <div className="flex h-full flex-col bg-muted">
        <header className="flex flex-wrap items-center gap-3 bg-card p-3">
          <h1 className="mr-auto text-lg">Component gallery</h1>
          <Tabs
            value={String(width)}
            onValueChange={(value) => setWidth(Number(value))}
          >
            <TabsList aria-label="Viewport width">
              {[320, 390, 430, 768, 1440].map((size) => (
                <TabsTrigger key={size} value={String(size)}>
                  {size}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <Button onClick={() => setDark(!dark)}>
            {dark ? "Light theme" : "Dark theme"}
          </Button>
          <Tabs value={colour} onValueChange={setColour}>
            <TabsList aria-label="Accent">
              {highlights.map((h) => (
                <TabsTrigger key={h} value={h}>
                  {h}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
        </header>
        <div className="min-h-0 flex-1 overflow-auto">
          <iframe
            title="Sample components"
            className="mx-auto h-full bg-background"
            width={width}
            src={`/gallery.html?sample&theme=${dark ? "dark" : "light"}&accent=${colour}`}
          />
        </div>
      </div>
    </TooltipProvider>
  );
}

// This standalone development entry never starts the app or its session bootstrap.
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={new QueryClient()}>
    <Gallery />
  </QueryClientProvider>,
);
