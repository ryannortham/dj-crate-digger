import { useEffect, useRef } from "react";
import { flushSync } from "react-dom";
import type { PanelImperativeHandle } from "react-resizable-panels";

export function usePanelMotion() {
  const group = useRef<HTMLDivElement>(null);
  const generation = useRef(0);
  const stop = () => {
    generation.current++;
    const element = group.current;
    if (!element) return;
    delete element.dataset.panelMotion;
    delete element.dataset.panelCollapsing;
    element.style.removeProperty("--panel-content-width");
    element.style.removeProperty("--stationary-panel-width");
  };
  useEffect(
    () => () => {
      generation.current++;
    },
    [],
  );

  const toggle = (
    panel: PanelImperativeHandle | null,
    stationaryPanel?: PanelImperativeHandle | null,
  ) => {
    if (!panel) return;
    const element = group.current;
    const expanding = panel.isCollapsed();
    const animate =
      element && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    const expandedWidth = () => {
      // Pixels follow the animation; the public percentage is the target layout.
      // Separators do not contribute to the panels' available space.
      const availableWidth = Array.from(element?.children ?? [])
        .filter((child) => child.hasAttribute("data-panel"))
        .reduce(
          (width, child) => width + child.getBoundingClientRect().width,
          0,
        );
      return (panel.getSize().asPercentage / 100) * availableWidth;
    };
    const version = ++generation.current;
    if (animate) {
      if (stationaryPanel)
        element.style.setProperty(
          "--stationary-panel-width",
          `${stationaryPanel.getSize().inPixels}px`,
        );
      element.dataset.panelMotion = "true";
      element.dataset.panelCollapsing = String(!expanding);
      if (!expanding)
        element.style.setProperty(
          "--panel-content-width",
          `${expandedWidth()}px`,
        );
      // Establish the current geometry before committing the library's target.
      element.getBoundingClientRect();
    }
    flushSync(() => {
      if (expanding) panel.expand();
      else panel.collapse();
    });
    if (animate) {
      if (expanding) {
        element.style.setProperty(
          "--panel-content-width",
          `${expandedWidth()}px`,
        );
      }
      const animations = element
        .getAnimations({ subtree: true })
        .filter(
          (animation) =>
            animation instanceof CSSTransition &&
            animation.transitionProperty === "flex-grow",
        );
      if (!animations.length) {
        stop();
        return;
      }
      // Follow the actual CSS transition, including interruption and reduced motion.
      // Durations and easing live exclusively in the shared CSS tokens.
      void Promise.allSettled(
        animations.map((animation) => animation.finished),
      ).then(() => {
        if (generation.current === version) stop();
      });
    } else stop();
  };

  return { group, toggle, stop };
}
