import { useLayoutEffect, useRef, type ReactElement } from "react";

export function TrackTransition({
  children,
  trackId,
}: {
  children: ReactElement;
  trackId: number | string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const previous = useRef<{
    trackId: number | string;
    node: HTMLDivElement;
  } | null>(null);
  const active = useRef<{ animation: Animation; node: HTMLDivElement } | null>(
    null,
  );

  useLayoutEffect(() => {
    const element = content.current;
    if (!element || !host.current) return;
    const outgoing = previous.current;
    previous.current = {
      trackId,
      node: element.cloneNode(true) as HTMLDivElement,
    };
    if (!outgoing || outgoing.trackId === trackId) return;

    active.current?.animation.cancel();
    active.current?.node.remove();
    active.current = null;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    // Keep an opaque, inert visual copy beneath the incoming content. Fading
    // both layers together dims the panel halfway through and looks like a flash.
    const node = outgoing.node;
    node.classList.add("track-transition-snapshot");
    node.inert = true;
    node.setAttribute("aria-hidden", "true");
    node
      .querySelectorAll("[id]")
      .forEach((child) => child.removeAttribute("id"));
    host.current.prepend(node);
    const style = getComputedStyle(element);
    const duration = style.getPropertyValue("--motion-content").trim();
    const animation = element.animate([{ opacity: 0 }, { opacity: 1 }], {
      duration: parseFloat(duration) * (duration.endsWith("ms") ? 1 : 1000),
      easing: style.getPropertyValue("--ease-standard").trim(),
    });
    animation.id = "track-crossfade";
    active.current = { animation, node };
    const finish = () => {
      node.remove();
      if (active.current?.animation === animation) active.current = null;
    };
    void animation.finished.then(finish, finish);
  }, [children, trackId]);

  useLayoutEffect(
    () => () => {
      active.current?.animation.cancel();
      active.current?.node.remove();
    },
    [],
  );

  return (
    <div ref={host} className="track-transition">
      <div ref={content} className="track-transition-content">
        {children}
      </div>
    </div>
  );
}
