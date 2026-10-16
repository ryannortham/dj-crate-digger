// Delivery and visibility are separate observations; neither establishes listening.
export function createOutcomeObserver({ send, document, Observer }) {
  let presentation = null;
  const nodes = new Map();
  const sent = new Set();
  const pending = new Set();
  async function record(id) {
    if (!presentation || document.visibilityState !== "visible") return;
    const key = `${presentation}:${id}`;
    if (sent.has(key) || pending.has(key)) return;
    pending.add(key);
    try {
      await send(presentation, [id]);
      sent.add(key);
    } catch {
      // A repeat visibility observation can retry; the server deduplicates saved receipts.
    } finally {
      pending.delete(key);
    }
  }
  const observer = new Observer((entries) => {
    for (const entry of entries) {
      const item = nodes.get(entry.target);
      if (!item) continue;
      item.visible = entry.isIntersecting && entry.intersectionRatio >= 0.5;
      if (item.visible) void record(item.id);
    }
  }, { threshold: 0.5 });
  document.addEventListener("visibilitychange", () => {
    for (const item of nodes.values()) if (item.visible) void record(item.id);
  });
  return {
    start(id) {
      observer.disconnect();
      nodes.clear();
      presentation = id || null;
    },
    observe(node, id) {
      if (!presentation) return;
      nodes.set(node, { id, visible: false });
      observer.observe(node);
    },
  };
}
