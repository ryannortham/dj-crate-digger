import { LoaderCircle } from "lucide-react";
import { useRef } from "react";
import { useSwipe } from "@/hooks/use-swipe";
import type { useDigVisit } from "@/hooks/use-dig-visit";
import type { View } from "@/lib/types";
import type { LibraryState } from "./library";

const threshold = 88;

export function usePullRefresh(
  view: View | undefined,
  library: LibraryState,
  deck: ReturnType<typeof useDigVisit>["deck"],
) {
  const scope =
    view === "queue"
      ? `queue:${library.search}`
      : view === "dig"
        ? "dig"
        : undefined;
  const label = view === "dig" ? "Refreshing On Deck" : "Refreshing new tracks";
  function getRefresh() {
    if (view === "dig") return deck.current?.refresh;
    return library.loading || library.pending.size
      ? null
      : library.refreshQueue;
  }
  const indicator = useRef<HTMLDivElement>(null);
  const onTouchStart = useSwipe((main, target) => {
    const bar = indicator.current;
    if (
      !bar ||
      !main.contains(target) ||
      main.scrollTop > 0 ||
      !getRefresh() ||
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
          const refresh = getRefresh();
          if (!refresh) return settle();
          bar.dataset.refreshing = "true";
          settle();
          void refresh().finally(() => {
            delete bar.dataset.refreshing;
          });
        },
      },
    };
  }, scope);

  return {
    onTouchStart: scope !== undefined ? onTouchStart : undefined,
    indicator: scope !== undefined && (
      <div key={scope} ref={indicator} className="queue-refresh" role="status">
        <LoaderCircle aria-hidden="true" />
        <span className="sr-only">{label}</span>
      </div>
    ),
  };
}
