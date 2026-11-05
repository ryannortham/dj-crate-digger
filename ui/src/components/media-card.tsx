import type { HTMLAttributes, ReactNode } from "react";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

type Layout =
  "history" | "artist" | "deck" | "recommendation" | "collection" | "compact";
export type CardFact = { label: string; value?: ReactNode; className?: string };
type Content = { content: ReactNode; skeleton: ReactNode };

const layouts: Record<Layout, string> = {
  history: "dig-history-person dig-person-card",
  artist: "person-row person-affinity-card",
  deck: "dig-selector dig-person dig-person-card",
  recommendation:
    "profile-item-card profile-track profile-song-card profile-recommendation",
  collection:
    "profile-item-card profile-track profile-song-card profile-collection",
  compact: "song-card profile-recommendation",
};

function Facts({
  rows,
  className,
  loading,
}: {
  rows: readonly CardFact[];
  className: string;
  loading: boolean;
}) {
  return (
    <dl className={cn("media-card-facts", className)}>
      {rows.map(({ label, value, className }, index) => (
        <div key={`${label}-${index}`} className={className}>
          <dt>{label}:</dt>
          <dd>
            {loading ? (
              <Skeleton className="media-card-value-skeleton" />
            ) : (
              value
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function TrackIdentitySkeleton() {
  return (
    <div className="profile-track-select">
      <span className="profile-playback-artwork">
        <Skeleton className="media-card-cover-skeleton" />
        <span className="profile-playback-overlay">
          <Skeleton className="size-8" />
        </span>
      </span>
      <span className="media-card-title-skeleton">
        <strong>
          <Skeleton className="h-4 w-32 max-w-full" />
        </strong>
        <span>
          <Skeleton className="h-3 w-20 max-w-full" />
        </span>
      </span>
    </div>
  );
}

/**
 * Prescribed media-card layouts, shared by loaded and loading content.
 *
 * history: identity / facts / dig toggle; artist: identity / facts / trust controls.
 * deck: identity / sets and genres / dig toggle.
 * recommendation: track identity / dates / review controls.
 * collection: track identity / activity / metadata. compact: track identity / verdict.
 *
 * Keep placement, fades, typography and responsive rules in styles.css. Callers
 * supply TrackPlaybackButton + TrackTitle for track identity, or a person link;
 * forward the supplied className to artwork and action controls. className on
 * the card is for feature hooks, not layout overrides. Facts generate their own
 * loading values; supplementary content supplies a placeholder inside the same
 * region. Do not build separate card skeleton markup in feature screens.
 */
export function MediaCard({
  layout,
  loading = false,
  identity,
  artwork,
  facts = [],
  metadata = [],
  actions,
  supplementary,
  selection,
  footer,
  className,
  ...props
}: Omit<HTMLAttributes<HTMLElement>, "children"> & {
  layout: Layout;
  loading?: boolean;
  identity?: ReactNode;
  artwork?: (className: string) => ReactNode;
  facts?: readonly CardFact[];
  metadata?: readonly CardFact[];
  actions?: (className: string) => ReactNode;
  supplementary?: Content;
  selection?: ReactNode;
  footer?: ReactNode;
}) {
  const track = ["recommendation", "collection", "compact"].includes(layout);
  const imageClass =
    layout === "artist"
      ? "person-portrait person-card-image"
      : "dig-hero-image person-card-image";
  const image =
    !track &&
    (loading ? <Skeleton className={imageClass} /> : artwork?.(imageClass));
  const title = loading ? (
    track ? (
      <TrackIdentitySkeleton />
    ) : (
      <Skeleton className="h-5 w-32 max-w-full" />
    )
  ) : (
    identity
  );
  const controls = cardControls(layout, loading, actions);
  const extra = loading ? supplementary?.skeleton : supplementary?.content;
  const shared = {
    ...props,
    "aria-busy": loading || undefined,
    "aria-hidden": loading || undefined,
    "data-media-card": layout,
    className: cn(
      "media-card",
      loading && layout === "history"
        ? "dig-history-person-skeleton dig-person-card"
        : layouts[layout],
      className,
    ),
  };
  const content = (
    <CardRegions
      layout={layout}
      loading={loading}
      image={image}
      title={title}
      controls={controls}
      extra={extra}
      selection={selection}
      footer={footer}
      facts={facts}
      metadata={metadata}
    />
  );
  return layout === "compact" ? (
    <li {...shared}>{content}</li>
  ) : (
    <Card {...shared}>{content}</Card>
  );
}

function cardControls(
  layout: Layout,
  loading: boolean,
  actions?: (className: string) => ReactNode,
) {
  const actionCount =
    layout === "recommendation"
      ? 3
      : ["history", "artist", "deck"].includes(layout)
        ? 1
        : 0;
  const actionClass =
    layout === "artist"
      ? "person-add"
      : layout === "history"
        ? "dig-history-add"
        : "";
  return loading
    ? actionCount > 0 && (
        <div
          className={cn(
            "media-card-actions",
            actionClass && `${actionClass}-skeleton`,
            layout === "recommendation" && "review-actions",
          )}
        >
          {Array.from({ length: actionCount }, (_, index) => (
            <Skeleton key={index} className="size-9" />
          ))}
        </div>
      )
    : actions?.(actionClass);
}

function CardRegions({
  layout,
  loading,
  image,
  title,
  controls,
  extra,
  selection,
  footer,
  facts,
  metadata,
}: {
  layout: Layout;
  loading: boolean;
  image: ReactNode;
  title: ReactNode;
  controls: ReactNode;
  extra: ReactNode;
  selection: ReactNode;
  footer: ReactNode;
  facts: readonly CardFact[];
  metadata: readonly CardFact[];
}) {
  const factList = (className: string, rows = facts) => (
    <Facts rows={rows} loading={loading} className={className} />
  );
  let content: ReactNode;
  if (layout === "history") {
    content = (
      <div className="dig-history-summary">
        {image}
        <div className="dig-history-heading">
          <strong>{title}</strong>
          {!loading && selection}
        </div>
        <div className="dig-history-results">
          {factList("profile-metadata dig-history-metadata")}
        </div>
        {controls}
      </div>
    );
  } else if (layout === "artist") {
    content = (
      <>
        {image}
        {loading ? <div className="person-name">{title}</div> : title}
        {controls}
        <div className="person-identity">
          {factList("profile-metadata person-metadata")}
        </div>
        <div className="person-preference">{extra}</div>
      </>
    );
  } else if (layout === "deck") {
    content = (
      <>
        {image}
        <div className="dig-selector-heading">
          <strong>{title}</strong>
          <div className="review-actions media-card-actions">{controls}</div>
        </div>
        <div className="dig-selector-sets">{extra}</div>
      </>
    );
  } else if (layout === "compact") {
    content = (
      <>
        {title}
        {controls && <div className="dig-track-result">{controls}</div>}
        {!loading && footer}
      </>
    );
  } else {
    content = (
      <div className="profile-song-layout">
        {layout === "collection" ? (
          <div className="profile-collection-track">
            <div className="profile-collection-details">
              {title}
              {factList("profile-dates profile-collection-activity")}
            </div>
            {factList("profile-metadata profile-collection-metadata", metadata)}
          </div>
        ) : (
          <>
            {title}
            {factList("profile-dates profile-recommendation-dates")}
            {controls}
            {!loading && footer}
          </>
        )}
      </div>
    );
  }
  return content;
}
