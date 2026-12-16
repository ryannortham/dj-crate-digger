import { useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";

export type PanelPreviewOptions = {
  total?: number;
  locationKey?: string;
  /** Zero keeps a bounded result list visible, e.g. the top ten after a dig. */
  previewRows?: number;
  expandAt?: number;
};

/** Measure the section itself so a resizable sidebar and a wide column can coexist.
 * Paged lists also use the limit to pause their scroll sentinel. */
export function usePanelPreview({
  total = 0,
  locationKey,
  previewRows = 3,
  expandAt = 480,
}: PanelPreviewOptions) {
  const panel = useRef<HTMLDivElement>(null);
  const [compact, setCompact] = useState(true);
  const [expanded, setExpanded] = useState(() =>
    locationKey ? (readLibraryLocation(locationKey).showAll ?? false) : false,
  );
  const canPreview = !expanded && previewRows > 0 && total > previewRows;
  useLayoutEffect(() => {
    const node = panel.current;
    if (!node || !canPreview) return;
    const measure = () => setCompact(node.offsetWidth < expandAt);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [canPreview, expandAt]);

  const limited = compact && canPreview;
  return {
    panel,
    limit: limited ? previewRows : undefined,
    button: limited && (
      <Button
        type="button"
        variant="ghost"
        className="min-h-11 w-full text-primary"
        onClick={() => {
          setExpanded(true);
          if (locationKey) saveLibraryLocation(locationKey, { showAll: true });
        }}
      >
        Show all {total}
      </Button>
    ),
  };
}
