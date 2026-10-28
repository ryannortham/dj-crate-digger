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
import {
  ExternalLink as ExternalIcon,
  LoaderCircle,
  Pause,
  Play,
  SkipBack,
  SkipForward,
} from "lucide-react";
import { api } from "@/lib/api";
import type { Link, Track } from "@/lib/types";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { ExternalLink } from "@/components/shared";
import { TrackTransition } from "@/components/track-transition";
import { ReviewActions, type LibraryState } from "./library";
import { Cover } from "@/components/artwork";
import { dateLabel } from "@/lib/format";
import type Hls from "hls.js";

const canPlay = (link: Link) =>
  !!link.playback_mode ||
  (link.playback_mode === undefined && link.provider === "tidal");
export const isPlayable = (track: Track) => !!track.links?.some(canPlay);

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

export function usePlayback(track: Track | null, autoplay: number) {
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
      try {
        if (!element.getAttribute("src") || element.error) {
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
          const result = await api<{
            url: string;
            provider?: string;
            label?: string;
            mode?: string;
            format?: "audio" | "hls";
            attribution?: { uploader?: string; uploader_url?: string };
          }>(`/api/tracks/${id}/playback${params.size ? `?${params}` : ""}`, {
            method: "POST",
            signal: controller.signal,
          });
          if (version !== generation.current) return;
          const expected = `/api/tracks/${id}/playback`;
          const selected =
            sources.find((link) => link.provider === result.provider) ||
            sources[0];
          const pinned = `${expected}?provider=${encodeURIComponent(result.provider || "")}`;
          if (
            (result.url !== expected && result.url !== pinned) ||
            (result.provider &&
              !sources.some((link) => link.provider === result.provider)) ||
            (result.mode && !["full", "preview"].includes(result.mode)) ||
            (result.format && !["audio", "hls"].includes(result.format))
          )
            throw new Error("Invalid playback response.");
          setSource({
            provider: result.provider || selected.provider,
            label: result.label || selected.label || selected.provider,
            mode: result.mode || selected.playback_mode || "full",
            uploader: result.attribution?.uploader,
            uploaderUrl: result.attribution?.uploader_url,
          });
          preparedSource.current = result.provider || selected.provider;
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
                  reject(
                    new Error("The HLS audio stream could not be loaded."),
                  );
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
        if (version !== generation.current) return;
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
export type PlaybackState = ReturnType<typeof usePlayback>;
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
    track.links?.find(canPlay) ||
    track.links?.[0];
  const detail =
    library.detail.data?.track_id === track.track_id
      ? library.detail.data
      : undefined;
  const owned = track.owned || detail?.owned;
  const collectionLabel = `Added to rekordbox: ${dateLabel(track.date_added ?? detail?.date_added)}`;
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
                    {link.provider === "tidal" ? (
                      <svg
                        className="player-brand-mark size-6"
                        viewBox="0 2.4 16 10.667"
                        fill="currentColor"
                        aria-hidden="true"
                        data-provider-logo="tidal"
                      >
                        <path d="M2.6667 2.40002L0 5.06646L2.6667 7.7329L5.33341 5.06646L2.6667 2.40002Z M5.33354 5.06849L8.00024 2.40206L10.6668 5.06832L13.3333 2.40206L16 5.06849L13.3333 7.73493L10.6668 5.06832L8.00036 7.73482L10.6661 10.4003L7.99939 13.0667L5.33268 10.4003L7.99928 7.73396L5.33354 5.06849Z" />
                      </svg>
                    ) : link.provider === "beatport" ? (
                      <svg
                        className="player-brand-mark size-6"
                        viewBox="217.6 233.6 600.1 746.7"
                        fill="currentColor"
                        aria-hidden="true"
                        data-provider-logo="beatport"
                      >
                        <path d="M817.7,763.3c0,120-95.8,217-217,217c-120,0-215.8-94.6-215.8-217c0-57.6,21.8-108.5,56.4-146.7L294.6,763.3l-77-77 l165.5-163.7c22.4-22.4,33.9-51.5,33.9-83.6V233.6h108.5V439c0,63-22.4,116.4-66.1,160l-4.9,4.8c38.2-35.2,90.3-56.4,146.1-56.4 C723.8,547.5,817.7,645.1,817.7,763.3z M719.5,763.3c0-64.3-53.3-116.4-118.8-116.4c-66.1,0-117.6,54.6-117.6,116.4 c0,63.6,52.1,117.6,117.6,117.6C668.6,880.9,719.5,825.8,719.5,763.3z" />
                      </svg>
                    ) : link.provider === "soundcloud" ? (
                      <svg
                        className="player-brand-mark size-6"
                        viewBox="0 0 143 64"
                        fill="currentColor"
                        aria-hidden="true"
                        data-provider-logo="soundcloud"
                      >
                        <path
                          d="M308.984235,1169.99251 C308.382505,1180.70295 299.444837,1189.03525 288.718543,1188.88554 L240.008437,1188.88554 C237.777524,1188.86472 235.977065,1187.05577 235.966737,1184.82478 L235.966737,1132.37801 C235.894282,1130.53582 236.962478,1128.83883 238.654849,1128.10753 C238.654849,1128.10753 243.135035,1124.99996 252.572022,1124.99996 C258.337036,1124.99309 263.996267,1126.54789 268.948531,1129.49925 C276.76341,1134.09703 282.29495,1141.75821 284.200228,1150.62285 C285.880958,1150.14737 287.620063,1149.90993 289.36674,1149.91746 C294.659738,1149.88414 299.738952,1152.0036 303.438351,1155.78928 C307.13775,1159.57496 309.139562,1164.70168 308.984235,1169.99251 Z M229.885123,1135.69525 C231.353099,1153.48254 232.420718,1169.70654 229.885123,1187.43663 C229.796699,1188.23857 229.119091,1188.84557 228.312292,1188.84557 C227.505494,1188.84557 226.827885,1188.23857 226.739461,1187.43663 C224.375448,1169.85905 225.404938,1153.33003 226.739461,1135.69525 C226.672943,1135.09199 226.957336,1134.50383 227.471487,1134.18133 C227.985639,1133.85884 228.638946,1133.85884 229.153097,1134.18133 C229.667248,1134.50383 229.951641,1135.09199 229.885123,1135.69525 Z M220.028715,1187.4557 C219.904865,1188.26549 219.208361,1188.86356 218.389157,1188.86356 C217.569953,1188.86356 216.87345,1188.26549 216.7496,1187.4557 C214.986145,1172.28686 214.986145,1156.96477 216.7496,1141.79593 C216.840309,1140.9535 217.551388,1140.31488 218.398689,1140.31488 C219.245991,1140.31488 219.95707,1140.9535 220.047779,1141.79593 C222.005153,1156.95333 221.998746,1172.29994 220.028715,1187.4557 Z M210.153241,1140.2517 C211.754669,1156.55195 212.479125,1171.15545 210.134176,1187.41757 C210.134176,1188.29148 209.425728,1188.99993 208.551813,1188.99993 C207.677898,1188.99993 206.969449,1188.29148 206.969449,1187.41757 C204.70076,1171.36516 205.463344,1156.34224 206.969449,1140.2517 C207.05845,1139.43964 207.744425,1138.82474 208.561345,1138.82474 C209.378266,1138.82474 210.06424,1139.43964 210.153241,1140.2517 Z M200.258703,1187.47476 C200.169129,1188.29694 199.474788,1188.91975 198.647742,1188.91975 C197.820697,1188.91975 197.126356,1188.29694 197.036782,1187.47476 C195.216051,1173.32359 195.216051,1158.99744 197.036782,1144.84627 C197.036782,1143.94077 197.770837,1143.20671 198.676339,1143.20671 C199.581842,1143.20671 200.315897,1143.94077 200.315897,1144.84627 C202.251054,1158.99121 202.231809,1173.33507 200.258703,1187.47476 Z M190.383229,1155.50339 C192.880695,1166.56087 191.755882,1176.32196 190.287906,1187.58915 C190.168936,1188.33924 189.522207,1188.89148 188.762737,1188.89148 C188.003266,1188.89148 187.356537,1188.33924 187.237567,1187.58915 C185.903044,1176.47448 184.797296,1166.48462 187.142244,1155.50339 C187.142244,1154.60842 187.867763,1153.8829 188.762737,1153.8829 C189.65771,1153.8829 190.383229,1154.60842 190.383229,1155.50339 Z M180.526821,1153.82571 C182.814575,1165.15009 182.071055,1174.7396 180.469627,1186.10211 C180.27898,1187.7798 177.400223,1187.79886 177.247706,1186.10211 C175.798795,1174.91118 175.112468,1165.0357 177.190512,1153.82571 C177.281785,1152.97315 178.001234,1152.32661 178.858666,1152.32661 C179.716099,1152.32661 180.435548,1152.97315 180.526821,1153.82571 Z M170.575089,1159.31632 C172.977231,1166.82778 172.157452,1172.92846 170.479765,1180.63056 C170.391921,1181.42239 169.722678,1182.02149 168.925999,1182.02149 C168.12932,1182.02149 167.460077,1181.42239 167.372232,1180.63056 C165.923321,1173.08097 165.332318,1166.84684 167.23878,1159.31632 C167.330053,1158.46376 168.049502,1157.81722 168.906934,1157.81722 C169.764367,1157.81722 170.483816,1158.46376 170.575089,1159.31632 Z"
                          transform="translate(-166.000000, -1125.000000)"
                        />
                      </svg>
                    ) : (
                      <ExternalIcon className="size-4" />
                    )}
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
      <div className="player-tools">
        <div id="detail-actions">
          {owned ? (
            <div className="collection-indicator flex w-[var(--review-actions-width)] justify-end">
              <Hint content={collectionLabel}>
                <span
                  className="collection-status flex size-9 items-center justify-center rounded-md text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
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
    </div>
  );
}
