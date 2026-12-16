import { useRef, type ReactNode, type RefObject } from "react";
import type { Appearance, Track } from "@/lib/types";
import { dateLabel } from "@/lib/format";
import { EmptyState } from "@/components/empty-state";
import { InspectorSection } from "@/components/inspector-section";
import { ExternalLink, ListLoading } from "@/components/shared";
import { useAppendedCards } from "@/components/card-entrance";
import {
  usePanelPreview,
  type PanelPreviewOptions,
} from "@/components/row-preview";
import "./sets-panel.css";

type Signals = NonNullable<Track["facts"]>["signals"];

function signalSummary(signals: Signals = []) {
  return signals
    .filter((signal) => signal.value != null)
    .map(({ source, name, label, value }) => {
      const provider =
        name === "plays" ? source : label.match(/^(.+) plays$/i)?.[1];
      if (!provider) return `${value} ${label}`;
      const display =
        provider === "1001tracklists" ? "1001Tracklists" : provider;
      return `${value} ${value === 1 ? "play" : "plays"} on ${display}`;
    })
    .join(" · ");
}

function SetRow({ item }: { item: Appearance }) {
  const title = item.title.trim();
  const date = item.recorded_at?.slice(0, 10);
  const name =
    date && title.endsWith(` ${date}`)
      ? title.slice(0, -date.length).trimEnd()
      : title;
  return (
    <li>
      <ExternalLink
        href={item.url}
        aria-label={item.title}
        aria-description={date && name === title ? dateLabel(date) : undefined}
        className="appearance-event"
      >
        <span>{name}</span>
        {date && <time dateTime={date}>{dateLabel(date)}</time>}
      </ExternalLink>
    </li>
  );
}

function SetRows({
  items,
  emptyMessage,
}: {
  items?: Appearance[];
  emptyMessage: string;
}) {
  if (!items?.length)
    return (
      <EmptyState compact>
        <p>{emptyMessage}</p>
      </EmptyState>
    );
  return (
    <ul className="set-list">
      {items.map((item, index) => (
        <SetRow key={`${item.url ?? item.title}-${index}`} item={item} />
      ))}
    </ul>
  );
}

type SetsPanelProps = PanelPreviewOptions & {
  /** Keep the surrounding accordion's saved key independent of its visible label. */
  value: string;
  className?: string;
  items?: Appearance[] | null;
  signals?: Signals;
  loading?: boolean;
  emptyMessage?: string;
  scrollRef?: RefObject<HTMLDivElement | null>;
  footer?: (preview: boolean) => ReactNode;
};

export function SetsPanel({
  value,
  className = "",
  items,
  total = items?.length,
  signals,
  loading = false,
  emptyMessage = "No sets yet.",
  previewRows,
  expandAt,
  locationKey,
  scrollRef,
  footer,
}: SetsPanelProps) {
  const preview = usePanelPreview({
    total: items?.length ? total : undefined,
    locationKey,
    previewRows,
    expandAt,
  });
  const visible = items?.slice(0, preview.limit);
  const localScroll = useRef<HTMLDivElement>(null);
  const scroll = scrollRef ?? localScroll;
  useAppendedCards(scroll, visible?.length ?? 0, locationKey, loading);
  return (
    <InspectorSection
      ref={preview.panel}
      value={value}
      title="Sets"
      count={loading ? undefined : total}
      subtitle={signalSummary(signals)}
      className={`sets-panel ${className}`}
    >
      {loading ? (
        <ListLoading label="Loading sets" />
      ) : (
        <div
          ref={scroll}
          className="sets-scroll"
          role="region"
          aria-label="Sets"
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- The bounded profile column is independently scrollable.
          tabIndex={scrollRef && total ? 0 : undefined}
        >
          <SetRows items={visible} emptyMessage={emptyMessage} />
          {preview.button}
          {footer?.(!!preview.limit)}
        </div>
      )}
    </InspectorSection>
  );
}
