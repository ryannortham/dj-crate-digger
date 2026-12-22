import { LoaderCircle } from "lucide-react";
import { useRef } from "react";
import { useSwipe } from "@/hooks/use-swipe";
import type { LibraryState } from "./library";

const threshold = 88;

export function useQueueRefresh(enabled: boolean, library: LibraryState) {
  const indicator = useRef<HTMLDivElement>(null);
  const scope = enabled ? library.search : undefined;
  const onTouchStart = useSwipe((main, target) => {
    const bar = indicator.current;
    if (
      !bar ||
      !main.contains(target) ||
      main.scrollTop > 0 ||
      library.loading ||
      library.pending.size ||
      bar.dataset.refreshing
    )
      return;

    const settle = () => {
      bar.removeAttribute("data-pulling");
      bar.style.removeProperty("--pull-progress");
    };

    return {
      threshold,
      drag(_, distance) {
        const progress = Math.max(0, distance / threshold);
        // Add resistance after the release point, even on a very long pull.
        const pull = progress <= 1 ? progress : 1 + 0.5 * (1 - 1 / progress);
        bar.dataset.pulling = "";
        bar.style.setProperty("--pull-progress", String(pull));
      },
      reset() {
        if (bar.hasAttribute("data-pulling")) settle();
      },
      directions: {
        down() {
          bar.dataset.refreshing = "true";
          settle();
          void library.refreshQueue().finally(() => {
            delete bar.dataset.refreshing;
          });
        },
      },
    };
  }, scope);

  return {
    onTouchStart: enabled ? onTouchStart : undefined,
    indicator: enabled && (
      <div key={scope} ref={indicator} className="queue-refresh" role="status">
        <LoaderCircle aria-hidden="true" />
        <span className="sr-only">Refreshing new tracks</span>
      </div>
    ),
  };
}
