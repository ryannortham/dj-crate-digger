import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  readLibraryLocation,
  saveLibraryLocation,
} from "@/lib/library-location";

/** Paged lists also use the limit to pause their scroll sentinel. */
export function useRowPreview(
  total = 0,
  compact: boolean,
  locationKey?: string,
  previewSize = 3,
) {
  const [expanded, setExpanded] = useState(() =>
    locationKey ? (readLibraryLocation(locationKey).showAll ?? false) : false,
  );
  const limited =
    compact && !expanded && previewSize > 0 && total > previewSize;
  return {
    limit: limited ? previewSize : undefined,
    button: limited && (
      <Button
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
