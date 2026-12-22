import { useCallback } from "react";

/** Share a natural minimum height across parallel card lists without clipping content. */
export function useAlignedMediaCards() {
  return useCallback((container: HTMLDivElement | null) => {
    if (!container) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      if (
        getComputedStyle(container).display !== "grid" ||
        container.querySelectorAll(".profile-rows:has(.profile-song-layout)")
          .length < 2
      ) {
        container.style.removeProperty("--profile-track-height");
        return;
      }
      // Measure intrinsic content before stretching both columns, so resizing can shrink them too.
      container.style.removeProperty("--profile-track-height");
      const heights = Array.from(
        container.querySelectorAll<HTMLElement>(".profile-song-layout"),
        (layout) => {
          if (!layout.getClientRects().length) return 0;
          const style = getComputedStyle(layout.parentElement!);
          return (
            layout.getBoundingClientRect().height +
            parseFloat(style.paddingTop) +
            parseFloat(style.paddingBottom)
          );
        },
      );
      const height = `${Math.ceil(Math.max(0, ...heights))}px`;
      if (
        container.style.getPropertyValue("--profile-track-height") !== height
      ) {
        container.style.setProperty("--profile-track-height", height);
      }
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    const resize = new ResizeObserver(schedule);
    const observe = () => {
      resize.disconnect();
      resize.observe(container);
      container
        .querySelectorAll(".profile-song-layout, .media-card-facts")
        .forEach((layout) => resize.observe(layout));
      schedule();
    };
    const mutation = new MutationObserver(observe);
    mutation.observe(container, { childList: true, subtree: true });
    observe();
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      mutation.disconnect();
      container.style.removeProperty("--profile-track-height");
    };
  }, []);
}
