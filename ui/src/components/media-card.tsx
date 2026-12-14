import { isValidElement, type HTMLAttributes, type ReactNode } from "react";
import { Slot } from "radix-ui";
import { ArtistGenreTags } from "@/components/artist-genre-tags";
import { Portrait } from "@/components/artwork";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { Person } from "@/lib/types";
import { cn } from "@/lib/utils";
import "./portrait-card.css";

type Layout =
  | "history"
  | "artist"
  | "deck"
  | "portrait"
  | "cover"
  | "recommendation"
  | "collection"
  | "compact";
export type CardFact = { label: string; value?: ReactNode; className?: string };
type Content = { content: ReactNode; skeleton: ReactNode };

const layouts: Record<Layout, string> = {
  history: "dig-history-person dig-person-card",
  artist: "person-row person-affinity-card",
  deck: "dig-selector dig-person dig-person-card",
  portrait: "portrait-card rounded-lg",
  cover: "cover-card rounded-lg",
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

function CardPortrait({
  layout,
  person,
  loading,
}: {
  layout: Layout;
  person?: Person;
  loading: boolean;
}) {
  const className = cn(
    "person-card-image",
    layout === "artist" && "person-portrait",
    (layout === "deck" || layout === "history") && "dig-hero-image",
  );
  if (loading) return <Skeleton className={className} />;
  return person && <Portrait person={person} className={className} />;
}

function PortraitCardRow({
  loading,
  image,
  title,
  summary,
  controls,
  genres,
  selection,
}: {
  loading: boolean;
  image: ReactNode;
  title: ReactNode;
  summary: ReactNode;
  controls: ReactNode;
  genres?: string[];
  selection?: ReactNode;
}) {
  return (
    <div className="portrait-card-row">
      <div className="portrait-card-identity">
        {image}
        {!loading && (
          <Slot.Root className="portrait-card-name">
            {isValidElement(title) ? title : <span>{title}</span>}
          </Slot.Root>
        )}
      </div>
      <div className="portrait-card-details">
        <div className="portrait-card-tools">
          {loading ? (
            <Skeleton className="portrait-card-summary h-4 w-24" />
          ) : (
            <span className="portrait-card-summary">{summary}</span>
          )}
          {controls}
        </div>
        {loading ? (
          <div className="person-genre-overflow gap-1">
            <Skeleton className="h-6 w-20 rounded-full" />
            <Skeleton className="h-6 w-16 rounded-full" />
          </div>
        ) : genres?.length ? (
          <ArtistGenreTags genres={genres} expandable />
        ) : null}
      </div>
      {!loading && selection && (
        <Slot.Root className="portrait-card-select">{selection}</Slot.Root>
      )}
    </div>
  );
}

/**
 * Prescribed media-card layouts, shared by loaded and loading content.
 *
 * history: identity / facts / dig toggle; artist: identity / facts / trust controls.
 * deck: identity / sets and genres / dig toggle.
 * portrait: compact artist photo and name / summary and actions / single genre row.
 * cover: square playback artwork / identity and summary / actions, then optional footer.
 * recommendation: track identity / dates / review controls.
 * collection: track identity / activity / metadata. compact: track identity / verdict.
 *
 * Callers supply TrackPlaybackButton + TrackTitle for track identity, or a person
 * with an optional interactive name. Forward the supplied action className to the
 * primary action. Reserve className on the card for feature hooks. Facts generate
 * loading values; supplementary content supplies a placeholder inside the same
 * region. Do not build separate card skeleton markup in feature screens.
 */
export function MediaCard({
  layout,
  as = "div",
  artwork,
  loading = false,
  identity,
  person,
  summary,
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
  as?: "div" | "button";
  artwork?: ReactNode;
  disabled?: boolean;
  loading?: boolean;
  identity?: ReactNode;
  person?: Person;
  summary?: ReactNode;
  facts?: readonly CardFact[];
  metadata?: readonly CardFact[];
  actions?: (className: string) => ReactNode;
  supplementary?: Content;
  selection?: ReactNode;
  footer?: ReactNode;
}) {
  const { image, title } = mediaIdentity(layout, loading, person, identity);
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
  if (layout === "cover") {
    return (
      <CoverCard
        {...shared}
        as={as}
        loading={loading}
        identity={identity}
        artwork={artwork}
        summary={summary}
        footer={footer}
        controls={controls}
      />
    );
  }
  if (layout === "portrait") {
    return (
      <Card {...shared}>
        <PortraitCardRow
          loading={loading}
          image={image}
          title={title}
          summary={summary}
          controls={controls}
          genres={person?.genre_tags}
          selection={selection}
        />
        {!loading && footer}
      </Card>
    );
  }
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

function mediaIdentity(
  layout: Layout,
  loading: boolean,
  person?: Person,
  identity?: ReactNode,
) {
  const track = ["recommendation", "collection", "compact"].includes(layout);
  const image = !track && (
    <CardPortrait layout={layout} person={person} loading={loading} />
  );
  const title = loading ? (
    track ? (
      <TrackIdentitySkeleton />
    ) : (
      <Skeleton className="h-5 w-32 max-w-full" />
    )
  ) : (
    (identity ?? person?.name)
  );
  return { image, title };
}

function CoverCard({
  as,
  loading,
  artwork,
  identity,
  summary,
  controls,
  footer,
  ...shared
}: HTMLAttributes<HTMLElement> & {
  as: "button" | "div";
  loading: boolean;
  artwork?: ReactNode;
  identity?: ReactNode;
  summary?: ReactNode;
  controls?: ReactNode;
  footer?: ReactNode;
}) {
  const Root = as === "button" && !loading ? "button" : Card;
  const Region = as === "button" ? "span" : "div";
  return (
    <Root {...shared} {...(Root === "button" && { type: "button" as const })}>
      <Region className="cover-card-artwork">
        {loading ? <Skeleton className="size-full" /> : artwork}
      </Region>
      <Region className="cover-card-copy">
        {loading ? <Skeleton className="h-4 w-3/4" /> : identity}
        {loading ? (
          <Skeleton className="h-3 w-1/2" />
        ) : (
          summary && <Region className="cover-card-summary">{summary}</Region>
        )}
      </Region>
      {controls}
      {!loading && footer && <div className="cover-card-footer">{footer}</div>}
    </Root>
  );
}

function cardControls(
  layout: Layout,
  loading: boolean,
  actions?: (className: string) => ReactNode,
) {
  if (layout === "cover") return !loading && actions?.("cover-card-action");
  if (layout === "portrait") {
    const tile = "portrait-card-action";
    return loading ? <Skeleton className={tile} /> : actions?.(tile);
  }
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
