import { useCallback, useEffect, useRef, useState } from "react";
import {
  ExternalLink as ExternalIcon,
  LoaderCircle,
  Pause,
  Play,
  SkipBack,
  SkipForward,
} from "lucide-react";
import { api } from "@/lib/api";
import type { Track } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { ExternalLink } from "@/components/shared";
import { ReviewActions, type LibraryState } from "./library";

export function usePlayback(track: Track | null, autoplay: number) {
  const audio = useRef<HTMLAudioElement>(null),
    generation = useRef(0),
    lastAutoplay = useRef(0);
  const [state, setState] = useState({
    playing: false,
    time: 0,
    duration: 0,
    loading: false,
    message: "",
  });
  const available = !!track?.links?.some((link) => link.provider === "tidal"),
    id = track?.track_id;
  const sync = useCallback(() => {
    const element = audio.current;
    if (element)
      setState((state) => ({
        ...state,
        playing: !element.paused,
        time: element.currentTime || 0,
        duration: Number.isFinite(element.duration) ? element.duration : 0,
      }));
  }, []);
  const play = useCallback(async () => {
    const element = audio.current;
    if (!element || !id || !available) return;
    if (!element.paused) {
      element.pause();
      return;
    }
    const version = generation.current;
    try {
      if (!element.getAttribute("src") || element.error) {
        setState((state) => ({
          ...state,
          loading: true,
          message: "Connecting to Tidal…",
        }));
        const result = await api<{ url: string }>(
          `/api/tracks/${id}/playback`,
          { method: "POST" },
        );
        if (version !== generation.current) return;
        const expected = `/api/tracks/${id}/playback`;
        if (result.url !== expected)
          throw new Error("Invalid playback response.");
        element.src = expected;
      }
      await element.play();
      if (version === generation.current)
        setState((state) => ({ ...state, message: "" }));
    } catch (error) {
      if (version === generation.current)
        setState((state) => ({
          ...state,
          message:
            (error as Error).name === "NotAllowedError"
              ? "Press Play to allow audio in this browser."
              : (error as Error).message,
        }));
    } finally {
      if (version === generation.current)
        setState((state) => ({ ...state, loading: false }));
    }
  }, [id, available]);
  useEffect(() => {
    generation.current++;
    const element = audio.current;
    if (element) {
      element.pause();
      element.removeAttribute("src");
      element.load();
    }
    setState((state) => ({
      ...state,
      loading: false,
      message: "",
      time: 0,
      duration: 0,
      playing: false,
    }));
  }, [id]);
  useEffect(() => {
    if (autoplay !== lastAutoplay.current) {
      lastAutoplay.current = autoplay;
      void play();
    }
  }, [autoplay, play]);
  const seek = (time: number) => {
    if (audio.current) audio.current.currentTime = time;
    sync();
  };
  const failed = () => {
    if (audio.current?.getAttribute("src"))
      setState((state) => ({
        ...state,
        loading: false,
        message:
          "Playback stopped. Press Play to reconnect, or open this track in Tidal.",
      }));
  };
  return { audio, state, available, play, seek, sync, failed };
}
export type PlaybackState = ReturnType<typeof usePlayback>;
const stamp = (value: number) =>
  `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;
export function PlaybackControls({
  playback,
  library,
  navigate,
}: {
  playback: PlaybackState;
  library: LibraryState;
  navigate: (offset: number) => void;
}) {
  const index = library.tracks.findIndex(
      (track) => track.track_id === library.selected?.track_id,
    ),
    state = playback.state;
  return (
    <section className="audio-player" aria-label="Track playback">
      <span className="sr-only">Tidal · {library.selected?.title}</span>
      <div className="transport flex items-center justify-center gap-2">
        <Button
          variant="ghost"
          size="icon"
          aria-label="Previous track"
          disabled={index <= 0}
          onClick={() => navigate(-1)}
        >
          <SkipBack />
        </Button>
        <Button
          variant="secondary"
          size="icon"
          className="rounded-full"
          aria-label={
            state.loading ? "Loading…" : state.playing ? "Pause" : "Play"
          }
          disabled={state.loading}
          onClick={() => void playback.play()}
        >
          {state.loading ? (
            <LoaderCircle className="animate-spin" />
          ) : state.playing ? (
            <Pause />
          ) : (
            <Play />
          )}
        </Button>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Next track"
          disabled={index < 0 || index >= library.tracks.length - 1}
          onClick={() => navigate(1)}
        >
          <SkipForward />
        </Button>
      </div>
      <div className="flex items-center gap-3">
        <span className="elapsed text-xs tabular-nums text-muted-foreground">
          {stamp(state.time)}
        </span>
        <Slider
          aria-label="Playback position"
          value={[state.time]}
          min={0}
          max={state.duration || 1}
          step={0.1}
          disabled={!state.duration}
          onValueChange={(values) => playback.seek(values[0])}
        />
        <span className="duration text-xs tabular-nums text-muted-foreground">
          {stamp(state.duration)}
        </span>
      </div>
      <p role="status" className="playback-status text-xs text-destructive">
        {state.message}
      </p>
    </section>
  );
}
function ArtistLinks({ track, detail }: { track: Track; detail?: Track }) {
  const matches = (detail?.facts?.credits || track.facts?.credits || [])
    .filter((person) => person.role === "artist")
    .flatMap((person) => {
      const id = person.artwork?.find(
        (image) => image.provider === "tidal",
      )?.external_id;
      const start = track.artist
        .toLocaleLowerCase()
        .indexOf(person.name.toLocaleLowerCase());
      return id && /^\d+$/.test(String(id)) && start >= 0
        ? [
            {
              start,
              end: start + person.name.length,
              url: `https://tidal.com/browse/artist/${id}`,
            },
          ]
        : [];
    })
    .sort((a, b) => a.start - b.start || b.end - a.end);
  let offset = 0;
  const children: React.ReactNode[] = [];
  for (const match of matches) {
    if (match.start < offset) continue;
    children.push(
      track.artist.slice(offset, match.start),
      <ExternalLink key={match.start} href={match.url}>
        {track.artist.slice(match.start, match.end)}
      </ExternalLink>,
    );
    offset = match.end;
  }
  children.push(track.artist.slice(offset));
  return <span className="player-artist">{children}</span>;
}
export function Player({
  library,
  playback,
  navigate,
  compact = false,
}: {
  library: LibraryState;
  playback: PlaybackState;
  navigate: (offset: number) => void;
  compact?: boolean;
}) {
  const track = library.selected;
  if (!track) return null;
  const tidal = track.links?.find((link) => link.provider === "tidal");
  return (
    <div className={`player-content ${compact ? "player-sheet" : ""}`}>
      <div className="player-identity">
        {!!track.links?.length && (
          <div id="player-link" className="flex shrink-0 items-center gap-2">
            {track.links?.map((link) => (
              <Button key={link.provider} variant="ghost" size="icon" asChild>
                <ExternalLink
                  href={link.url}
                  aria-label={`Open in ${link.label || (link.provider === "tidal" ? "Tidal" : link.provider)}`}
                  title={`Open in ${link.label || (link.provider === "tidal" ? "Tidal" : link.provider)}`}
                >
                  {link.provider === "tidal" ? (
                    <svg
                      className="size-6"
                      viewBox="0 0 16 16"
                      fill="currentColor"
                      aria-hidden="true"
                    >
                      <path d="M2.6667 2.40002L0 5.06646L2.6667 7.7329L5.33341 5.06646L2.6667 2.40002Z M5.33354 5.06849L8.00024 2.40206L10.6668 5.06832L13.3333 2.40206L16 5.06849L13.3333 7.73493L10.6668 5.06832L8.00036 7.73482L10.6661 10.4003L7.99939 13.0667L5.33268 10.4003L7.99928 7.73396L5.33354 5.06849Z" />
                    </svg>
                  ) : (
                    <ExternalIcon className="size-4" />
                  )}
                </ExternalLink>
              </Button>
            ))}
          </div>
        )}
        <div id="playing">
          <ExternalLink href={tidal?.url}>
            <strong>{track.title}</strong>
          </ExternalLink>
          <ArtistLinks track={track} detail={library.detail.data} />
          {!track.links?.length && (
            <span
              id="player-link"
              className="block text-xs text-muted-foreground"
            >
              No listening link yet
            </span>
          )}
        </div>
      </div>
      <div className="player-centre" id="compact-playback">
        {playback.available && (
          <PlaybackControls
            library={library}
            playback={playback}
            navigate={navigate}
          />
        )}
      </div>
      <div className="player-tools">
        <div id="detail-actions">
          <ReviewActions library={library} track={track} />
        </div>
      </div>
    </div>
  );
}
