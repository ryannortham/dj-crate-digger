import {
  openPlayback,
  type EngineSession,
  type PlaybackPreparation,
} from "./playback-engine";
import { flushSync } from "react-dom";
import { canPlay, providerLabel } from "@/lib/providers";
import { PlayQueue, QueueList, PhoneQueueButton } from "./play-queue";
import { useErrorToast } from "@/components/error-toast";
import { useVisibleGenre } from "@/lib/visible-genres";
import { ArtistLinks } from "@/components/artist-links";
import {
  createContext,
  lazy,
  Suspense,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Volume, Volume1, Volume2, VolumeX } from "lucide-react";
import { readStorage, writeStorage } from "@/lib/api";
import type { Link, Track } from "@/lib/types";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { ExternalLink } from "@/components/shared";
import { PlayerTrackTransition } from "@/components/track-transition";
import { TrackSteps, useTrackSteps } from "@/hooks/use-track-steps";
import { ReviewActions, type LibraryState } from "./library";
import { ProviderIcon } from "@/components/provider-icon";
import { PlaybackIcon, Transport } from "@/components/transport";
import { MiniPlayer } from "@/components/mini-player";
import { Cover } from "@/components/artwork";
import { PlayerPaletteProvider } from "./player-colours";
import { dateLabel } from "@/lib/format";
import {
  readPlaybackSession,
  savePlaybackSession,
  type PlaybackSession,
} from "./playback-session";
import {
  describePlayback,
  PlaybackTiming,
  prepareRecording,
  providerKey,
  useNextPlayback,
  type PreloadedPlayback,
} from "./playback-source";
import { showAutoplayToast } from "./autoplay-toast";
import { useScreenWakeLock } from "@/hooks/use-screen-wake-lock";
import { useMediaSession } from "./media-session";

export const isPlayable = (track: Track) => !!track.links?.some(canPlay);
export const isQueuedTrack = (track: Track, includeReviewed = false) =>
  isPlayable(track) &&
  (includeReviewed ||
    !(track.verdict !== undefined ? track.verdict : track.review));
export const primaryProviderLink = (track: Track) =>
  track.links?.find(canPlay) || track.links?.[0];

export function adjacentPlayableTrack(
  tracks: Track[],
  trackId: number | undefined,
  direction: -1 | 1,
  includeReviewed = false,
) {
  const current = tracks.findIndex((track) => track.track_id === trackId);
  if (current < 0) return;
  for (
    let index = current + direction;
    index >= 0 && index < tracks.length;
    index += direction
  ) {
    if (
      direction === 1
        ? isQueuedTrack(tracks[index], includeReviewed)
        : isPlayable(tracks[index])
    )
      return tracks[index];
  }
}

function restoredPosition(session: PlaybackSession | null, id?: number) {
  return session && session.trackId === id ? session.time : -1;
}

