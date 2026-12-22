import {
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import { useTheme } from "next-themes";
import {
  meshGradientFragmentShader,
  ShaderMount,
  type MeshGradientUniforms,
} from "@paper-design/shaders";
import { PlayerPaletteContext } from "./player-colours";
import { useMedia } from "@/hooks/use-media";
import type { Track } from "@/lib/types";
import { blendPalette, coverPalette, preset, rgb } from "./player-palette";
import { followMidrange } from "./player-twist";

const uniforms = {
  u_colors: preset,
  u_colorsCount: preset.length,
  u_swirl: 0.1,
  u_distortion: 0.8,
  u_grainMixer: 0,
  u_grainOverlay: 0,
  u_fit: 1,
  // Anchor the square mesh to the sleeve end of the player. Centring it
  // leaves the strongest colour behind the sleeve and transport fade.
  u_originX: 0,
  u_originY: 0,
  u_scale: 1,
  u_rotation: 0,
  u_offsetX: 0,
  u_offsetY: 0,
  u_worldWidth: 0,
  u_worldHeight: 0,
} satisfies MeshGradientUniforms;

// Smoothstep gives the speed and palette a flat tangent at both ends.
// The caller keeps the last displayed value so interruptions can reverse in place.
function ease(
  layer: HTMLElement,
  token: string,
  reduced: boolean,
  draw: (progress: number) => void,
) {
  const raw = getComputedStyle(layer).getPropertyValue(token).trim();
  const duration = parseFloat(raw) * (raw.endsWith("ms") ? 1 : 1000);
  if (reduced || !(duration > 0)) {
    draw(1);
    return;
  }
  const start = performance.now();
  let frame = requestAnimationFrame(tick);
  function tick(now: number) {
    const t = Math.min(1, Math.max(0, (now - start) / duration));
    draw(t * t * (3 - 2 * t));
    if (t < 1) frame = requestAnimationFrame(tick);
  }
  return () => cancelAnimationFrame(frame);
}

function positionFade(layer: HTMLElement) {
  const sheet = layer.parentElement!;
  const title = sheet.querySelector("#playing");
  const viewport = sheet.querySelector('[data-slot="scroll-area-viewport"]');
  if (!title || !viewport) return;
  const measure = () => {
    const bounds = layer.getBoundingClientRect();
    const top = title.getBoundingClientRect().top - bounds.top;
    layer.style.setProperty(
      "--fade-top",
      `${Math.max(0, top - Math.min(36, bounds.width * 0.09))}px`,
    );
  };
  const observer = new ResizeObserver(measure);
  observer.observe(layer);
  observer.observe(title);
  observer.observe(title.parentElement!);
  viewport.addEventListener("scroll", measure);
  measure();
  return () => {
    observer.disconnect();
    viewport.removeEventListener("scroll", measure);
  };
}

// Resume at the last animation time after releasing the GPU resources.
const frames = new WeakMap<HTMLAudioElement, number>();

function gradient([mid, shadow, highlight, accent]: typeof preset) {
  const stops = [accent, mid, shadow, highlight].map(rgb);
  return `linear-gradient(152deg,${stops.join(",")})`;
}

// A preview can be cancelled without ever needing a renderer or audio capture.
function useBackdropReady() {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    // React starts the browser transition after rendering, during commit.
    let cancelled = false;
    const resume = () => {
      if (!cancelled) setReady(true);
    };
    // A tap commits the destination. Render its artwork during the page fade
    // so a flat gradient doesn't flash up before the animated mesh.
    const transition = document.activeViewTransition;
    const wait = transition?.types.has("player")
      ? undefined
      : transition?.finished;
    void Promise.resolve(wait).then(resume, resume);
    return () => {
      cancelled = true;
    };
  }, []);
  return ready;
}

