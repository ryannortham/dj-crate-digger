import { revealCards } from "./card-entrance";
import { useCallback, useLayoutEffect, useRef, type ReactElement } from "react";
import { useTrackSteps } from "@/hooks/use-track-steps";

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

// Move the sleeve independently of the metadata. Keep the live controls,
// backdrop and audio element outside the snapshot.
function slideTrack(
  current: HTMLElement,
  outgoing: HTMLElement,
  direction: number,
  style: CSSStyleDeclaration,
) {
  const options = trackTiming(style, "--motion-player");
  const drag = parseFloat(style.getPropertyValue("--cover-drag")) || 0;
  const opacity = parseFloat(
    style.getPropertyValue("--track-drag-opacity") || "1",
  );
  const animations: Animation[] = [];
  for (const root of [current, outgoing]) {
    const entering = root === current;
    const cover = root.querySelector<HTMLElement>(
      '[data-track-motion="sleeve"], [data-track-motion="cover"]',
    );
    const full = cover?.dataset.trackMotion === "sleeve";
    if (cover) {
      const distance = full ? window.innerWidth : cover.offsetWidth + 8;
      const start = entering ? direction * distance + drag : drag;
      const end = entering ? 0 : -direction * distance;
      const slide = cover.animate(
        [
          {
            transform: `translateX(${start}px)`,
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
      animations.push(slide);
    }
    for (const text of root.querySelectorAll(
      '[data-track-motion="metadata"]',
    )) {
      if (full) {
        // Clear the old lettering before fading the new title into the same space.
        const timing = trackTiming(style, "--motion-content");
        const exit = (timing.duration / 2) * opacity;
        const fade = text.animate(
          { opacity: entering ? [0, 1] : [opacity, 0] },
          entering ? { ...timing, delay: exit } : { ...timing, duration: exit },
        );
        fade.id = "track-crossfade";
        animations.push(fade);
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

export function TrackTransition({
  children,
  trackId,
  resetScroll = false,
  direction,
}: {
  children: ReactElement;
  trackId: number | string;
  resetScroll?: boolean;
  direction?: 1 | -1;
}) {
  const player = direction !== undefined;
  const host = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const scrollTop = useRef(0);
  const previous = useRef<{
    trackId: number | string;
    node: HTMLDivElement;
    top: number;
    left: number;
    width: number;
  } | null>(null);
  const active = useRef<{
    animation: Animation;
    node: HTMLDivElement;
    cancel: () => void;
  } | null>(null);

  // Only snapshot a player's outgoing frame when React detaches it. Progress
  // updates should not repeatedly clone the cover, or miss a late image load.
  const playerFrame = useCallback(
    (element: HTMLDivElement | null) => {
      if (!element) return;
      content.current = element;
      return () => {
        if (host.current)
          previous.current = captureTrack(element, null, trackId);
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
    const animations = animateTrack(element, node, direction);
    const animation = animations[0];
    const cancel = () => animations.forEach((item) => item.cancel());
    active.current = { animation, node, cancel };
    const finish = () => {
      if (active.current?.animation !== animation) return;
      cancel();
      node.remove();
      element.style.removeProperty("min-height");
      active.current = null;
    };
    void animation.finished.then(finish, finish);
  }, [children, trackId, resetScroll, direction, player]);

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
) {
  const duration = style.getPropertyValue(token).trim();
  return {
    duration: parseFloat(duration) * (duration.endsWith("ms") ? 1 : 1000),
    easing: style.getPropertyValue("--ease-standard").trim(),
    fill: "both",
  } satisfies KeyframeAnimationOptions;
}

function animateTrack(
  element: HTMLElement,
  outgoing: HTMLElement,
  direction?: 1 | -1,
) {
  const style = getComputedStyle(element);
  if (direction) {
    const animations = slideTrack(element, outgoing, direction, style);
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
