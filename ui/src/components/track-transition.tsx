import { revealCards } from "./card-entrance";
import { useLayoutEffect, useRef, type ReactElement } from "react";

export function TrackTransition({
  children,
  trackId,
  resetScroll = false,
}: {
  children: ReactElement;
  trackId: number | string;
  resetScroll?: boolean;
}) {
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
  const active = useRef<{ animation: Animation; node: HTMLDivElement } | null>(
    null,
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
    previous.current = captureTrack(element, viewport, trackId);
    if (!outgoing || outgoing.trackId === trackId) return;

    const interrupted = active.current;
    const opacity = getComputedStyle(element).opacity;
    const node = document.createElement("div");
    node.className = "track-transition-snapshot";
    if (interrupted) {
      // Freeze the visible blend when another selection interrupts the fade.
      node.append(interrupted.node);
      outgoing.node.style.opacity = opacity;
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
    interrupted?.animation.cancel();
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
    const style = getComputedStyle(element);
    const duration = style.getPropertyValue("--motion-content").trim();
    const animation = element.animate([{ opacity: 0 }, { opacity: 1 }], {
      duration: parseFloat(duration) * (duration.endsWith("ms") ? 1 : 1000),
      easing: style.getPropertyValue("--ease-standard").trim(),
    });
    animation.id = "track-crossfade";
    revealCards(element);
    active.current = { animation, node };
    const finish = () => {
      if (active.current?.animation !== animation) return;
      node.remove();
      element.style.removeProperty("min-height");
      active.current = null;
    };
    void animation.finished.then(finish, finish);
  }, [children, trackId, resetScroll]);

  useLayoutEffect(
    () => () => {
      active.current?.animation.cancel();
      active.current?.node.remove();
    },
    [],
  );

  return (
    <div ref={host} className="track-transition">
      <div ref={content} className="track-transition-content">
        {children}
      </div>
    </div>
  );
}

function captureTrack(
  element: HTMLDivElement,
  viewport: HTMLElement | null,
  trackId: number | string,
) {
  const rect = element.getBoundingClientRect();
  const viewportRect = viewport?.getBoundingClientRect();
  return {
    trackId,
    node: element.cloneNode(true) as HTMLDivElement,
    top:
      rect.top - (viewportRect?.top ?? rect.top) + (viewport?.scrollTop ?? 0),
    left: rect.left - (viewportRect?.left ?? rect.left),
    width: rect.width,
  };
}
