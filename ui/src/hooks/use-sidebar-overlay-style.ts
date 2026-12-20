import * as React from "react";
import { mobileQuery } from "./use-mobile";

function above(element?: DOMRect) {
  return element?.height
    ? {
        bottom: `calc(${window.innerHeight - element.top}px + var(--sidebar-inset))`,
      }
    : undefined;
}

export function useSidebarOverlayStyle() {
  const [style, setStyle] = React.useState<React.CSSProperties>();
  React.useEffect(() => {
    if (typeof ResizeObserver === "undefined") return;
    let sidebar: HTMLElement | null = null;
    let frame = 0;
    const update = () => {
      if (window.matchMedia?.(mobileQuery).matches) {
        const player = document
          .querySelector<HTMLElement>(".mobile-mini")
          ?.closest("footer");
        const navigation = (
          player ?? document.querySelector<HTMLElement>(".sidebar")
        )?.getBoundingClientRect();
        setStyle(above(navigation));
        return;
      }
      const next = document.querySelector<HTMLElement>("aside#inspector");
      if (next !== sidebar) {
        if (sidebar) resize.unobserve(sidebar);
        sidebar = next;
        if (sidebar) resize.observe(sidebar);
      }
      const bounds = sidebar?.getBoundingClientRect();
      if (
        !bounds ||
        bounds.width < 100 ||
        !bounds.height ||
        sidebar?.classList.contains("collapsed") ||
        window.innerWidth < 640
      ) {
        const player = document
          .querySelector('.player-slot[data-open="true"] footer.player')
          ?.getBoundingClientRect();
        setStyle(above(player));
        return;
      }
      setStyle({
        width: `calc(${bounds.width}px - var(--sidebar-inset) * 2)`,
        right: `calc(${window.innerWidth - bounds.right}px + var(--sidebar-inset))`,
        bottom: `calc(${window.innerHeight - bounds.bottom}px + var(--sidebar-inset))`,
        left: "auto",
        maxWidth: "none",
        margin: 0,
      });
    };
    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    };
    const resize = new ResizeObserver(schedule);
    const mutations = new MutationObserver(schedule);
    const root = document.getElementById("root");
    if (root) {
      resize.observe(root);
      mutations.observe(root, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: ["class"],
      });
    }
    window.addEventListener("resize", schedule);
    update();
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      mutations.disconnect();
      window.removeEventListener("resize", schedule);
    };
  }, []);
  return style;
}
