import { revealCards } from "./card-entrance";
import { useCallback, useLayoutEffect, useRef, type ReactElement } from "react";
import { useTrackSteps } from "@/hooks/use-track-steps";
import { flickEasing } from "@/hooks/pull-motion";

export function PlayerTrackTransition({
  trackId,
  children,
}: {
  trackId: number;
  children: ReactElement;
}) {
  const { direction } = useTrackSteps();
  return (
    <TrackTransition trackId={trackId} direction={direction}>
      {children}
    </TrackTransition>
  );
}

type SleeveFrame = {
  offset: number;
  opacity: number;
  bounds: DOMRect;
  velocity: number;
  startTime?: CSSNumberish | null;
};

// The new title and genre can change the space available to the sleeve.
// Start from the size and centre the listener was holding.
function coverStart(cover: HTMLElement, x: number, frame?: SleeveFrame) {
  const horizontal = `translateX(${x}px)`;
  if (!frame?.offset || !frame.bounds.width) return horizontal;
  const held = frame.bounds;
  const target = cover.getBoundingClientRect();
  if (!target.width) return horizontal;
  const y = held.top - target.top + (held.height - target.height) / 2;
  return `${horizontal} translateY(${y}px) scale(${held.width / target.width})`;
}

function slideTiming(
  style: CSSStyleDeclaration,
  direction: number,
  frame?: SleeveFrame,
) {
  const { offset = 0, velocity = 0 } = frame ?? {};
  const options = trackTiming(
    style,
    "--motion-player",
    offset ? "--ease-sleeve" : "--ease-standard",
  );
  const flick = flickEasing(
    velocity,
    window.innerWidth + direction * offset,
    options.duration,
  );
  if (flick) options.easing = flick;
  const startTime =
    frame?.startTime ?? (flick ? document.timeline.currentTime : null);
  return { options, startTime };
}

// Read the finger position before changing tracks. Querying layout again
// halfway through replacing the heading forces the browser to lay it out twice.
function measureSleeve(
  cover: Element,
  title: Element,
  velocity: number,
): SleeveFrame {
  return {
    offset: new DOMMatrix(getComputedStyle(cover).transform).m41,
    bounds: cover.getBoundingClientRect(),
    opacity: Number(getComputedStyle(title).opacity),
    velocity,
  };
}

const releasedSleeves = new WeakMap<Element, SleeveFrame>();

// Keep the two titles in place and give the incoming one the rest of the
// slide. A drag has already done some (or all) of the outgoing fade.
function fadePlayerTitle(
  title: Element,
  entering: boolean,
  opacity: number,
  style: CSSStyleDeclaration,
  duration: number,
  startTime: CSSNumberish | null,
) {
  const content = trackTiming(style, "--motion-content", "--ease-fade");
  const exit = Math.min(content.duration, duration / 2) * opacity;
  const fade = title.animate(
    { opacity: entering ? [0, 1] : [opacity, 0] },
    {
      ...content,
      delay: entering ? exit : 0,
      duration: entering ? duration - exit : exit,
    },
  );
  fade.id = "track-crossfade";
  if (startTime != null) fade.startTime = startTime;
  return fade;
}

export function releaseSleeve(
  cover: Element,
  title: Element,
  velocity: number,
  interrupted: boolean,
  step: () => void,
) {
  const frame = measureSleeve(cover, title, velocity);
  releasedSleeves.set(cover, frame);
  // Interrupted slides already have both covers on separate layers.
  if (interrupted) {
    step();
    return () => releasedSleeves.delete(cover);
  }
  // Move the held sleeve and its neighbour together while React prepares
  // the incoming heading. Both slides then continue on this same clock.
  const direction = -Math.sign(frame.offset);
  const style = getComputedStyle(cover);
  const { options } = slideTiming(style, direction, frame);
  const slide = cover.animate(
    {
      transform: [
        `translateX(${frame.offset}px)`,
        `translateX(${-direction * window.innerWidth}px)`,
      ],
    },
    options,
  );
  slide.id = "cover-release";
  frame.startTime = document.timeline.currentTime;
  slide.startTime = frame.startTime;
  const fade = fadePlayerTitle(
    title,
    false,
    frame.opacity,
    style,
    options.duration,
    frame.startTime,
  );
  // Let the browser paint before the track update. A second touch or
  // navigation can cancel this release before the queued task runs.
  requestAnimationFrame(() => {
    setTimeout(() => {
      if (cover.isConnected && releasedSleeves.get(cover) === frame) step();
    }, 0);
  });
  return () => {
    slide.cancel();
    fade.cancel();
    releasedSleeves.delete(cover);
  };
}

