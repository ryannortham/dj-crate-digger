import { AudioTimeline, supportsTimeline } from "./audio-timeline";
import { flushSync } from "react-dom";
import { providerLabel } from "@/lib/providers";
import { PlayQueue, QueueList } from "./play-queue";
import { useErrorToast } from "@/components/error-toast";
import { useVisibleGenre } from "@/lib/visible-genres";
import { ArtistLinks } from "@/components/artist-links";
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
import { Volume, Volume1, Volume2, VolumeX } from "lucide-react";
import { readStorage, writeStorage } from "@/lib/api";
import type { Link, Track } from "@/lib/types";
import { Hint } from "@/components/ui/tooltip";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { ExternalLink } from "@/components/shared";
import { TrackTransition } from "@/components/track-transition";
import { ReviewActions, type LibraryState } from "./library";
import { ProviderIcon } from "@/components/provider-icon";
import { PlaybackIcon, Transport } from "@/components/transport";
import { MiniPlayer } from "@/components/mini-player";
import { Cover } from "@/components/artwork";
import { dateLabel } from "@/lib/format";
import type Hls from "hls.js";
import {
  readPlaybackSession,
  savePlaybackSession,
  type PlaybackSession,
} from "./playback-session";
import {
  canPlay,
  describePlayback,
  prepareRecording,
  useNextPlayback,
  type PreloadedPlayback,
} from "./playback-source";
import { showAutoplayToast } from "./autoplay-toast";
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

