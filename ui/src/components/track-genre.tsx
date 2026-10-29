import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent } from "@/components/ui/collapsible";
import type { Track } from "@/lib/types";

export function TrackGenre({ genre }: { genre: Track["primary_genre"] }) {
  return (
    <Collapsible open={!!genre} className="track-primary-genre">
      <CollapsibleContent className="overflow-hidden data-[state=open]:animate-collapsible-down data-[state=closed]:animate-collapsible-up">
        <div className="pt-2">
          {genre && (
            <Badge
              variant="secondary"
              className="max-w-full whitespace-normal break-words motion-safe:animate-in motion-safe:fade-in duration-(--motion-content) ease-(--ease-standard)"
            >
              {genre.label}
            </Badge>
          )}
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