function usePlayback(
  track: Track | null,
  autoplay: number,
  next?: Track,
  following?: Track,
) {
  const [history, setHistory] = useState<Track[]>([]);
  const backTarget = useRef<{ id: number; index: number } | null>(null);
  const target = backTarget.current;
  const backwards = target !== null && target.id === track?.track_id;
  const previousIndex = backwards
    ? target.index - 1
    : history.at(-1)?.track_id === track?.track_id
      ? history.length - 2
      : history.length - 1;
  const previousPlayed = history[previousIndex];
  const rememberTrack = useCallback(() => {
    if (!track) return;
    const target = backTarget.current;
    backTarget.current = null;
    setHistory((history) => {
      if (target?.id === track.track_id) {
        // Stepping before the start of history must not make Previous
        // bounce forward to the track we just left.
        return target.index < 0 ? [track] : history.slice(0, target.index + 1);
      }
      return history.at(-1)?.track_id === track.track_id
        ? history
        : [...history, track];
    });
  }, [track]);
  const preparePrevious = useCallback(
    (id: number) => {
      backTarget.current = { id, index: previousIndex };
    },
    [previousIndex],
  );
  const [savedPlayback] = useState(readPlaybackSession);
  const restore = useRef(savedPlayback);
  const restoreStarted = useRef(false);
  const [sound, setSound] = useState(() => {
    const volume = Number(readStorage("crate-digger-volume", "1"));
    return {
      volume:
        Number.isFinite(volume) && volume >= 0 && volume <= 1 ? volume : 1,
      muted: readStorage("crate-digger-muted") === "true",
    };
  });
  const audio = useRef<HTMLAudioElement>(null),
    generation = useRef(0),
    lastAutoplay = useRef(0),
    failedSources = useRef<string[]>([]),
    session = useRef<EngineSession | null>(null),
    preparedSource = useRef<string | null>(null),
    preparing = useRef<AbortController | null>(null);
  useEffect(() => {
    if (audio.current) {
      audio.current.volume = sound.volume;
      audio.current.muted = sound.muted;
    }
    writeStorage("crate-digger-volume", String(sound.volume));
    writeStorage("crate-digger-muted", String(sound.muted));
  }, [sound.volume, sound.muted]);
  const transport = useCallback(
    () => session.current?.media ?? audio.current,
    [],
  );
  const timing = useRef<PlaybackTiming | null>(null);
  const selection = useRef<{ id: number; start: number } | null>(null);
  const selectForPlay = useCallback((id: number) => {
    selection.current = { id, start: performance.now() };
  }, []);
  const beginTiming = useCallback(
    (id: number, retry?: boolean, prepareOnly?: boolean) => {
      if (retry || prepareOnly) return;
      const click = selection.current;
      timing.current = new PlaybackTiming(
        click?.id === id ? click.start : performance.now(),
      );
      selection.current = null;
    },
    [],
  );
  const playing = () => {
    if (
      !preparedSource.current ||
      !session.current ||
      session.current.media.paused
    )
      return;
    const attempt = timing.current;
    timing.current = null;
    attempt?.playing(preparedSource.current);
  };
  const handoff = useRef<PreloadedPlayback | null>(null);
  const fallback = useRef<{
    id: number;
    result: PlaybackPreparation;
    version: number;
  } | null>(null);
  const invalidate = useCallback((retry = false) => {
    if (!retry) timing.current = null;
    session.current?.destroy();
    session.current = null;
    fallback.current = null;
    handoff.current = null;
    generation.current++;
    preparing.current?.abort();
    preparedSource.current = null;
  }, []);
  const [source, setSource] = useState<{
    provider: string;
    label: string;
    mode: string;
    uploader?: string;
    uploaderUrl?: string;
  } | null>(null);
  const [state, setState] = useState({
    syncedId: track?.track_id,
    playing: false,
    time: 0,
    duration: 0,
    loading: false as false | "play" | "prepare",
    showSpinner: false,
    message: "",
  });
  const cached = useNextPlayback(
    next,
    following,
    state.playing && state.syncedId === track?.track_id,
    session,
    track?.track_id,
    previousPlayed,
  );
  const available = !!track && isPlayable(track),
    id = track?.track_id;
  const sources = useMemo(
    () => track?.links?.filter(canPlay) || [],
    [track?.links],
  );
  const sourceKey = providerKey(track);
  const previousSources = useRef({ id, key: sourceKey });
  const sync = useCallback(() => {
    const element = transport();
    if (element) {
      const pending = restore.current?.trackId === id ? restore.current : null;
      const time = Math.max(
        0,
        (element.currentTime || 0) - (session.current?.timeline?.start ?? 0),
      );
      const duration = session.current?.timeline?.duration || element.duration;
      if (id && session.current && !pending)
        savePlaybackSession({
          trackId: id,
          time,
          playing: !element.paused && !element.ended,
        });
      setState((state) => ({
        ...state,
        syncedId: id,
        playing: !element.paused && !element.ended,
        time: pending?.time ?? time,
        duration: Number.isFinite(duration) ? duration : 0,
      }));
    }
  }, [id, transport]);
  const loadedMetadata = () => {
    const element = transport();
    const pending = restore.current;
    if (element && pending && pending.trackId === id) {
      const duration = session.current?.timeline?.duration || element.duration;
      element.currentTime =
        Number.isFinite(duration) && duration > 0
          ? Math.min(pending.time, Math.max(0, duration - 0.1))
          : pending.time;
      restore.current = null;
    }
    sync();
  };
  useEffect(() => {
    window.addEventListener("pagehide", sync);
    return () => window.removeEventListener("pagehide", sync);
  }, [sync]);
  // Rebuild evicted frames or retry a failed decoder on the standalone
  // engine. A pause or newer selection wins over an asynchronous reopen.
  const retryEngine = useCallback(
    function retryEngine(seekTime?: number) {
      const retry = fallback.current;
      const element = audio.current;
      if (!retry || !element) return;
      const resume =
        !element.paused ||
        (!!element.error && retry.version === generation.current);
      const position =
        seekTime ??
        Math.max(
          0,
          element.currentTime - (session.current?.timeline?.start ?? 0),
        );
      const version = ++generation.current;
      const entry =
        seekTime === undefined ? undefined : cached.current.get(retry.id);
      const reuse = entry?.warm ? entry : undefined;
      setState((state) => ({
        ...state,
        loading: resume ? "play" : "prepare",
        showSpinner: !reuse,
        message: "",
      }));
      fallback.current = null;
      // Evicted MediaSource frames can be rebuilt from the encoded replay
      // buffer. Only a decoder failure should bypass that same input.
      if (!reuse) cached.current.discard(retry.id);
      session.current?.destroy();
      session.current = null;
      preparing.current?.abort();
      const controller = new AbortController();
      preparing.current = controller;
      restore.current = { trackId: retry.id, time: position, playing: resume };
      void openPlayback(
        {
          result: retry.result,
          element,
          signal: controller.signal,
          startPosition: position,
          cache: reuse,
        },
        reuse ? () => retryEngine() : undefined,
      )
        .then(async (opened) => {
          if (version !== generation.current) {
            opened.destroy();
            return;
          }
          session.current = opened;
          if (opened.timeline) fallback.current = { ...retry, version };
          if (resume) await opened.media.play();
        })
        .catch((error: Error) => {
          if (version !== generation.current) return;
          if (error.name === "NotAllowedError") showAutoplayToast();
          else element.dispatchEvent(new Event("error"));
        })
        .finally(() => {
          if (version === generation.current)
            setState((state) => ({ ...state, loading: false }));
        });
    },
    [cached],
  );
  const play = useCallback(
    async (automaticFallback?: boolean, prepareOnly?: boolean) => {
      const element = audio.current;
      if (!element || !id || !available) return;
      if (
        !automaticFallback &&
        (element.error || failedSources.current.length === sources.length)
      )
        failedSources.current = [];
      const current = transport()!;
      if (!current.paused && !current.ended) {
        current.pause();
        return;
      }
      const version = ++generation.current;
      beginTiming(id, automaticFallback, prepareOnly);
      let spinner: number | undefined;
      async function prepareSource(element: HTMLAudioElement, id: number) {
        element.preload = restore.current?.trackId === id ? "metadata" : "none";
        setState((state) => ({
          ...state,
          loading: prepareOnly ? "prepare" : "play",
          showSpinner: false,
          message: "",
        }));
        // Block duplicate starts immediately. Give the cache lookup time to
        // resolve before replacing the current transport icon.
        spinner = window.setTimeout(() => {
          if (version === generation.current)
            setState((state) => ({ ...state, showSpinner: true }));
        }, 150);
        preparing.current?.abort();
        const controller = new AbortController();
        preparing.current = controller;
        const { result, entry, source } = await prepareRecording(
          id,
          sourceKey,
          failedSources.current,
          cached.current,
          controller.signal,
        );
        if (version !== generation.current) return;
        // A replay can still be waiting for its first network bytes.
        if (entry.warm?.blob || entry.warm?.hls) window.clearTimeout(spinner);
        timing.current?.resolved(source);
        const description = describePlayback(result, sources, id);
        setSource(description);
        preparedSource.current = description.provider;
        const opened = await openPlayback(
          {
            result,
            element,
            signal: controller.signal,
            startPosition: restoredPosition(restore.current, id),
            cache: entry,
          },
          prepareOnly && !entry.warm?.hls ? undefined : retryEngine,
        );
        if (version !== generation.current) {
          opened.destroy();
          return;
        }
        if (entry.warm) cached.current.set(id, entry);
        session.current = opened;
        timing.current?.attached();
        if (opened.timeline) fallback.current = { id, result, version };
      }
      try {
        if (!session.current || current.error) await prepareSource(element, id);
        if (version !== generation.current) return;
        const active = session.current!;
        if (active.media.ended && active.timeline)
          active.media.currentTime = active.timeline.start;
        if (!prepareOnly) await active.media.play();
        if (version === generation.current)
          setState((state) => ({ ...state, message: "" }));
      } catch (error) {
        if (version === generation.current) timing.current = null;
        function reportPlaybackError(error: unknown) {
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
        }
        reportPlaybackError(error);
      } finally {
        window.clearTimeout(spinner);
        if (version === generation.current)
          setState((state) => ({ ...state, loading: false }));
      }
    },
    [
      id,
      available,
      sources,
      sourceKey,
      cached,
      retryEngine,
      transport,
      beginTiming,
    ],
  );
  useErrorToast(state.message, {
    title: "Playback stopped",
    retry: () => void play(),
    retryLabel: "Retry",
  });
  useEffect(() => {
    const entry = handoff.current;
    if (entry && entry.id === id && entry.key === sourceKey && entry.result) {
      handoff.current = null;
      lastAutoplay.current = autoplay;
      const description = describePlayback(entry.result, sources, entry.id);
      preparedSource.current = description.provider;
      fallback.current = {
        id: entry.id,
        result: entry.result,
        version: generation.current,
      };
      failedSources.current = [];
      setSource(description);
      rememberTrack();
      sync();
      return;
    }
    invalidate();
    if (id && restore.current?.trackId !== id) restore.current = null;
    failedSources.current = [];
    setSource(null);
    const element = audio.current;
    // Keep the native media session attached across a natural queue transition.
    if (
      element &&
      !(id && element.ended && autoplay !== lastAutoplay.current)
    ) {
      element.pause();
      element.removeAttribute("src");
      element.load();
    }
    setState((state) => ({
      ...state,
      loading: false,
      message: "",
      time:
        restore.current && restore.current.trackId === id
          ? restore.current.time
          : 0,
      duration: 0,
      playing: false,
    }));
    // Autoplay is sampled only when the selected track changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, invalidate]);
  useEffect(() => {
    const element = audio.current;
    return () => {
      invalidate();
      element?.pause();
      element?.removeAttribute("src");
      element?.load();
    };
  }, [invalidate]);
  useEffect(() => {
    const previous = previousSources.current;
    previousSources.current = { id, key: sourceKey };
    if (previous.id === id && previous.key !== sourceKey) {
      // An enrichment refresh may add another provider during playback.
      if (
        preparedSource.current &&
        sources.some((link) => link.provider === preparedSource.current)
      )
        return;
      if (id) cached.current.discard(id);
      invalidate();
      audio.current?.pause();
      audio.current?.removeAttribute("src");
      audio.current?.load();
      setSource(null);
      setState({
        syncedId: id,
        playing: false,
        time: 0,
        duration: 0,
        loading: false,
        showSpinner: false,
        message: "",
      });
    }
  }, [id, sources, sourceKey, invalidate, cached]);
  useEffect(() => {
    if (!id || !available || restoreStarted.current) return;
    restoreStarted.current = true;
    if (restore.current?.trackId === id)
      void play(false, !restore.current.playing);
  }, [id, available, play]);
  useEffect(() => {
    if (autoplay !== lastAutoplay.current) {
      lastAutoplay.current = autoplay;
      if (transport()?.paused || transport()?.ended) void play();
    }
  }, [autoplay, play, transport]);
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
        document.querySelector('[data-player-page="genre"]') ||
        (event.target instanceof Element &&
          event.target.closest(
            ".cover-card .track-select,input,textarea,select,[contenteditable],a,[role=combobox],[role=slider],[role=radio],[role=tab],[role=checkbox],[role=switch],button:not(.track-select):not([data-playback-toggle]):not([data-playback-shortcuts]),[role=button]",
          )) ||
        document.querySelector(
          '[role="dialog"]:not([data-slot="sheet-content"]):not([data-slot="toast"]):not([data-slot="play-queue"]),[role="alertdialog"]:not([data-slot="toast"])',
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
    restore.current = null;
    const media = transport();
    if (audio.current && media) {
      const stream = session.current?.timeline;
      if (!stream) media.currentTime = time;
      else if (!stream.seek(time)) {
        retryEngine(time);
        return;
      }
    }
    sync();
  };
  const pause = () => {
    timing.current = null;
    generation.current++;
    if (!session.current) preparing.current?.abort();
    transport()?.pause();
    setState((state) => ({ ...state, loading: false, playing: false }));
  };
  const syncVolume = () => {
    const media = transport();
    if (media) setSound({ volume: media.volume, muted: media.muted });
  };
  const changeVolume = (volume: number) => {
    const media = transport();
    if (!media) return;
    media.volume = volume;
    media.muted = false;
    syncVolume();
  };
  const toggleMute = () => {
    const media = transport();
    if (!media) return;
    if (media.volume === 0) {
      media.volume = 1;
      media.muted = false;
    } else media.muted = !media.muted;
    syncVolume();
  };
  const failed = () => {
    if (id) cached.current.discard(id);
    if (fallback.current) {
      retryEngine();
      return;
    }
    if (audio.current && preparedSource.current) {
      const failedProvider = preparedSource.current;
      if (failedProvider && !failedSources.current.includes(failedProvider)) {
        failedSources.current.push(failedProvider);
        if (
          sources.some((link) => !failedSources.current.includes(link.provider))
        ) {
          invalidate(true);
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
  function advanceBuffered() {
    const entry = next && cached.current.get(next.track_id);
    if (
      !audio.current ||
      !session.current?.timeline?.advance(
        audio.current.currentTime,
        entry ?? null,
      ) ||
      !entry
    )
      return false;
    handoff.current = entry;
    return true;
  }
  return {
    transport,
    advanceBuffered,
    selectForPlay,
    playing,
    rememberTrack,
    previousPlayed,
    preparePrevious,
    backwards,
    audio,
    animating: state.playing || state.loading === "play",
    state: { ...state, loading: !!state.loading },
    available,
    trackId: id,
    play,
    seek,
    pause,
    sync,
    loadedMetadata,
    failed,
    source,
    sources,
    sound,
    syncVolume,
    changeVolume,
    toggleMute,
  };
}
type PlaybackState = ReturnType<typeof usePlayback>;
const PlaybackContext = createContext<PlaybackState | null>(null);
// The optional visual layer must never prevent playback controls from opening.
const Mesh = lazy(() =>
  import("./player-backdrop").catch(() => ({ default: () => <></> })),
);

export function PlayerBackdrop({ track }: { track: Track }) {
  const playback = useContext(PlaybackContext);
  if (!playback) return null;
  return (
    <Suspense fallback={null}>
      <Mesh track={track} playing={playback.animating} audio={playback.audio} />
    </Suspense>
  );
}

const PlayingProviderContext = createContext<PlaybackState["source"]>(null);
const RowPlaybackContext = createContext<{
  showCurrent: boolean;
  onArtworkPlay?: () => void;
  trackId: number | undefined;
  playing: boolean;
  loading: boolean;
  play: PlaybackState["play"];
  selectForPlay: PlaybackState["selectForPlay"];
} | null>(null);

export function useTrackPlayback(track: Track, onPlay: (id: number) => void) {
  const playback = useContext(RowPlaybackContext);
  const source = useContext(PlayingProviderContext);
  if (!playback) throw new Error("Track playback requires PlaybackProvider");
  const current = playback.trackId === track.track_id;
  const playing = current && playback.playing;
  const loading = current && playback.loading;
  return {
    playing,
    loading,
    preview:
      (current && source
        ? source.mode
        : primaryProviderLink(track)?.playback_mode) === "preview",
    showCurrent: current && playback.showCurrent,
    action:
      playback.onArtworkPlay && (playing || loading)
        ? "Now playing:"
        : loading
          ? "Loading"
          : playing
            ? "Pause"
            : "Play",
    toggle: () => {
      if (playing && playback.onArtworkPlay) {
        playback.onArtworkPlay();
        return;
      }
      if (playing || (current && playback.showCurrent)) {
        if (!loading) void playback.play();
      } else {
        playback.selectForPlay(track.track_id);
        onPlay(track.track_id);
      }
      playback.onArtworkPlay?.();
    },
  };
}

export function TrackPlaybackButton({
  track,
  subject = track.title,
  position,
  onPlay,
  artwork = false,
  showTooltip = true,
  children,
}: {
  track: Track;
  subject?: string;
  position: number;
  onPlay: (id: number) => void;
  artwork?: boolean;
  showTooltip?: boolean;
  children?: ReactNode;
}) {
  const { loading, playing, action, toggle, showCurrent, preview } =
    useTrackPlayback(track, onPlay);
  const className = artwork
    ? "profile-track-select"
    : "track-number text-sm font-normal tabular-nums text-muted-foreground";
  const tooltip =
    artwork && showTooltip ? `${track.title} — ${track.artist}` : undefined;
  if (!isPlayable(track))
    return artwork ? (
      <Hint content={tooltip}>
        {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to the track tooltip. */}
        <div className={className} tabIndex={tooltip ? 0 : undefined}>
          <Cover track={track} className="row-cover" />
          {children}
        </div>
      </Hint>
    ) : (
      <span className={`${className} size-8`}>{position}</span>
    );
  const icon = (
    <PlaybackIcon
      loading={loading}
      playing={playing}
      className="track-play text-foreground"
    />
  );
  return (
    <Button
      variant="ghost"
      size={artwork ? "default" : "icon-sm"}
      className={className}
      tooltip={tooltip}
      aria-label={`${action} ${subject}`}
      // oxlint-disable-next-line jsx-a11y/role-supports-aria-props -- ARIA 1.3 global description.
      aria-description={preview ? "Preview" : undefined}
      aria-busy={loading}
      disabled={loading}
      data-playing={playing}
      data-current={showCurrent || undefined}
      onClick={toggle}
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
  keepAwake = false,
  onStarted,
  onArtworkPlay,
  showCurrent = false,
  track,
  autoplay,
  onAdvance,
  continuation,
  previousInQueue,
  nextTrack,
  followingTrack,
  onPrevious,
  children,
}: {
  track: Track | null;
  autoplay: number;
  keepAwake?: boolean;
  onStarted?: () => void;
  onArtworkPlay?: () => void;
  showCurrent?: boolean;
  onAdvance?: () => void;
  continuation?: ReturnType<typeof usePlaybackActions>["continuation"];
  previousInQueue?: Track;
  nextTrack?: Track;
  followingTrack?: Track;
  onPrevious?: (track: Track) => void;
  children: ReactNode;
}) {
  const playback = usePlayback(track, autoplay, nextTrack, followingTrack);
  // If a slow page arrives after the track ended, advance once, provided
  // neither the listener nor a filter change superseded that request.
  const [waiting, setWaiting] = useState<string>();
  const cursor =
    continuation && `${continuation.scope}:${track?.track_id}:${autoplay}`;
  useEffect(() => {
    if (waiting) {
      if (waiting !== cursor || nextTrack || !continuation?.more) {
        setWaiting(undefined);
        if (waiting === cursor && nextTrack) onAdvance?.();
        return;
      }
    }
    if (waiting || playback.state.playing) void continuation?.refill?.();
  }, [
    waiting,
    cursor,
    nextTrack,
    continuation,
    playback.state.playing,
    onAdvance,
  ]);
  const { preparePrevious, backwards, rememberTrack } = playback;
  // A direct start or restore may have no history. Let the controls step
  // back through the queue without listing unplayed tracks as past plays.
  const previousTrack = playback.previousPlayed ?? previousInQueue;
  const steps = useMemo<React.ContextType<typeof TrackSteps>>(
    () => ({
      direction: backwards ? -1 : 1,
      previousTrack: onPrevious ? previousTrack : undefined,
      nextTrack: onAdvance ? nextTrack : undefined,
      previous:
        previousTrack && onPrevious
          ? () => {
              preparePrevious(previousTrack.track_id);
              onPrevious(previousTrack);
            }
          : undefined,
      next:
        nextTrack && onAdvance
          ? () => {
              // A manual skip can beat the audio element's first play event.
              // Keep the track we just left reachable via Previous.
              if (track && isPlayable(track)) rememberTrack();
              onAdvance();
            }
          : undefined,
    }),
    [
      backwards,
      previousTrack,
      preparePrevious,
      rememberTrack,
      track,
      onPrevious,
      nextTrack,
      onAdvance,
    ],
  );
  useScreenWakeLock(keepAwake && playback.available && playback.state.playing);
  useMediaSession({
    track,
    available: playback.available,
    ...playback.state,
    play: () => {
      if (playback.transport()?.paused && !playback.state.loading)
        void playback.play();
    },
    pause: () => {
      setWaiting(undefined);
      playback.pause();
    },
    seek: playback.seek,
    previous: steps.previous,
    next: steps.next,
  });
  const rowPlayback = useMemo(
    () => ({
      showCurrent,
      onArtworkPlay,
      trackId: playback.trackId,
      playing: playback.state.playing,
      loading: playback.state.loading,
      play: playback.play,
      selectForPlay: playback.selectForPlay,
    }),
    [
      showCurrent,
      onArtworkPlay,
      playback.trackId,
      playback.state.playing,
      playback.state.loading,
      playback.play,
      playback.selectForPlay,
    ],
  );
  return (
    <PlaybackContext value={playback}>
      {/* oxlint-disable-next-line jsx-a11y/media-has-caption -- Provider music streams do not supply caption tracks. */}
      <audio
        ref={playback.audio}
        preload="none"
        onTimeUpdate={() => {
          if (onAdvance && playback.advanceBuffered()) flushSync(onAdvance);
          else playback.sync();
        }}
        onDurationChange={playback.sync}
        onLoadedMetadata={playback.loadedMetadata}
        onPlay={() => {
          setWaiting(undefined);
          onStarted?.();
          playback.rememberTrack();
          playback.sync();
        }}
        onPlaying={playback.playing}
        onPause={playback.sync}
        onVolumeChange={playback.syncVolume}
        onEnded={() => {
          playback.sync();
          if (!nextTrack && continuation?.more) setWaiting(cursor);
          else flushSync(() => onAdvance?.());
        }}
        onError={playback.failed}
      />
      <PlayingProviderContext value={playback.source}>
        <RowPlaybackContext value={rowPlayback}>
          <PlayerPaletteProvider track={track}>
            <TrackSteps value={steps}>{children}</TrackSteps>
          </PlayerPaletteProvider>
        </RowPlaybackContext>
      </PlayingProviderContext>
    </PlaybackContext>
  );
}

const stamp = (value: number) =>
  `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;

function PlaybackSlider({
  trackId,
  label,
  value,
  max,
  step,
  disabled = false,
  formatValue,
  onValueChange,
  commitOnRelease = false,
}: {
  trackId?: number;
  label: string;
  value: number;
  max: number;
  step: number;
  disabled?: boolean;
  formatValue: (value: number) => string;
  onValueChange: (value: number) => void;
  commitOnRelease?: boolean;
}) {
  const [drag, setDrag] = useState<number | null>(null);
  const position = drag ?? value;
  const [preview, setPreview] = useState<number | null>(null);
  const capture = useRef<{ target: Element; pointerId: number } | null>(null);
  // Keep the rail mounted between tracks, but never commit an old scrub
  // against the new recording if the listener releases after a skip.
  useLayoutEffect(() => {
    const pointer = capture.current;
    if (pointer?.target.hasPointerCapture(pointer.pointerId))
      pointer.target.releasePointerCapture(pointer.pointerId);
    capture.current = null;
    setDrag(null);
    setPreview(null);
  }, [trackId]);
  return (
    <div className="playback-seek">
      <Slider
        className="playback-slider"
        aria-label={label}
        aria-valuetext={formatValue(position)}
        value={[position]}
        min={0}
        max={max}
        step={step}
        disabled={disabled}
        style={
          {
            "--seek-preview": `${(preview ?? 0) * 100}%`,
            "--seek-position": Math.min(1, position / max),
          } as React.CSSProperties
        }
        onPointerDown={(event) => {
          if (disabled) return event.preventDefault();
          const { target, pointerId } = event;
          if (target instanceof Element)
            capture.current = { target, pointerId };
        }}
        onPointerMove={(event) => {
          if (disabled || event.pointerType === "touch") return;
          const bar = event.currentTarget.getBoundingClientRect();
          setPreview(
            Math.max(0, Math.min(1, (event.clientX - bar.left) / bar.width)),
          );
        }}
        onPointerLeave={() => setPreview(null)}
        onPointerCancel={() => {
          setPreview(null);
          setDrag(null);
        }}
        onLostPointerCapture={() => {
          capture.current = null;
          setDrag(null);
        }}
        onValueChange={([next]) => {
          if (commitOnRelease) setDrag(next);
          else onValueChange(next);
        }}
        onValueCommit={([next]) => {
          if (commitOnRelease) onValueChange(next);
        }}
        onKeyUp={() => setDrag(null)}
        onBlur={() => setDrag(null)}
      />
      {preview !== null && !disabled && (
        <span
          className="playback-seek-time"
          style={{ left: `${preview * 100}%` }}
          aria-hidden="true"
        >
          {formatValue(preview * max)}
        </span>
      )}
    </div>
  );
}

function VolumeControl({
  playback,
  available = true,
}: {
  playback: PlaybackState;
  available?: boolean;
}) {
  const volume = playback.sound.muted ? 0 : playback.sound.volume;
  const Icon =
    volume === 0
      ? VolumeX
      : volume <= 1 / 3
        ? Volume
        : volume <= 2 / 3
          ? Volume1
          : Volume2;
  return (
    <div
      className={`volume-control ${available ? "" : "invisible"}`}
      role="group"
      aria-label="Volume control"
      aria-hidden={!available}
      inert={!available}
    >
      <Button
        variant="ghost"
        size="icon"
        className="rounded-full"
        aria-label={volume === 0 ? "Unmute" : "Mute"}
        tooltip={volume === 0 ? "Unmute" : "Mute"}
        onClick={playback.toggleMute}
      >
        <Icon aria-hidden="true" />
      </Button>
      <PlaybackSlider
        label="Volume"
        value={volume}
        max={1}
        step={0.01}
        formatValue={(value) => `${Math.round(value * 100)}%`}
        onValueChange={playback.changeVolume}
      />
    </div>
  );
}
type PlaybackControlsProps = {
  library: LibraryState;
  nowPlaying?: boolean;
  trailing?: ReactNode;
};

export function PlaybackControls({
  library,
  nowPlaying,
  trailing,
}: PlaybackControlsProps) {
  const playback = useContext(PlaybackContext);
  const steps = useTrackSteps();
  const { preview } = usePlayerLink(library.playbackTrack);
  if (!playback) throw new Error("Playback controls require PlaybackProvider");
  const state = playback.state;
  const duration = state.syncedId === playback.trackId ? state.duration : 0;
  const time = duration ? state.time : 0;
  // Fade the old duration while the new metadata arrives. Only the live
  // duration can enable seeking or supply an accessible value.
  const [lastDuration, setLastDuration] = useState(0);
  if (nowPlaying && duration && duration !== lastDuration)
    setLastDuration(duration);
  const displayDuration = duration || lastDuration;
  return (
    <section
      className="audio-player"
      aria-label="Track playback"
      data-error={!!state.message}
      data-playing={state.playing}
    >
      <span className="sr-only">
        {playback.source?.label ||
          playback.sources[0]?.label ||
          playback.sources[0]?.provider}{" "}
        · {library.playbackTrack?.title}
      </span>
      <Transport
        nowPlaying={nowPlaying}
        preview={preview}
        loading={state.loading}
        showSpinner={state.loading && state.showSpinner}
        playing={playback.animating}
        previous={steps.previous}
        next={steps.next}
        play={playback.available ? () => void playback.play() : undefined}
        trailing={trailing}
      />
      <div className="playback-progress flex items-center gap-3">
        <span className="elapsed text-xs tabular-nums text-muted-foreground">
          {displayDuration ? stamp(time) : null}
        </span>
        <PlaybackSlider
          trackId={playback.trackId}
          label="Playback position"
          commitOnRelease
          value={time}
          max={duration || 1}
          step={0.1}
          disabled={!duration}
          formatValue={stamp}
          onValueChange={playback.seek}
        />
        <span
          className="duration text-xs tabular-nums text-muted-foreground"
          aria-hidden={!duration}
        >
          {displayDuration ? stamp(displayDuration) : null}
        </span>
      </div>
    </section>
  );
}
export function usePlayerLink(track: Track | null) {
  const source = useContext(PlayingProviderContext);
  const link =
    track &&
    (track.links?.find((entry) => entry.provider === source?.provider) ??
      primaryProviderLink(track));
  return {
    link,
    preview: !!link && (source?.mode ?? link.playback_mode) === "preview",
  };
}

export function PlayerProviderLink({
  link,
  preview,
}: {
  link?: Link | null;
  preview?: boolean;
}) {
  if (!link)
    return <span className="player-provider-placeholder" aria-hidden="true" />;
  return (
    <div id="player-link" className="flex shrink-0 items-center gap-2">
      <Button
        variant="ghost"
        size="icon"
        className="player-provider-link"
        aria-label={`Open in ${providerLabel(link.provider, link.label)}`}
        asChild
      >
        <ExternalLink
          href={link.url}
          aria-description={preview ? "Preview" : undefined}
          aria-label={`Open in ${providerLabel(link.provider, link.label)}`}
        >
          <ProviderIcon
            provider={link.provider}
            className="player-brand-mark size-6"
            player
          />
        </ExternalLink>
      </Button>
    </div>
  );
}

export function PlaybackQueue({
  library,
  onSelect,
}: {
  library: LibraryState;
  onSelect: (track: Track) => void;
}) {
  return (
    library.playbackTrack && (
      <QueueList
        onReorder={library.reorderPlayback}
        tracks={library.playbackTracks}
        current={library.playbackTrack}
        continuation={library.continuation}
        includeReviewed={library.playbackIncludesReviewed}
        onSelect={onSelect}
      />
    )
  );
}

// All entry points request playback through the same session. Transport
// commands keep its ordering and never steal an explicit inspection.
export function usePlaybackActions(library: LibraryState) {
  const [autoplay, setAutoplay] = useState(0);
  function start() {
    setAutoplay((value) => value + 1);
  }
  const { playbackTracks, playbackTrack, playbackIncludesReviewed } = library;
  function selectPlaybackTrack(track: Track) {
    const present = playbackTracks.some(
      (item) => item.track_id === track.track_id,
    );
    if (library.playingRelated || !present)
      library.playRelated(
        track,
        present ? playbackTracks : [track, ...playbackTracks],
      );
    else library.playTrack(track.track_id, "transport");
    start();
  }
  function playInspected(track: Track) {
    const listed = library.tracks.some(
      (item) => item.track_id === track.track_id,
    );
    if (
      listed &&
      library.contextView !== "queue" &&
      library.contextView !== "reviewed"
    )
      library.playHistory(track, library.tracks, "details");
    else if (playbackTracks.some((item) => item.track_id === track.track_id))
      return selectPlaybackTrack(track);
    else if (listed) library.playTrack(track.track_id, "transport");
    else library.playRelated(track, [track]);
    start();
  }
  const previousInQueue = adjacentPlayableTrack(
    playbackTracks,
    playbackTrack?.track_id,
    -1,
  );
  const nextTrack = adjacentPlayableTrack(
    playbackTracks,
    playbackTrack?.track_id,
    1,
    playbackIncludesReviewed,
  );
  const followingTrack =
    nextTrack &&
    adjacentPlayableTrack(
      playbackTracks,
      nextTrack.track_id,
      1,
      playbackIncludesReviewed,
    );
  return {
    autoplay,
    previousInQueue,
    nextTrack,
    followingTrack,
    continuation: library.continuation,
    playFromQueue: (track: Track) => {
      library.playFromQueue(track);
      start();
    },
    selectPlaybackTrack,
    playInspected,
    advancePlayback: () => {
      if (nextTrack) selectPlaybackTrack(nextTrack);
    },
    playTrack: (id: number) => {
      library.playTrack(id);
      start();
    },
    playHistory: (track: Track, items: Track[]) => {
      library.playHistory(track, items);
      start();
    },
    playRelated: (track: Track, items: Track[]) => {
      library.playRelated(track, items);
      start();
    },
  };
}

function TransportControls(props: PlaybackControlsProps) {
  const { library, trailing } = props;
  return library.playbackTrack && isPlayable(library.playbackTrack) ? (
    <PlaybackControls {...props} />
  ) : (
    trailing
  );
}

export function MiniPlayback({
  library,
  onTrack,
  onDismiss,
}: {
  library: LibraryState;
  onTrack: () => void;
  onDismiss?: () => void;
}) {
  const playback = useContext(PlaybackContext);
  const track = library.playbackTrack;
  const { preview } = usePlayerLink(track);
  return (
    track && (
      <MiniPlayer
        track={track}
        preview={preview}
        onOpen={onTrack}
        onDismiss={onDismiss}
        state={playback?.state}
      >
        <TransportControls library={library} />
      </MiniPlayer>
    )
  );
}

export function Player({
  library,
  desktop,
}: {
  library: LibraryState;
  desktop?: {
    onQueueSelect: (track: Track) => void;
    onTrack: (track: Track) => void;
    onPerson: (id: number) => void;
  };
}) {
  const playback = useContext(PlaybackContext);
  const track = library.playbackTrack;
  const genreRef = useVisibleGenre<HTMLDivElement>(track);
  const { link: preferred, preview } = usePlayerLink(track);
  if (!track) return null;
  function playerContext(track: Track) {
    const detail =
      library.playbackDetail.data?.track_id === track.track_id
        ? library.playbackDetail.data
        : undefined;
    const owned = track.owned || detail?.owned;
    const collectionLabel = `Added to rekordbox: ${dateLabel(track.date_added ?? detail?.date_added)}`;
    return { detail, owned, collectionLabel };
  }
  const { detail, owned, collectionLabel } = playerContext(track);
  const queue = desktop && (
    <PlayQueue
      onReorder={library.reorderPlayback}
      continuation={library.continuation}
      tracks={library.playbackTracks}
      current={track}
      includeReviewed={library.playbackIncludesReviewed}
      onSelect={desktop.onQueueSelect}
    />
  );
  const volume = desktop && playback && (
    <VolumeControl playback={playback} available={isPlayable(track)} />
  );
  const renderPlayerTools = () => (
    <div className="player-tools">
      {queue}
      {volume}
      <div id="detail-actions">
        {owned ? (
          <div className="collection-indicator flex w-[var(--review-actions-width)] justify-end">
            <Hint content={collectionLabel}>
              <span
                className="collection-status flex size-9 items-center justify-center rounded-md text-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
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
          <ReviewActions library={library} track={track} labelled={!desktop} />
        )}
      </div>
    </div>
  );
  const renderPlayback = () => (
    <div className="player-centre" id="compact-playback">
      <TransportControls
        library={library}
        nowPlaying={!desktop}
        trailing={!desktop && <PhoneQueueButton />}
      />
      {!track.links?.length && (
        <span
          id="player-link"
          className="flex h-full items-center justify-center text-xs text-muted-foreground"
        >
          No listening link yet
        </span>
      )}
    </div>
  );
  const renderIdentity = () =>
    desktop && (
      <PlayerTrackTransition trackId={track.track_id}>
        <div className="player-identity">
          <div data-track-motion="metadata">
            <PlayerProviderLink link={preferred} preview={preview} />
          </div>
          <Cover track={track} className="player-cover" player="compact" />
          <div
            ref={genreRef}
            id="playing"
            className="playing"
            data-track-motion="metadata"
          >
            <button
              type="button"
              className="block w-full min-w-0 text-left hover:underline focus-visible:underline"
              onClick={() => desktop.onTrack(track)}
            >
              <strong>{track.title}</strong>
            </button>
            <div className="flex min-w-0 items-baseline gap-1">
              <ArtistLinks
                track={track}
                detail={detail}
                onPerson={desktop.onPerson}
              />
            </div>
          </div>
        </div>
      </PlayerTrackTransition>
    );
  return (
    <div className={`player-content ${desktop ? "" : "player-sheet"}`}>
      {renderIdentity()}
      {!desktop &&
        playback?.available &&
        (playback.sound.muted || playback.sound.volume === 0) && (
          <Button
            variant="ghost"
            className="self-center text-primary"
            onClick={playback.toggleMute}
          >
            <VolumeX /> Enable sound
          </Button>
        )}
      {renderPlayback()}
      {renderPlayerTools()}
    </div>
  );
}