function usePlayback(track: Track | null, autoplay: number, next?: Track) {
  const [history, setHistory] = useState<Track[]>([]);
  const backTarget = useRef<number | null>(null);
  const previousIndex =
    backTarget.current !== null &&
    history[backTarget.current]?.track_id === track?.track_id
      ? backTarget.current - 1
      : history.at(-1)?.track_id === track?.track_id
        ? history.length - 2
        : history.length - 1;
  const previousPlayed = history[previousIndex];
  const played = () => {
    if (!track) return;
    const target = backTarget.current;
    backTarget.current = null;
    setHistory((history) => {
      if (target !== null && history[target]?.track_id === track.track_id)
        return history.slice(0, target + 1);
      return history.at(-1)?.track_id === track.track_id
        ? history
        : [...history, track];
    });
  };
  const preparePrevious = () => {
    backTarget.current = previousIndex;
  };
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
    hls = useRef<Hls | null>(null),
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
  const timeline = useRef<AudioTimeline<PreloadedPlayback> | null>(null);
  const handoff = useRef<PreloadedPlayback | null>(null);
  const nativeRetry = useRef<{
    id: number;
    url: string;
    version: number;
  } | null>(null);
  const invalidate = useCallback(() => {
    timeline.current?.destroy();
    timeline.current = null;
    nativeRetry.current = null;
    handoff.current = null;
    generation.current++;
    preparing.current?.abort();
    preparedSource.current = null;
    if (activeBlobUrl.current) {
      URL.revokeObjectURL(activeBlobUrl.current);
      activeBlobUrl.current = null;
    }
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
  const cached = useNextPlayback(
    next,
    state.playing,
    timeline,
    track?.track_id,
  );
  const activeBlobUrl = useRef<string | null>(null);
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
    if (element) {
      const pending = restore.current?.trackId === id ? restore.current : null;
      const time = Math.max(
        0,
        (element.currentTime || 0) - (timeline.current?.start ?? 0),
      );
      const duration = timeline.current?.duration || element.duration;
      if (id && element.getAttribute("src") && !pending)
        savePlaybackSession({
          trackId: id,
          time,
          playing: !element.paused && !element.ended,
        });
      setState((state) => ({
        ...state,
        playing: !element.paused && !element.ended,
        time: pending?.time ?? time,
        duration: Number.isFinite(duration) ? duration : 0,
      }));
    }
  }, [id]);
  const loadedMetadata = () => {
    const element = audio.current;
    const pending = restore.current;
    if (element && pending && pending.trackId === id) {
      element.currentTime =
        Number.isFinite(element.duration) && element.duration > 0
          ? Math.min(pending.time, Math.max(0, element.duration - 0.1))
          : pending.time;
      restore.current = null;
    }
    sync();
  };
  useEffect(() => {
    window.addEventListener("pagehide", sync);
    return () => window.removeEventListener("pagehide", sync);
  }, [sync]);
  // If a file cannot be fragmented, try the same pinned stream through the
  // browser before moving on to another provider. Honour a concurrent pause.
  const retryNative = useCallback((seekTime?: number) => {
    const retry = nativeRetry.current;
    const element = audio.current;
    if (!retry || !element) return;
    const resume =
      !element.paused ||
      (!!element.error && retry.version === generation.current);
    const position =
      seekTime ??
      Math.max(0, element.currentTime - (timeline.current?.start ?? 0));
    ++generation.current;
    setState((state) => ({ ...state, loading: false, message: "" }));
    nativeRetry.current = null;
    timeline.current?.destroy();
    timeline.current = null;
    if (position || seekTime !== undefined)
      restore.current = { trackId: retry.id, time: position, playing: resume };
    element.src = retry.url;
    if (resume)
      void element.play().catch((error: Error) => {
        if (error.name === "NotAllowedError") showAutoplayToast();
      });
  }, []);
  const play = useCallback(
    async (automaticFallback?: boolean, prepareOnly?: boolean) => {
      const element = audio.current;
      if (!element || !id || !available) return;
      if (
        !automaticFallback &&
        (element.error || failedSources.current.length === sources.length)
      )
        failedSources.current = [];
      if (!element.paused && !element.ended) {
        element.pause();
        return;
      }
      const version = ++generation.current;
      async function prepareSource(element: HTMLAudioElement, id: number) {
        element.preload = restore.current?.trackId === id ? "metadata" : "none";
        setState((state) => ({
          ...state,
          loading: true,
          message: "",
        }));
        const preload = cached.current;
        cached.current = null;
        preparing.current?.abort();
        const controller = new AbortController();
        preparing.current = controller;
        const { result, blob } = await prepareRecording(
          id,
          sourceKey,
          failedSources.current,
          preload,
          controller.signal,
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
            startPosition: restoredPosition(restore.current, id),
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
        } else if (supportsTimeline(result.codec) && !prepareOnly) {
          nativeRetry.current = { id, url: result.url, version };
          timeline.current = new AudioTimeline(
            element,
            blob ?? result.url,
            retryNative,
          );
        } else {
          if (blob) {
            activeBlobUrl.current = URL.createObjectURL(blob);
            element.src = activeBlobUrl.current;
          } else element.src = result.url;
        }
      }
      try {
        if (
          !preparedSource.current ||
          !element.getAttribute("src") ||
          element.error
        ) {
          await prepareSource(element, id);
        }
        if (version !== generation.current) return;
        if (element.ended && timeline.current)
          element.currentTime = timeline.current.start;
        if (!prepareOnly) await element.play();
        if (version === generation.current)
          setState((state) => ({ ...state, message: "" }));
      } catch (error) {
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
        if (version === generation.current)
          setState((state) => ({ ...state, loading: false }));
      }
    },
    [id, available, sources, sourceKey, cached, retryNative],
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
      nativeRetry.current = {
        id: entry.id,
        url: entry.result.url,
        version: generation.current,
      };
      failedSources.current = [];
      setSource(description);
      played();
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
  }, [id, sources, sourceKey, invalidate]);
  useEffect(() => {
    if (!id || !available || restoreStarted.current) return;
    restoreStarted.current = true;
    if (restore.current?.trackId === id)
      void play(false, !restore.current.playing);
  }, [id, available, play]);
  useEffect(() => {
    if (autoplay !== lastAutoplay.current) {
      lastAutoplay.current = autoplay;
      if (audio.current?.paused || audio.current?.ended) void play();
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
        document.querySelector('[data-player-page="genre"]') ||
        (event.target instanceof Element &&
          event.target.closest(
            "input,textarea,select,[contenteditable],a,[role=combobox],[role=slider],[role=radio],[role=tab],[role=checkbox],[role=switch],button:not(.track-select):not([data-playback-toggle]):not([data-playback-shortcuts]),[role=button]",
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
    if (audio.current) {
      const stream = timeline.current;
      const ranges = audio.current.buffered;
      if (
        stream &&
        ranges.length &&
        (stream.start + time < ranges.start(0) ||
          stream.start + time > ranges.end(ranges.length - 1))
      ) {
        retryNative(time);
        return;
      }
      audio.current.currentTime = stream
        ? stream.start +
          (stream.duration ? Math.min(time, stream.duration) : time)
        : time;
    }
    sync();
  };
  const pause = () => {
    generation.current++;
    preparing.current?.abort();
    audio.current?.pause();
    setState((state) => ({ ...state, loading: false, playing: false }));
  };
  const syncVolume = () => {
    if (audio.current)
      setSound({ volume: audio.current.volume, muted: audio.current.muted });
  };
  const changeVolume = (volume: number) => {
    if (!audio.current) return;
    audio.current.volume = volume;
    audio.current.muted = false;
    syncVolume();
  };
  const toggleMute = () => {
    if (!audio.current) return;
    if (audio.current.volume === 0) {
      audio.current.volume = 1;
      audio.current.muted = false;
    } else audio.current.muted = !audio.current.muted;
    syncVolume();
  };
  const failed = () => {
    if (nativeRetry.current) {
      retryNative();
      return;
    }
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
  function advanceBuffered() {
    const entry = cached.current;
    if (
      !audio.current ||
      entry?.id !== next?.track_id ||
      !timeline.current?.advance(audio.current.currentTime, entry)
    )
      return false;
    cached.current = null;
    handoff.current = entry;
    return true;
  }
  return {
    advanceBuffered,
    played,
    previousPlayed,
    preparePrevious,
    audio,
    state,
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
const PlaybackContext = createContext<
  (PlaybackState & { previous?: () => void }) | null
>(null);
const PlayingProviderContext = createContext<PlaybackState["source"]>(null);
const RowPlaybackContext = createContext<{
  showCurrent: boolean;
  trackId: number | undefined;
  playing: boolean;
  loading: boolean;
  play: PlaybackState["play"];
} | null>(null);

function useTrackPlayback(track: Track, onPlay: (id: number) => void) {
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
    action: loading ? "Loading" : playing ? "Pause" : "Play",
    toggle: () => {
      if (playing || (current && playback.showCurrent)) void playback.play();
      else onPlay(track.track_id);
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
  onStarted,
  showCurrent = false,
  track,
  autoplay,
  onEnded,
  continuation,
  nextTrack,
  onPrevious,
  navigate,
  children,
}: {
  track: Track | null;
  autoplay: number;
  onStarted?: () => void;
  showCurrent?: boolean;
  onEnded?: () => void;
  continuation?: ReturnType<typeof usePlaybackActions>["continuation"];
  nextTrack?: Track;
  onPrevious?: (track: Track) => void;
  navigate?: (direction: -1 | 1) => void;
  children: ReactNode;
}) {
  const playback = usePlayback(track, autoplay, nextTrack);
  // If a slow page arrives after the track ended, advance once, provided
  // neither the listener nor a filter change superseded that request.
  const [waiting, setWaiting] = useState<string>();
  const cursor =
    continuation && `${continuation.scope}:${track?.track_id}:${autoplay}`;
  useEffect(() => {
    if (waiting) {
      if (waiting !== cursor || nextTrack || !continuation?.more) {
        setWaiting(undefined);
        if (waiting === cursor && nextTrack) onEnded?.();
        return;
      }
    }
    if (waiting || playback.state.playing) void continuation?.load?.(true);
  }, [
    waiting,
    cursor,
    nextTrack,
    continuation,
    playback.state.playing,
    onEnded,
  ]);
  const previous =
    playback.previousPlayed && onPrevious
      ? () => {
          playback.preparePrevious();
          onPrevious(playback.previousPlayed);
        }
      : undefined;
  useMediaSession({
    track,
    available: playback.available,
    ...playback.state,
    play: () => {
      if (playback.audio.current?.paused && !playback.state.loading)
        void playback.play();
    },
    pause: () => {
      setWaiting(undefined);
      playback.pause();
    },
    seek: playback.seek,
    previous,
    next: nextTrack && navigate ? () => navigate(1) : undefined,
  });
  const rowPlayback = useMemo(
    () => ({
      showCurrent,
      trackId: playback.trackId,
      playing: playback.state.playing,
      loading: playback.state.loading,
      play: playback.play,
    }),
    [
      showCurrent,
      playback.trackId,
      playback.state.playing,
      playback.state.loading,
      playback.play,
    ],
  );
  return (
    <PlaybackContext value={{ ...playback, previous }}>
      {/* oxlint-disable-next-line jsx-a11y/media-has-caption -- Provider music streams do not supply caption tracks. */}
      <audio
        ref={playback.audio}
        preload="none"
        onTimeUpdate={() => {
          if (onEnded && playback.advanceBuffered()) flushSync(onEnded);
          else playback.sync();
        }}
        onDurationChange={playback.sync}
        onLoadedMetadata={playback.loadedMetadata}
        onPlay={() => {
          setWaiting(undefined);
          onStarted?.();
          playback.played();
          playback.sync();
        }}
        onPause={playback.sync}
        onVolumeChange={playback.syncVolume}
        onEnded={() => {
          playback.sync();
          if (!nextTrack && continuation?.more) setWaiting(cursor);
          else flushSync(() => onEnded?.());
        }}
        onError={playback.failed}
      />
      <PlayingProviderContext value={playback.source}>
        <RowPlaybackContext value={rowPlayback}>{children}</RowPlaybackContext>
      </PlayingProviderContext>
    </PlaybackContext>
  );
}

const stamp = (value: number) =>
  `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;

function PlaybackSlider({
  label,
  value,
  max,
  step,
  disabled = false,
  formatValue,
  onValueChange,
}: {
  label: string;
  value: number;
  max: number;
  step: number;
  disabled?: boolean;
  formatValue: (value: number) => string;
  onValueChange: (value: number) => void;
}) {
  const [preview, setPreview] = useState<number | null>(null);
  return (
    <div className="playback-seek">
      <Slider
        className="playback-slider"
        aria-label={label}
        aria-valuetext={formatValue(value)}
        value={[value]}
        min={0}
        max={max}
        step={step}
        disabled={disabled}
        style={
          {
            "--seek-preview": `${(preview ?? 0) * 100}%`,
          } as React.CSSProperties
        }
        onPointerMove={(event) => {
          if (disabled || event.pointerType === "touch") return;
          const bar = event.currentTarget.getBoundingClientRect();
          setPreview(
            Math.max(0, Math.min(1, (event.clientX - bar.left) / bar.width)),
          );
        }}
        onPointerLeave={() => setPreview(null)}
        onPointerCancel={() => setPreview(null)}
        onValueChange={(values) => onValueChange(values[0])}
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
export function PlaybackControls({
  library,
  navigate,
}: {
  library: LibraryState;
  navigate: (direction: -1 | 1) => void;
}) {
  const playback = useContext(PlaybackContext);
  const { preview } = usePlayerLink(library.playbackTrack);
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
        · {library.playbackTrack?.title}
      </span>
      <Transport
        preview={preview}
        loading={state.loading}
        playing={state.playing}
        previous={playback.previous}
        play={playback.available ? () => void playback.play() : undefined}
        next={
          adjacentPlayableTrack(
            library.playbackTracks,
            library.playbackTrack?.track_id,
            1,
            library.playbackIncludesReviewed,
          )
            ? () => navigate(1)
            : undefined
        }
      />
      <div className="playback-progress flex items-center gap-3">
        <span className="elapsed text-xs tabular-nums text-muted-foreground">
          {state.duration > 0 ? stamp(state.time) : null}
        </span>
        <PlaybackSlider
          key={playback.trackId}
          label="Playback position"
          value={state.duration > 0 ? state.time : 0}
          max={state.duration || 1}
          step={0.1}
          disabled={!state.duration}
          formatValue={stamp}
          onValueChange={playback.seek}
        />
        <span className="duration text-xs tabular-nums text-muted-foreground">
          {state.duration > 0 ? stamp(state.duration) : null}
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
  const playback = useContext(PlaybackContext);
  return (
    library.playbackTrack && (
      <QueueList
        tracks={library.playbackTracks}
        current={library.playbackTrack}
        previous={playback?.previousPlayed}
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
  function adjacent(direction: -1 | 1) {
    return adjacentPlayableTrack(
      playbackTracks,
      playbackTrack?.track_id,
      direction,
      playbackIncludesReviewed,
    );
  }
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
  const nextTrack = adjacent(1);
  const nearEnd =
    !nextTrack ||
    !adjacentPlayableTrack(
      playbackTracks,
      nextTrack.track_id,
      1,
      playbackIncludesReviewed,
    );
  const more = library.hasMore && !library.error;
  const continuation = library.playbackScope
    ? {
        scope: library.playbackScope,
        more,
        load: nearEnd && more && !library.loading ? library.load : undefined,
      }
    : undefined;
  return {
    autoplay,
    nextTrack,
    continuation,
    selectPlaybackTrack,
    playInspected,
    navigatePlayback: (direction: -1 | 1) => {
      const track = adjacent(direction);
      if (track) selectPlaybackTrack(track);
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

type PlayerProps = {
  library: LibraryState;
  navigate: (direction: -1 | 1) => void;
};

function TransportControls({ library, navigate }: PlayerProps) {
  return library.playbackTrack && isPlayable(library.playbackTrack) ? (
    <PlaybackControls library={library} navigate={navigate} />
  ) : null;
}

export function MiniPlayback({
  library,
  navigate,
  onTrack,
  onDismiss,
}: PlayerProps & {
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
        <TransportControls library={library} navigate={navigate} />
      </MiniPlayer>
    )
  );
}

export function Player({
  library,
  navigate,
  desktop,
}: PlayerProps & {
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
      previous={playback?.previousPlayed}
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
      <TransportControls library={library} navigate={navigate} />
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
      <TrackTransition trackId={track.track_id}>
        <div className="player-identity">
          <PlayerProviderLink link={preferred} preview={preview} />
          <Cover track={track} className="player-cover" />
          <div ref={genreRef} id="playing" className="playing">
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
      </TrackTransition>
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
