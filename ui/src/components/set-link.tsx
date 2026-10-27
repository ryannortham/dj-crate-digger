import type { Appearance } from "@/lib/types";
import { ExternalLink } from "@/components/shared";

export function SetLink({ item }: { item: Appearance }) {
  return (
    <article className="appearance">
      <ExternalLink
        href={item.url}
        title={item.title}
        className="appearance-event text-sm"
      >
        {item.title}
      </ExternalLink>
    </article>
  );
}
