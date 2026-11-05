import { useEffect, type RefObject } from "react";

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
    rootMargin = "0px 0px 400px 0px",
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
    disconnectOnIntersect?: boolean;
  },
) {
  useEffect(() => {
    const element = sentinel.current;
    if (!enabled || !hasNextPage || isFetching || isError || !element) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          if (disconnectOnIntersect) observer.disconnect();
          void onLoad();
        }
      },
      {
        root: (rootRef ? rootRef.current : element)?.closest("main"),
        rootMargin,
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
    rootMargin,
    disconnectOnIntersect,
    scope,
  ]);
}
