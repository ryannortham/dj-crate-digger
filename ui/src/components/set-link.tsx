import type { Appearance } from "@/lib/types";
import { dateLabel } from "@/lib/format";
import { ExternalLink } from "@/components/shared";

export function SetLink({ item }: { item: Appearance }) {
  return (
    <article className="appearance space-y-2">
      <ExternalLink href={item.url} className="appearance-event block text-sm">
        {item.title}
      </ExternalLink>
      {item.recorded_at && (
        <p className="flex flex-wrap gap-1 text-xs text-muted-foreground">
          <span>Played:</span>
          <time className="text-foreground" dateTime={item.recorded_at}>
            {dateLabel(item.recorded_at)}
          </time>
        </p>
      )}
    </article>
  );
}
