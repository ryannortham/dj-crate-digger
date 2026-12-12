import { useEffect, useRef } from "react";
import { useMedia } from "./use-media";

/** Follow deliberate scrolling in the page, never a sheet, search list or restored position. */
export function usePhoneNavigation(view: string, person?: number) {
  const phone = useMedia("(max-width: 600px)");
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const shell = body.current;
    if (!shell || !phone) return;
    let previousTop = shell.querySelector("main")?.scrollTop ?? 0;
    let anchor = previousTop;
    let hidden = false;
    let lastInput = -Infinity;
    function show() {
      hidden = false;
      shell?.removeAttribute("data-tabs-hidden");
    }
    function start(event: Event) {
      const page =
        event.target instanceof Element && event.target.closest("main");
      if (!page || !shell?.contains(page)) return;
      const now = performance.now();
      // Chromium can apply a wheel delta before delivering the passive listener.
      if (now - lastInput > 350) anchor = previousTop;
      lastInput = now;
    }
    function scroll(event: Event) {
      const page = event.target;
      if (!(page instanceof HTMLElement) || page.tagName !== "MAIN") return;
      const top = Math.max(0, page.scrollTop);
      previousTop = top;
      if (top === 0) show();
      if (performance.now() - lastInput > 750) return;
      if (hidden) {
        anchor = Math.max(anchor, top);
        if (anchor - top >= 12) {
          show();
          anchor = top;
        }
      } else {
        anchor = Math.min(anchor, top);
        // Leave short pages alone and avoid moving the last row under the finger.
        if (
          top - anchor >= 32 &&
          page.scrollHeight - page.clientHeight - top > 72
        ) {
          hidden = true;
          shell?.setAttribute("data-tabs-hidden", "");
          anchor = top;
        }
      }
    }
    const options = { passive: true, capture: true };
    const tabs = shell.querySelector(".sidebar");
    shell.addEventListener("wheel", start, options);
    shell.addEventListener("touchmove", start, options);
    shell.addEventListener("scroll", scroll, options);
    tabs?.addEventListener("focusin", show);
    return () => {
      show();
      shell.removeEventListener("wheel", start, true);
      shell.removeEventListener("touchmove", start, true);
      shell.removeEventListener("scroll", scroll, true);
      tabs?.removeEventListener("focusin", show);
    };
  }, [phone, view, person]);
  return body;
}