export default function PlayerMesh({
  track,
  compact = false,
  playing,
  audio,
}: {
  track: Track;
  compact?: boolean;
  playing: boolean;
  audio: RefObject<HTMLAudioElement | null>;
}) {
  const layer = useRef<HTMLDivElement>(null);
  const mesh = useRef<ShaderMount | null>(null);
  const ready = useBackdropReady();
  const motion = useRef({ speed: 0, swirl: uniforms.u_swirl });
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  const dark = useTheme().resolvedTheme !== "light";
  const palette = useContext(PlayerPaletteContext);
  const colours = useRef(palette?.mesh ?? coverPalette(null, dark).mesh);

  useLayoutEffect(() => positionFade(layer.current!), [track.track_id]);
  useEffect(() => {
    if (!ready) return;
    const host = layer.current!;
    const element = audio.current;
    try {
      mesh.current = new ShaderMount(
        host,
        meshGradientFragmentShader,
        {
          ...uniforms,
          // Cover the wide bar with the centre of the mesh. Contain would
          // confine most of the motion to the square behind the artwork.
          ...(compact && { u_fit: 2, u_originY: 0.5 }),
          u_colors: colours.current,
        },
        {},
        0,
        element ? frames.get(element) : 0,
        1,
        // This soft, grain-free mesh scales up behind the full-resolution artwork.
        128_000,
      );
    } catch {
      // Leave the CSS gradient in place on devices without WebGL 2.
      host.replaceChildren();
      return;
    }
    const shader = mesh.current;
    const dispose = () => {
      if (mesh.current !== shader) return;
      if (element) frames.set(element, shader.getCurrentFrame());
      shader.canvasElement.removeEventListener("webglcontextlost", dispose);
      shader.dispose();
      mesh.current = null;
    };
    shader.canvasElement.addEventListener("webglcontextlost", dispose);
    return dispose;
  }, [audio, compact, ready]);

  useEffect(() => {
    const shader = mesh.current;
    if (!ready || !shader) return;
    const active = playing && !reduced;
    const targetSpeed = active ? 1 : 0;
    const state = motion.current;
    const { speed, swirl } = state;
    let targetSwirl = uniforms.u_swirl;
    let progress = 0;
    const applyTwist = () => {
      state.swirl = swirl + (targetSwirl - swirl) * progress;
      mesh.current?.setUniforms({ u_swirl: state.swirl });
    };
    const stop =
      active && audio.current
        ? followMidrange(audio.current, (value) => {
            targetSwirl = value;
            applyTwist();
          })
        : undefined;
    const cancel = ease(layer.current!, "--motion-progress", reduced, (t) => {
      progress = t;
      state.speed = speed + (targetSpeed - speed) * t;
      mesh.current?.setSpeed(state.speed);
      applyTwist();
    });
    return () => {
      stop?.();
      cancel?.();
    };
  }, [audio, playing, ready, reduced, track.track_id]);

  useLayoutEffect(() => {
    const host = layer.current!;
    if (!palette) {
      // While the first sleeve loads, use the same theme-aware palette as a missing cover.
      host.style.backgroundImage = gradient(colours.current);
      return;
    }
    const { mesh: target, control } = palette;
    // Share the target once per cover. CSS handles the controls' transition
    // without invalidating the whole sheet on each mesh frame.
    const [mid, shadow] = target;
    const sheet = host.parentElement!;
    sheet.style.setProperty("--sleeve-primary", rgb(dark ? mid : shadow));
    sheet.style.setProperty("--sleeve-accent", rgb(control));
    const from = colours.current;
    host.style.backgroundImage = gradient(
      !ready || mesh.current ? target : from,
    );
    if (!ready || from === target) {
      colours.current = target;
      return;
    }
    return ease(host, "--motion-palette", reduced, (t) => {
      colours.current = t === 1 ? target : blendPalette(from, target, t);
      if (mesh.current) mesh.current.setUniforms({ u_colors: colours.current });
      else host.style.backgroundImage = gradient(colours.current);
    });
  }, [palette, dark, ready, reduced]);

  return <div ref={layer} aria-hidden="true" className="player-backdrop" />;
}
