import { useLayoutEffect, useRef, type RefObject } from "react";

// Only real list items participate. Headings, sentinels and pagination
// indicators share the same containers and must keep their positions.
const cards = [
  ".track-row",
  ".activity-day > [data-slot=trace] > :is(.activity-row, .activity-artwork)",
  ".saved-progress .run-trace > [data-slot=trace] > [data-slot=trace-collapsible]",
  ".saved-progress .run-stage-activity > li",
  ".checked-sets li, .fact-section li, .credit-line",
  ".editable-list-groups > .editable-list-group, .editable-list-rows > .editable-list-item",
  ".connection-section > .connection-section:not(:has(#mcp-connection-heading))",
  ".discovery-group[data-setting]",
  ".people-grid > .media-card",
  ".dig-history-list > .media-card",
  ".dig-selectors > .media-card",
  ".profile-rows > :is(.media-card, .phone-song, .profile-item-card)",
  ".dig-recommendations > .dig-track",
  ".related-track-cards > .related-track",
].join(", ");

function milliseconds(style: CSSStyleDeclaration, token: string) {
  const value = style.getPropertyValue(token).trim();
  return parseFloat(value) * (value.endsWith("ms") ? 1 : 1000);
}

function listCards(root: HTMLElement) {
  return Array.from(root.querySelectorAll<HTMLElement>(cards)).filter(
    (card) => !card.closest('[aria-hidden="true"], [hidden]'),
  );
}

/** Run a single entrance per batch, without changing layout or scroll offsets. */
export function revealCards(root: HTMLElement, batch = listCards(root)) {
  if (
    !batch.length ||
    typeof root.animate !== "function" ||
    window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches
  )
    return false;

  const style = getComputedStyle(root);
  const duration = milliseconds(style, "--motion-card");
  const step = milliseconds(style, "--motion-card-step");
  const easing = style.getPropertyValue("--ease-standard").trim() || "ease";
  if (!(duration > 0) || !Number.isFinite(step)) return false;

  batch.forEach((card, index) => {
    const animation = card.animate(
      [
        { opacity: 0, transform: "translateY(8px)" },
        { opacity: 1, transform: "translateY(0)" },
      ],
      { duration, easing, delay: Math.min(index, 6) * step, fill: "backwards" },
    );
    animation.id = "card-entrance";
  });
  return true;
}

/** A live update can insert a card above the old tail. Keep existing rows still. */
export function useAppendedCards(
  content: RefObject<HTMLElement | null>,
  count: number,
  scope: string | undefined,
  loading: boolean,
) {
  const previous = useRef({
    count,
    scope,
    loading,
    nodes: new WeakSet<HTMLElement>(),
  });
  useLayoutEffect(() => {
    const root = content.current;
    if (!root) return;
    const before = previous.current;
    const current = !loading && count ? listCards(root) : [];
    previous.current = { count, scope, loading, nodes: new WeakSet(current) };
    if (
      !loading &&
      !before.loading &&
      before.scope === scope &&
      count > before.count
    )
      revealCards(
        root,
        current.filter((card) => !before.nodes.has(card)),
      );
  }, [content, count, scope, loading]);
}