// Move the sleeve independently of the metadata. Keep the live controls,
// backdrop and audio element outside the snapshot.
function slideTrack(
  current: HTMLElement,
  outgoing: HTMLElement,
  direction: number,
  style: CSSStyleDeclaration,
  frame?: SleeveFrame,
) {
  const { offset, opacity } = frame ?? { offset: 0, opacity: 1 };
  const { options, startTime } = slideTiming(style, direction, frame);
  const animations: Animation[] = [];
  for (const root of [current, outgoing]) {
    const entering = root === current;
    const covers = root.querySelectorAll<HTMLElement>(
      '[data-track-motion="sleeve"], [data-track-motion="cover"]',
    );
    const full = covers[0]?.dataset.trackMotion === "sleeve";
    for (const [index, cover] of covers.entries()) {
      const step =
        direction * (full ? window.innerWidth : cover.offsetWidth + 8);
      const start = offset + (entering ? step : -index * step);
      const end = entering ? 0 : -(index + 1) * step;
      const slide = cover.animate(
        [
          {
            transform: coverStart(cover, start, frame),
            opacity: entering && !full ? 0 : 1,
          },
          {
            transform: `translateX(${end}px)`,
            opacity: !entering && !full ? 0 : 1,
          },
        ],
        options,
      );
      slide.id = entering ? "cover-in" : "cover-out";
      // Continue on the release clock, including the time spent switching tracks.
      if (startTime != null) slide.startTime = startTime;
      animations.push(slide);
    }
    for (const text of root.querySelectorAll(
      '[data-track-motion="metadata"]',
    )) {
      if (full) {
        animations.push(
          fadePlayerTitle(
            text,
            entering,
            opacity,
            style,
            options.duration,
            startTime,
          ),
        );
        continue;
      }
      const hidden = {
        opacity: 0,
        transform: `translateX(${(entering ? 1 : -1) * direction * 14}px)`,
      };
      const shown = { opacity: 1, transform: "translateX(0px)" };
      const fade = text.animate(
        entering
          ? [hidden, { ...hidden, offset: 0.36 }, shown]
          : [shown, { ...hidden, offset: 0.44 }, hidden],
        options,
      );
      fade.id = "track-crossfade";
      animations.push(fade);
    }
  }
  return animations;
}

type ActiveTransition = {
  animation: Animation;
  direction?: 1 | -1;
  node: HTMLDivElement;
  cancel: () => void;
};

function retainPlayerFrame(
  interrupted: ActiveTransition,
  outgoing: { node: HTMLDivElement; sleeve?: SleeveFrame },
  direction: 1 | -1,
) {
  const frame = outgoing.sleeve;
  if (!frame) return;
  // A quick second skip can arrive before the first incoming title appears.
  // Continue fading the lettering still on screen, even on a reversal.
  if (frame.opacity === 0) {
    const selector = '[data-track-motion="metadata"]';
    const title = interrupted.node.querySelector(selector);
    const opacity = title && Number(getComputedStyle(title).opacity);
    if (title && opacity) {
      outgoing.node.querySelector(selector)?.replaceWith(title);
      frame.opacity = opacity;
    }
  }
  // Keep just the trailing neighbour until it clears the edge.
  if (interrupted.direction !== direction || frame.offset * direction <= 0)
    return;
  const trailing = interrupted.node.querySelector(
    '[data-track-motion="sleeve"]',
  );
  if (trailing) outgoing.node.querySelector(".playing-art")?.append(trailing);
}

type ChangeAnimation = (
  current: HTMLElement,
  outgoing: HTMLElement,
) => Animation[] | undefined;

