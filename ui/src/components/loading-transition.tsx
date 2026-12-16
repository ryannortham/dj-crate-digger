import { revealCards, useAppendedCards } from "./card-entrance";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * Crossfades a region when it transitions from a loading state to loaded
 * content using the shared `--motion-content` and `--ease-standard` tokens.
 * Initial renders that are already loaded skip animation so cached screens and
 * route transitions never double-fade.
 */
export function LoadingTransition({
  loading,
  fallback,
  children,
  className,
  inline = false,
  page = false,
  animateOnLoad = true,
  cardCount = 0,
  cardScope,
}: {
  loading: boolean;
  fallback: ReactNode;
  children: ReactNode;
  className?: string;
  inline?: boolean;
  /** The main content of a screen, before any data has arrived. */
  page?: boolean;
  /** Restored lists can skip the initial reveal and still animate later appends. */
  animateOnLoad?: boolean;
  cardCount?: number;
  cardScope?: string;
}) {
  const host = useRef<HTMLElement>(null);
  const content = useRef<HTMLElement>(null);
  useAppendedCards(content, cardCount, cardScope, loading);
  const wasLoading = useRef(loading);
  const firstLoad = useRef(loading);
  const snapshot = useRef<HTMLElement | null>(null);
  const active = useRef<{
    animations: Animation[];
    node: HTMLElement;
  } | null>(null);

  useLayoutEffect(() => {
    const element = content.current;
    const container = host.current;
    if (!element || !container) return;

    const cleanup = () => {
      if (!active.current) return;
      for (const animation of active.current.animations) animation.cancel();
      active.current.node.remove();
      active.current = null;
      delete container.dataset.loadingTransition;
    };

    if (loading) {
      cleanup();
      wasLoading.current = true;
      // Reserve the actual layout, even when the watermark replaces it.
      // Later filter changes and retries use the region fallback.
      const waiting = page && firstLoad.current;
      if (waiting) container.dataset.pageLoading = "";
      // A spinner should disappear as soon as rows or an empty state arrive.
      const keepFallback =
        !waiting && !element.querySelector("[data-list-loading]");
      snapshot.current = element.cloneNode(keepFallback) as HTMLElement;
      return () => {
        delete container.dataset.pageLoading;
      };
    }

    firstLoad.current = false;
    const outgoing = snapshot.current;
    const shouldAnimate = wasLoading.current && outgoing !== null;
    wasLoading.current = false;
    snapshot.current = null;

    if (
      !shouldAnimate ||
      !animateOnLoad ||
      typeof element.animate !== "function" ||
      window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches
    ) {
      cleanup();
      return;
    }

    cleanup();

    // Cards own the reveal. A second fade on their parent would dim the
    // entire list and restart the entrance when the snapshot disappears.
    if (revealCards(element)) return;

    const style = getComputedStyle(element);
    const rawDuration = style.getPropertyValue("--motion-content").trim();
    const duration =
      parseFloat(rawDuration) * (rawDuration.endsWith("ms") ? 1 : 1000);
    if (!Number.isFinite(duration) || duration <= 0) return;
    const easing = style.getPropertyValue("--ease-standard").trim() || "ease";

    const node = document.createElement(inline ? "span" : "div");
    node.className = "loading-transition-snapshot";
    node.inert = true;
    node.setAttribute("aria-hidden", "true");
    stripA11yAndIds(outgoing);
    node.append(outgoing);

    container.dataset.loadingTransition = "true";
    container.prepend(node);

    const fadeOut = node.animate([{ opacity: 1 }, { opacity: 0 }], {
      duration,
      easing,
      fill: "forwards",
    });
    fadeOut.id = "loading-crossfade-out";

    const fadeIn = element.animate([{ opacity: 0 }, { opacity: 1 }], {
      duration,
      easing,
    });
    fadeIn.id = "loading-crossfade-in";

    const current = { animations: [fadeOut, fadeIn], node };
    active.current = current;

    const finish = () => {
      if (active.current !== current) return;
      node.remove();
      active.current = null;
      delete container.dataset.loadingTransition;
    };
    void Promise.allSettled([fadeOut.finished, fadeIn.finished]).then(finish);
  }, [loading, inline, page, animateOnLoad]);

  useLayoutEffect(
    () => () => {
      if (!active.current) return;
      for (const animation of active.current.animations) animation.cancel();
      active.current.node.remove();
      active.current = null;
    },
    [],
  );

  const Tag = inline ? "span" : "div";
  return (
    <Tag
      ref={host as React.RefObject<HTMLDivElement & HTMLSpanElement>}
      className={cn(
        "loading-transition",
        inline && "loading-transition-inline",
        className,
      )}
    >
      <Tag
        ref={content as React.RefObject<HTMLDivElement & HTMLSpanElement>}
        className="loading-transition-content"
      >
        {loading ? fallback : children}
      </Tag>
    </Tag>
  );
}

function stripA11yAndIds(root: HTMLElement) {
  const attrs = [
    "id",
    "role",
    "aria-label",
    "aria-live",
    "aria-busy",
    "data-artwork-reveal",
  ];
  for (const attr of attrs) root.removeAttribute(attr);
  root
    .querySelectorAll(
      "[id],[role],[aria-label],[aria-live],[aria-busy],[data-artwork-reveal]",
    )
    .forEach((child) => {
      for (const attr of attrs) child.removeAttribute(attr);
    });
}
