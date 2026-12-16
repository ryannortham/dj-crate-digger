import type { ReactNode } from "react";
import { InspectorSection } from "@/components/inspector-section";
import { Accordion } from "@/components/ui/accordion";
import { Skeleton } from "@/components/ui/skeleton";

export function ProgressHeading({
  artwork,
  title,
  description,
}: {
  artwork: ReactNode;
  title: string;
  description?: string;
}) {
  return (
    <header className="detail-heading dig-run-heading">
      {artwork}
      <div className="detail-identity">
        <h2>{title}</h2>
        {description && (
          <p className="text-sm text-muted-foreground">{description}</p>
        )}
      </div>
    </header>
  );
}

export function ProgressCounts({
  label,
  hidden,
  items,
}: {
  label?: string;
  hidden?: boolean;
  items: { label: string; value: ReactNode; loading?: string }[];
}) {
  return (
    <dl className="dig-run-counts" aria-label={label} aria-hidden={hidden}>
      {items.map((item) => (
        <div
          key={item.label}
          className={items.length === 1 ? "col-span-2" : undefined}
        >
          <dt>
            {item.loading ? (
              <Skeleton aria-hidden="true" className="mx-auto my-1 h-3 w-10" />
            ) : (
              item.label
            )}
          </dt>
          <dd aria-busy={!!item.loading}>
            {item.loading ? (
              <Skeleton
                aria-label={item.loading}
                className="mx-auto h-8 w-12"
              />
            ) : (
              item.value
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Job totals may change while the user has a control inside the panel focused. */
export function ProgressSections({
  title,
  count,
  value,
  onValueChange,
  children,
  results,
  resultsFirst,
}: {
  title: string;
  count?: number;
  value: string[];
  onValueChange: (sections: string[]) => void;
  children: ReactNode;
  results?: ReactNode;
  resultsFirst?: boolean;
}) {
  return (
    <Accordion
      type="multiple"
      value={value}
      onValueChange={onValueChange}
      className="dig-completion-sections"
      data-mobile-panel="stack"
    >
      {resultsFirst && results}
      <InspectorSection title={title} count={count}>
        {children}
      </InspectorSection>
      {!resultsFirst && results}
    </Accordion>
  );
}
