import type { Appearance } from "@/lib/types";
import { useMobile } from "@/hooks/use-mobile";
import { dateLabel } from "@/lib/format";
import { ExternalLink } from "@/components/shared";

export function SetLink({ item }: { item: Appearance }) {
  const mobile = useMobile();
  return (
    <article className="appearance">
      <ExternalLink
        href={item.url}
        title={item.title}
        className="appearance-event text-sm"
      >
        {mobile && item.recorded_at ? (
          <>
            <span>
              {item.title.replace(/\s*\d{4}-\d{2}-\d{2}$/, "") || item.title}
            </span>
            <small className="block text-muted-foreground">
              {dateLabel(item.recorded_at)}
            </small>
          </>
        ) : (
          item.title
        )}
      </ExternalLink>
    </article>
  );
}
