import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Volume, Volume1, Volume2, VolumeX } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { Transport } from "@/components/transport";
import { useTrackSteps } from "@/hooks/use-track-steps";
import type { PlaybackState } from "./playback";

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

export function VolumeControl({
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

export function PlaybackTransport({
  playback,
  title,
  preview,
  nowPlaying,
  trailing,
}: {
  playback: PlaybackState;
  title?: string;
  preview: boolean;
  nowPlaying?: boolean;
  trailing?: ReactNode;
}) {
  const steps = useTrackSteps();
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
        · {title}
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
