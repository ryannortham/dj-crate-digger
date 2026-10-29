import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { LoaderCircle, Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { api } from "@/lib/api";
import type { Link, Track } from "@/lib/types";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { ExternalLink } from "@/components/shared";
import { TrackTransition } from "@/components/track-transition";
import { ReviewActions, type LibraryState } from "./library";
import { ProviderIcon } from "@/components/provider-icon";
import { Cover } from "@/components/artwork";
import { dateLabel } from "@/lib/format";
import type Hls from "hls.js";
import { showAutoplayToast } from "./autoplay-toast";

const canPlay = (link: Link) =>
  !!link.playback_mode ||
  (link.playback_mode === undefined && link.provider === "tidal");
export const isPlayable = (track: Track) => !!track.links?.some(canPlay);
export const primaryProviderLink = (track: Track) =>
  track.links?.find(canPlay) || track.links?.[0];

export function adjacentPlayableTrack(
  tracks: Track[],
  trackId: number | undefined,
  direction: -1 | 1,
) {
  const current = tracks.findIndex((track) => track.track_id === trackId);
  if (current < 0) return;
  for (
    let index = current + direction;
    index >= 0 && index < tracks.length;
    index += direction
  ) {
    if (isPlayable(tracks[index])) return tracks[index];
  }
}

interface PlaybackPreparation {
  url: string;
  provider?: string;
  label?: string;
  mode?: string;
  format?: "audio" | "hls";
  attribution?: { uploader?: string; uploader_url?: string };
}
function describePlayback(
  result: PlaybackPreparation,
  sources: Link[],
  id: number,
) {
  const expected = `/api/tracks/${id}/playback`;
  const selected =
    sources.find((link) => link.provider === result.provider) || sources[0];
  const pinned = `${expected}?provider=${encodeURIComponent(result.provider || "")}`;
  if (
    (result.url !== expected && result.url !== pinned) ||
    (result.provider &&
      !sources.some((link) => link.provider === result.provider)) ||
    (result.mode && !["full", "preview"].includes(result.mode)) ||
    (result.format && !["audio", "hls"].includes(result.format))
  )
    throw new Error("Invalid playback response.");
  return {
    provider: result.provider || selected.provider,
    label: result.label || selected.label || selected.provider,
    mode: result.mode || selected.playback_mode || "full",
    uploader: result.attribution?.uploader,
    uploaderUrl: result.attribution?.uploader_url,
  };
}

function usePlayback(track: Track | null, autoplay: number) {
  const audio = useRef<HTMLAudioElement>(null),
    generation = useRef(0),
    lastAutoplay = useRef(0),
    failedSources = useRef<string[]>([]),
    hls = useRef<Hls | null>(null),
    preparedSource = useRef<string | null>(null),
    preparing = useRef<AbortController | null>(null);
  const invalidate = useCallback(() => {
    generation.current++;
    preparing.current?.abort();
    preparedSource.current = null;
    const engine = hls.current;
    hls.current = null;
    engine?.destroy();
  }, []);
  const [source, setSource] = useState<{
    provider: string;
    label: string;
    mode: string;
    uploader?: string;
    uploaderUrl?: string;
  } | null>(null);
  const [state, setState] = useState({
    playing: false,
    time: 0,
    duration: 0,
    loading: false,
    message: "",
  });
  const available = !!track && isPlayable(track),
    id = track?.track_id;
  const sources = useMemo(
    () => track?.links?.filter(canPlay) || [],
    [track?.links],
  );
  const sourceKey = sources.map((link) => link.provider).join(",");
  const previousSources = useRef({ id, key: sourceKey });
  const sync = useCallback(() => {
    const element = audio.current;
    if (element)
      setState((state) => ({
        ...state,
        playing: !element.paused && !element.ended,
        time: element.currentTime || 0,
        duration: Number.isFinite(element.duration) ? element.duration : 0,
      }));
  }, []);
  const play = useCallback(
    async (automaticFallback = false) => {
      const element = audio.current;
      if (!element || !id || !available) return;
      if (
        !automaticFallback &&
        (element.error || failedSources.current.length === sources.length)
      )
        failedSources.current = [];
      if (!element.paused) {
        element.pause();
        return;
      }
      const version = ++generation.current;
      async function prepareSource(element: HTMLAudioElement, id: number) {
        setState((state) => ({
          ...state,
          loading: true,
          message: "",
        }));
        const params = new URLSearchParams();
        preparing.current?.abort();
        const controller = new AbortController();
        preparing.current = controller;
        if (failedSources.current.length)
          params.set("exclude", failedSources.current.join(","));
        const result = await api<PlaybackPreparation>(
          `/api/tracks/${id}/playback${params.size ? `?${params}` : ""}`,
          {
            method: "POST",
            signal: controller.signal,
          },
        );
        if (version !== generation.current) return;
        const expected = `/api/tracks/${id}/playback`;
        const description = describePlayback(result, sources, id);
        setSource(description);
        preparedSource.current = description.provider;
        if (
          result.format === "hls" &&
          !element.canPlayType("application/vnd.apple.mpegurl")
        ) {
          const { default: Hls } = await import("hls.js");
          if (version !== generation.current) return;
          if (!Hls.isSupported())
            throw new Error(
              "This browser does not support HLS audio playback.",
            );
          hls.current?.destroy();
          const engine = new Hls({
            xhrSetup: (xhr, url) => {
              const target = new URL(url, location.href);
              if (
                target.origin !== location.origin ||
                target.pathname !== expected ||
                target.searchParams.get("provider") !== result.provider
              )
                throw new Error("Invalid HLS resource.");
              xhr.setRequestHeader("X-Crate-Digger-Web", "1");
            },
          });
          hls.current = engine;
          await new Promise<void>((resolve, reject) => {
            let ready = false;
            const aborted = () =>
              reject(new DOMException("Aborted", "AbortError"));
            controller.signal.addEventListener("abort", aborted, {
              once: true,
            });
            engine.once(Hls.Events.MANIFEST_PARSED, () => {
              ready = true;
              controller.signal.removeEventListener("abort", aborted);
              resolve();
            });
            engine.on(Hls.Events.ERROR, (_, data) => {
              if (!data.fatal || hls.current !== engine) return;
              if (ready) element.dispatchEvent(new Event("error"));
              else {
                controller.signal.removeEventListener("abort", aborted);
                reject(new Error("The HLS audio stream could not be loaded."));
                element.dispatchEvent(new Event("error"));
              }
            });
            engine.loadSource(result.url);
            engine.attachMedia(element);
          });
        } else {
          element.src = result.url;
        }
      }
      try {
        if (!element.getAttribute("src") || element.error) {
          await prepareSource(element, id);
        }
        if (version !== generation.current) return;
        await element.play();
        if (version === generation.current)
          setState((state) => ({ ...state, message: "" }));
      } catch (error) {
        if (
          version === generation.current &&
          (error as Error).name === "NotAllowedError"
        )
          showAutoplayToast();
        if (version === generation.current)
          setState((state) => ({
            ...state,
            message:
              (error as Error).name === "NotAllowedError"
                ? ""
                : (error as Error).message,
          }));
      } finally {
        if (version === generation.current)
          setState((state) => ({ ...state, loading: false }));
      }
    },
    [id, available, sources],
  );
  useEffect(() => {
    invalidate();
    failedSources.current = [];
    setSource(null);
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
    return () => {
      invalidate();
      element?.pause();
      element?.removeAttribute("src");
      element?.load();
    };
  }, [id, invalidate]);
  useEffect(() => {
    const previous = previousSources.current;
    previousSources.current = { id, key: sourceKey };
    if (previous.id === id && previous.key !== sourceKey) {
      invalidate();
      audio.current?.pause();
      audio.current?.removeAttribute("src");
      audio.current?.load();
      setSource(null);
      setState({
        playing: false,
        time: 0,
        duration: 0,
        loading: false,
        message: "",
      });
    }
  }, [id, sourceKey, invalidate]);
  useEffect(() => {
    if (autoplay !== lastAutoplay.current) {
      lastAutoplay.current = autoplay;
      if (audio.current?.paused) void play();
    }
  }, [autoplay, play]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (
        event.key !== " " ||
        event.defaultPrevented ||
        event.isComposing ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        event.shiftKey ||
        !available ||
        (event.target instanceof Element &&
          event.target.closest(
            "input,textarea,select,[contenteditable],a,[role=combobox],[role=slider],[role=radio],[role=tab],[role=checkbox],[role=switch],button:not(.track-select):not([data-playback-toggle]),[role=button]",
          )) ||
        document.querySelector(
          '[role="dialog"]:not([data-slot="sheet-content"]),[role="alertdialog"]',
        )
      )
        return;
      event.preventDefault();
      if (!event.repeat && !state.loading) void play();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [available, play, state.loading]);
  const seek = (time: number) => {
    if (audio.current) audio.current.currentTime = time;
    sync();
  };
  const failed = () => {
    if (audio.current && preparedSource.current) {
      const failedProvider = preparedSource.current;
      if (failedProvider && !failedSources.current.includes(failedProvider)) {
        failedSources.current.push(failedProvider);
        if (
          sources.some((link) => !failedSources.current.includes(link.provider))
        ) {
          invalidate();
          audio.current.pause();
          audio.current.removeAttribute("src");
          audio.current.load();
          void play(true);
          return;
        }
      }
      invalidate();
      audio.current.pause();
      audio.current.removeAttribute("src");
      audio.current.load();
      setState((state) => ({
        ...state,
        playing: false,
        loading: false,
        message:
          "Playback stopped. Press Play to reconnect or open the provider link.",
      }));
    }
  };
  return {
    audio,
    state,
    available,
    trackId: id,
    play,
    seek,
    sync,
    failed,
    source,
    sources,
  };
}
type PlaybackState = ReturnType<typeof usePlayback>;
const PlaybackContext = createContext<PlaybackState | null>(null);
const RowPlaybackContext = createContext<{
  trackId: number | undefined;
  playing: boolean;
  loading: boolean;
  play: PlaybackState["play"];
} | null>(null);

export function TrackPlaybackButton({
  track,
  position,
  onPlay,
  artwork = false,
  children,
}: {
  track: Track;
  position: number;
  onPlay: (id: number) => void;
  artwork?: boolean;
  children?: ReactNode;
}) {
  const playback = useContext(RowPlaybackContext);
  if (!playback) throw new Error("Track playback requires PlaybackProvider");
  const current = playback.trackId === track.track_id;
  const playing = current && playback.playing;
  const className = artwork
    ? "profile-track-select"
    : "track-number text-sm font-normal tabular-nums text-muted-foreground";
  const tooltip = artwork ? `${track.title} — ${track.artist}` : undefined;
  if (!isPlayable(track))
    return artwork ? (
      <Hint content={tooltip}>
        {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to the track tooltip. */}
        <div className={className} tabIndex={0}>
          <Cover track={track} className="row-cover" />
          {children}
        </div>
      </Hint>
    ) : (
      <span className={`${className} size-8`}>{position}</span>
    );
  const icon = playing ? (
    <Pause className="track-play text-foreground" aria-hidden="true" />
  ) : (
    <Play className="track-play text-foreground" aria-hidden="true" />
  );
  return (
    <Button
      variant="ghost"
      size={artwork ? "default" : "icon-sm"}
      className={className}
      tooltip={tooltip}
      aria-label={`${playing ? "Pause" : "Play"} ${track.title}`}
      disabled={current && playback.loading}
      data-playing={playing}
      onClick={() => {
        if (playing) void playback.play();
        else onPlay(track.track_id);
      }}
    >
      {artwork ? (
        <span className="profile-playback-artwork">
          <Cover track={track} className="row-cover" />
          <span className="profile-playback-overlay">{icon}</span>
        </span>
      ) : (
        <>
          <span className="track-position" aria-hidden="true">
            {position}
          </span>
          {icon}
        </>
      )}
      {children}
    </Button>
  );
}

// Children belong to the workspace; audio events only update this provider and
// the controls consuming it, without rendering the library on every time update.
export function PlaybackProvider({
  track,
  autoplay,
  onEnded,
  children,
}: {
  track: Track | null;
  autoplay: number;
  onEnded?: () => void;
  children: ReactNode;
}) {
  const playback = usePlayback(track, autoplay);
  const rowPlayback = useMemo(
    () => ({
      trackId: playback.trackId,
      playing: playback.state.playing,
      loading: playback.state.loading,
      play: playback.play,
    }),
    [
      playback.trackId,
      playback.state.playing,
      playback.state.loading,
      playback.play,
    ],
  );
  return (
    <PlaybackContext value={playback}>
      {/* oxlint-disable-next-line jsx-a11y/media-has-caption -- Provider music streams do not supply caption tracks. */}
      <audio
        ref={playback.audio}
        preload="none"
        onTimeUpdate={playback.sync}
        onDurationChange={playback.sync}
        onLoadedMetadata={playback.sync}
        onPlay={playback.sync}
        onPause={playback.sync}
        onEnded={() => {
          playback.sync();
          onEnded?.();
        }}
        onError={playback.failed}
      />
      <RowPlaybackContext value={rowPlayback}>{children}</RowPlaybackContext>
    </PlaybackContext>
  );
}

const stamp = (value: number) =>
  `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;

export function PlaybackControls({
  library,
  navigate,
}: {
  library: LibraryState;
  navigate: (direction: -1 | 1) => void;
}) {
  const playback = useContext(PlaybackContext);
  if (!playback) throw new Error("Playback controls require PlaybackProvider");
  const state = playback.state;
  return (
    <section
      className="audio-player"
      aria-label="Track playback"
      data-error={!!state.message}
    >
      <span className="sr-only">
        {playback.source?.label ||
          playback.sources[0]?.label ||
          playback.sources[0]?.provider}{" "}
        · {library.selected?.title}
      </span>
      <div className="transport flex flex-wrap items-center justify-center gap-2">
        <Button
          variant="ghost"
          size="icon"
          aria-label="Previous track"
          disabled={
            !adjacentPlayableTrack(
              library.tracks,
              library.selected?.track_id,
              -1,
            )
          }
          onClick={() => navigate(-1)}
        >
          <SkipBack />
        </Button>
        <Button
          variant="outline"
          size="icon"
          className="rounded-full"
          data-playback-toggle
          aria-keyshortcuts="Space"
          tooltip="Play/pause (Space)"
          aria-label={
            state.loading ? "Loading…" : state.playing ? "Pause" : "Play"
          }
          disabled={state.loading || !playback.available}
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
          disabled={
            !adjacentPlayableTrack(
              library.tracks,
              library.selected?.track_id,
              1,
            )
          }
          onClick={() => navigate(1)}
        >
          <SkipForward />
        </Button>
      </div>
      <div
        className="playback-progress flex items-center gap-3"
        inert={!!state.message}
      >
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
      <Hint content={state.message}>
        <p
          role="status"
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text or a scrollable region.
          tabIndex={state.message ? 0 : undefined}
          className="playback-status text-xs text-destructive"
        >
          {state.message}
        </p>
      </Hint>
    </section>
  );
}
function ArtistLinks({ track, detail }: { track: Track; detail?: Track }) {
  const matches = (detail?.facts?.credits || track.facts?.credits || [])
    .filter((person) => person.role === "artist")
    .flatMap((person) => {
      const image =
        person.artwork?.find((image) => image.profile_url) ||
        person.artwork?.find((image) => image.provider === "tidal");
      const id = image?.external_id;
      const url =
        image?.profile_url ||
        (image?.provider === "tidal" && id && /^\d+$/.test(String(id))
          ? `https://tidal.com/browse/artist/${id}`
          : undefined);
      const start = track.artist
        .toLocaleLowerCase()
        .indexOf(person.name.toLocaleLowerCase());
      return url && start >= 0
        ? [
            {
              start,
              end: start + person.name.length,
              url,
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
  navigate,
  compact = false,
}: {
  library: LibraryState;
  navigate: (direction: -1 | 1) => void;
  compact?: boolean;
}) {
  const playback = useContext(PlaybackContext);
  const track = library.selected;
  if (!track) return null;
  const activeProvider = playback?.source?.provider;
  const preferred =
    track.links?.find((link) => link.provider === activeProvider) ||
    primaryProviderLink(track);
  const detail =
    library.detail.data?.track_id === track.track_id
      ? library.detail.data
      : undefined;
  const owned = track.owned || detail?.owned;
  const collectionLabel = `Added to rekordbox: ${dateLabel(track.date_added ?? detail?.date_added)}`;
  const renderPlayerTools = () => (
    <div className="player-tools">
      <div id="detail-actions">
        {owned ? (
          <div className="collection-indicator flex w-[var(--review-actions-width)] justify-end">
            <Hint content={collectionLabel}>
              <span
                className="collection-status flex size-9 items-center justify-center rounded-md text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
                // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text or a scrollable region.
                tabIndex={0}
                role="img"
                aria-label={collectionLabel}
              >
                <svg
                  className="player-brand-mark size-6"
                  viewBox="0 1 22.525 24.905"
                  fill="currentColor"
                  aria-hidden="true"
                  data-provider-logo="rekordbox"
                >
                  <path d="M18.115 11.405c.249.729.385 1.506.385 2.316 0 3.51-2.5 6.437-5.811 7.094v5.09l8.913-5.146c.57-.329.922-.938.922-1.603v-10.3l-4.409 2.549ZM5.843 8.943a7.217 7.217 0 0 1 5.419-2.452c2.156 0 4.096.954 5.418 2.452l4.41-2.548-8.906-5.147a1.862 1.862 0 0 0-1.852 0L1.42 6.395l4.408 2.548h.016Zm-1.819 4.778c0-.81.136-1.587.385-2.316L0 8.855v10.293c0 .657.353 1.274.922 1.603l8.913 5.146v-5.09a7.227 7.227 0 0 1-5.811-7.094v.008Zm10.861-.001a3.62 3.62 0 0 1-3.623 3.624 3.62 3.62 0 0 1-3.623-3.623 3.62 3.62 0 0 1 3.623-3.623 3.62 3.62 0 0 1 3.623 3.623Z" />
                </svg>
              </span>
            </Hint>
          </div>
        ) : (
          <ReviewActions library={library} track={track} />
        )}
      </div>
    </div>
  );
  return (
    <div className={`player-content ${compact ? "player-sheet" : ""}`}>
      <TrackTransition trackId={track.track_id}>
        <div className="player-identity">
          {preferred ? (
            <div id="player-link" className="flex shrink-0 items-center gap-2">
              {[preferred].map((link) => (
                <Button
                  key={link.provider}
                  variant="ghost"
                  size="icon"
                  className="player-provider-link"
                  aria-label={`Open in ${link.label || (link.provider === "tidal" ? "Tidal" : link.provider)}`}
                  asChild
                >
                  <ExternalLink
                    href={link.url}
                    aria-label={`Open in ${link.label || (link.provider === "tidal" ? "Tidal" : link.provider)}`}
                  >
                    <ProviderIcon
                      provider={link.provider}
                      className="player-brand-mark size-6"
                      player
                    />
                  </ExternalLink>
                </Button>
              ))}
            </div>
          ) : (
            <span className="player-provider-placeholder" aria-hidden="true" />
          )}
          <div id="playing" className="playing">
            <ExternalLink href={preferred?.url}>
              <strong>{track.title}</strong>
            </ExternalLink>
            <ArtistLinks track={track} detail={library.detail.data} />
          </div>
        </div>
      </TrackTransition>
      <div className="player-centre" id="compact-playback">
        {isPlayable(track) && (
          <PlaybackControls library={library} navigate={navigate} />
        )}
        {!track.links?.length && (
          <span
            id="player-link"
            className="flex h-full items-center justify-center text-xs text-muted-foreground"
          >
            No listening link yet
          </span>
        )}
      </div>
      {renderPlayerTools()}
    </div>
  );
}