export function TrackTransition({
  children,
  trackId,
  resetScroll = false,
  direction,
  animateChange,
}: {
  children: ReactElement;
  trackId: number | string;
  resetScroll?: boolean;
  direction?: 1 | -1;
  animateChange?: ChangeAnimation;
}) {
  const player = direction !== undefined;
  const host = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const scrollTop = useRef(0);
  const previous = useRef<{
    trackId: number | string;
    node: HTMLDivElement;
    sleeve?: SleeveFrame;
    top: number;
    left: number;
    width: number;
  } | null>(null);
  const active = useRef<ActiveTransition | null>(null);

  // Only snapshot a player's outgoing frame when React detaches it. Progress
  // updates should not repeatedly clone the cover, or miss a late image load.
  const playerFrame = useCallback(
    (element: HTMLDivElement | null) => {
      if (!element) return;
      content.current = element;
      return () => {
        if (host.current) previous.current = capturePlayer(element, trackId);
      };
    },
    [trackId],
  );

  useLayoutEffect(() => {
    if (!resetScroll) return;
    const viewport = host.current?.closest<HTMLElement>(
      '[data-slot="scroll-area-viewport"]',
    );
    if (!viewport) return;
    const rememberScroll = () => {
      scrollTop.current = viewport.scrollTop;
    };
    rememberScroll();
    viewport.addEventListener("scroll", rememberScroll, { passive: true });
    return () => viewport.removeEventListener("scroll", rememberScroll);
  }, [resetScroll]);

  useLayoutEffect(() => {
    const element = content.current;
    if (!element || !host.current) return;
    const viewport = resetScroll
      ? host.current.closest<HTMLElement>('[data-slot="scroll-area-viewport"]')
      : null;
    const overlay = viewport?.closest<HTMLElement>('[data-slot="scroll-area"]');
    const outgoing = previous.current;
    previous.current = player ? null : captureTrack(element, viewport, trackId);
    if (!outgoing || outgoing.trackId === trackId) return;

    const interrupted = active.current;
    const node = document.createElement("div");
    node.className = "track-transition-snapshot";
    if (interrupted && direction)
      retainPlayerFrame(interrupted, outgoing, direction);
    if (interrupted && !player) {
      // Freeze the visible blend when another selection interrupts the fade.
      node.append(interrupted.node);
      outgoing.node.style.opacity = getComputedStyle(element).opacity;
      outgoing.node.style.position = "relative";
      outgoing.node.style.zIndex = "1";
    }
    if (overlay && viewport) {
      // Keep the outgoing view outside the scroller so a shorter incoming track
      // cannot clamp its scroll position or move its artwork during the fade.
      outgoing.node.style.position = "absolute";
      outgoing.node.style.top = `${outgoing.top - scrollTop.current}px`;
      outgoing.node.style.left = `${outgoing.left}px`;
      outgoing.node.style.width = `${outgoing.width}px`;
      viewport.scrollTop = 0;
      scrollTop.current = 0;
    }
    outgoing.node
      .querySelectorAll("[data-list-loading]")
      .forEach((loader) => loader.remove());
    node.append(outgoing.node);
    interrupted?.cancel();
    if (player && interrupted) interrupted.node.remove();
    active.current = null;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
      node.remove();
      element.style.removeProperty("min-height");
      return;
    }
    if (viewport) element.style.minHeight = `${viewport.clientHeight}px`;

    node.inert = true;
    node.setAttribute("aria-hidden", "true");
    node
      .querySelectorAll("[id]")
      .forEach((child) => child.removeAttribute("id"));
    node
      .querySelectorAll("[data-artwork-reveal]")
      .forEach((child) => child.removeAttribute("data-artwork-reveal"));
    (overlay ?? host.current).prepend(node);
    const animations = animateTrack(
      element,
      node,
      direction,
      outgoing.sleeve,
      animateChange,
    );
    const animation = animations[0];
    const cancel = () => animations.forEach((item) => item.cancel());
    active.current = { animation, node, cancel, direction };
    const finish = () => {
      if (active.current?.animation !== animation) return;
      cancel();
      node.remove();
      element.style.removeProperty("min-height");
      active.current = null;
    };
    void animation.finished.then(finish, finish);
  }, [children, trackId, resetScroll, direction, player, animateChange]);

  useLayoutEffect(
    () => () => {
      active.current?.cancel();
      active.current?.node.remove();
    },
    [],
  );

  return (
    <div
      ref={host}
      className="track-transition"
      data-player-transition={player || undefined}
    >
      <div
        key={player ? trackId : undefined}
        ref={player ? playerFrame : content}
        className="track-transition-content"
      >
        {children}
      </div>
    </div>
  );
}

function trackTiming(
  style: CSSStyleDeclaration,
  token: "--motion-player" | "--motion-content",
  easing = "--ease-standard",
) {
  const duration = style.getPropertyValue(token).trim();
  return {
    duration: parseFloat(duration) * (duration.endsWith("ms") ? 1 : 1000),
    easing: style.getPropertyValue(easing).trim(),
    fill: "both",
  } satisfies KeyframeAnimationOptions;
}

function animateTrack(
  element: HTMLElement,
  outgoing: HTMLElement,
  direction?: 1 | -1,
  sleeve?: SleeveFrame,
  animateChange?: ChangeAnimation,
) {
  const custom = animateChange?.(element, outgoing);
  if (custom) return custom;
  const style = getComputedStyle(element);
  if (direction) {
    if (sleeve) outgoing.dataset.slideDirection = String(direction);
    const animations = slideTrack(element, outgoing, direction, style, sleeve);
    if (animations.length) return animations;
  }
  const fade = element.animate(
    [{ opacity: 0 }, { opacity: 1 }],
    trackTiming(style, "--motion-content"),
  );
  fade.id = "track-crossfade";
  revealCards(element);
  return [fade];
}

function capturePlayer(element: HTMLDivElement, trackId: number | string) {
  const cover = element.querySelector('[data-track-motion="sleeve"]');
  const title = element.querySelector('[data-track-motion="metadata"]');
  if (!cover || !title) return captureTrack(element, null, trackId);

  const sleeve = releasedSleeves.get(cover) ?? measureSleeve(cover, title, 0);
  releasedSleeves.delete(cover);
  // The heading will be detached by the next layout effect. Reuse its
  // decoded image while it slides out: a cloned img can paint blank.
  return { trackId, node: element, sleeve, top: 0, left: 0, width: 0 };
}

function captureTrack(
  element: HTMLDivElement,
  viewport: HTMLElement | null,
  trackId: number | string,
) {
  const node = element.cloneNode(true) as HTMLDivElement;
  if (!viewport) return { trackId, node, top: 0, left: 0, width: 0 };
  const rect = element.getBoundingClientRect();
  const viewportRect = viewport.getBoundingClientRect();
  return {
    trackId,
    node,
    top: rect.top - viewportRect.top + viewport.scrollTop,
    left: rect.left - viewportRect.left,
    width: rect.width,
  };
}
