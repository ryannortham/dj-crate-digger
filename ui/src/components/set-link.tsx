import { ArrowUpRight } from "lucide-react";
import type { Appearance } from "@/lib/types";
import { useMobile } from "@/hooks/use-mobile";
import { dateLabel, safeUrl } from "@/lib/format";
import { ExternalLink } from "@/components/shared";
import { MobileRowContent } from "@/components/mobile-list-row";

function titleWithoutDate(item: Appearance) {
  const title = item.title.trim();
  const date = item.recorded_at?.slice(0, 10);
  return date && title.endsWith(` ${date}`)
    ? title.slice(0, -date.length).trimEnd()
    : title;
}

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
            <span>{titleWithoutDate(item)}</span>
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

function setParts(item: Appearance) {
  const title = titleWithoutDate(item);
  // Some providers shorten event names. Never replace an unmatched source title.
  const suffix = item.event && ` @ ${item.event}`;
  const selector =
    suffix && title.endsWith(suffix)
      ? title.slice(0, -suffix.length)
      : title.split(" @ ", 1)[0];
  if (!selector || selector === title) {
    // Only split a dash title when the source confirms the curator.
    const name = item.curator_people?.find((person) =>
      title.startsWith(person.name + " - "),
    )?.name;
    return name
      ? { item, selector: name, event: title.slice(name.length + 3) }
      : { item, event: title };
  }
  const [event, ...location] = title.slice(selector.length + 3).split(", ");
  const country = location.length > 1 ? location.pop() : undefined;
  return { item, selector, event, venue: location.join(", "), country };
}

// Tour stops share an event, consecutive nights often share a venue.
// Compare only adjacent sets so the source's chronology stays intact.
function setRows(items: Appearance[]) {
  return items
    .map(setParts)
    .map(({ item, selector, event, venue, country }, index, sets) => {
      // A two-part event can be "Festival, Country". Keep both parts together.
      const neighbours = [sets[index - 1], sets[index + 1]].filter(
        (set) => selector && set?.selector === selector && set.country,
      );
      const subtitle = [
        item.recorded_at && dateLabel(item.recorded_at),
        country,
      ]
        .filter(Boolean)
        .join(" · ");
      const row = { item, selector, subtitle };
      if (!country || !venue || !neighbours.length) {
        return {
          ...row,
          heading: undefined,
          title: [event, venue].filter(Boolean).join(", "),
        };
      }
      return neighbours.some(
        (set) => set.venue === venue && set.event !== event,
      )
        ? { ...row, heading: venue, title: event }
        : { ...row, heading: event, title: venue };
    });
}

export function MobileSetList({ items }: { items: Appearance[] }) {
  const sets = setRows(items);
  return (
    <ul data-mobile-rows>
      {sets.map(({ item, selector, heading, title, subtitle }, index) => {
        const previous = sets[index - 1];
        const continuing = selector && previous?.selector === selector;
        return (
          <li key={index}>
            {selector && !continuing && (
              <h4 className="set-selector">{selector}</h4>
            )}
            {heading && (!continuing || previous.heading !== heading) && (
              <h5 className="set-event">{heading}</h5>
            )}
            <ExternalLink
              href={item.url}
              aria-label={item.title}
              className="set-row"
            >
              <MobileRowContent
                subtitle={subtitle}
                trailing={
                  safeUrl(item.url) && (
                    <ArrowUpRight
                      className="size-4 text-primary"
                      aria-hidden="true"
                    />
                  )
                }
              >
                {title}
              </MobileRowContent>
            </ExternalLink>
          </li>
        );
      })}
    </ul>
  );
}
