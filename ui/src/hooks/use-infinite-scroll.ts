import { useEffect, useState, type RefObject } from "react";

const scrollRoot = "main, [data-infinite-scroll-root]";

/** Observe a list's sentinel while its next page is safe to request. */
export function useInfiniteScroll(
  sentinel: RefObject<HTMLElement | null>,
  {
    enabled = true,
    hasNextPage,
    isFetching = false,
    isError = false,
    onLoad,
    rootRef,
    rootMargin = "0px 0px 1200px 0px",
    waitForScroll = false,
    disconnectOnIntersect = true,
    scope,
  }: {
    enabled?: boolean;
    hasNextPage: boolean | undefined;
    isFetching?: boolean;
    isError?: boolean;
    scope?: string;
    onLoad: () => unknown;
    rootRef?: RefObject<HTMLElement | null>;
    rootMargin?: string;
    waitForScroll?: boolean;
    disconnectOnIntersect?: boolean;
  },
) {
  const [scrolledScope, setScrolledScope] = useState<string | null>(null);
  const currentScope = scope ?? "";
  const scrolled = scrolledScope === currentScope;

  useEffect(() => {
    if (!enabled || !hasNextPage || !waitForScroll || scrolled) return;
    const element = sentinel.current;
    const root = (rootRef ? rootRef.current : element)?.closest(scrollRoot);
    if (!root || root.scrollTop > 0) return;
    const onScroll = () => {
      if (root.scrollTop > 0) setScrolledScope(currentScope);
    };
    root.addEventListener("scroll", onScroll, { passive: true });
    return () => root.removeEventListener("scroll", onScroll);
  }, [
    sentinel,
    rootRef,
    enabled,
    hasNextPage,
    waitForScroll,
    scrolled,
    currentScope,
  ]);

  useEffect(() => {
    const element = sentinel.current;
    if (!enabled || !hasNextPage || isFetching || isError || !element) return;
    const root = (rootRef ? rootRef.current : element)?.closest(scrollRoot);
    const activeMargin =
      waitForScroll && !scrolled && (root?.scrollTop ?? 0) === 0
        ? "0px"
        : rootMargin;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          if (disconnectOnIntersect) observer.disconnect();
          void onLoad();
        }
      },
      {
        root,
        rootMargin: activeMargin,
      },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [
    sentinel,
    enabled,
    hasNextPage,
    isFetching,
    isError,
    onLoad,
    rootRef,
    waitForScroll,
    scrolled,
    rootMargin,
    disconnectOnIntersect,
    scope,
  ]);
}
