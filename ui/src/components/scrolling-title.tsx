import { milliseconds } from "@/components/card-entrance";
import { useMedia } from "@/hooks/use-media";
import "./scrolling-title.css";

// Loop only visible labels, keeping each tap target fixed.
function scrollTitle(label: HTMLSpanElement | null) {
  if (!label || typeof label.animate !== "function") return;
  const viewport = label.parentElement!;
  let pan: Animation | undefined;
  const cancel = () => {
    pan?.cancel();
    delete label.dataset.repeat;
  };
  const resize = new ResizeObserver(() => {
    cancel();
    if (viewport.scrollWidth <= viewport.clientWidth) return;
    const delay =
      2 * milliseconds(getComputedStyle(label), "--motion-progress");
    if (!(delay > 0)) return;

    // The repeat starts exactly one label width (including the gap) away.
    label.dataset.repeat = label.textContent ?? "";
    pan = label.animate(
      { transform: ["translateX(0)", "translateX(-100%)"] },
      { delay, duration: label.offsetWidth * 32, iterations: Infinity },
    );
    pan.id = "title-scroll";
  });
  const visibility = new IntersectionObserver(
    ([entry]) => {
      if (entry.intersectionRatio >= 0.75) resize.observe(viewport);
      else {
        resize.disconnect();
        cancel();
      }
    },
    { threshold: 0.75 },
  );
  visibility.observe(viewport);
  return () => {
    visibility.disconnect();
    resize.disconnect();
    cancel();
  };
}

export function ScrollingTitle({ text }: { text: string }) {
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  return (
    <span className="scrolling-title block truncate">
      <span key={text} ref={reduced ? undefined : scrollTitle}>
        {text}
      </span>
    </span>
  );
}
