import { ChevronRight } from "lucide-react";
import { providerLabel } from "@/lib/providers";
import { Skeleton } from "@/components/ui/skeleton";
import type { ComponentProps, CSSProperties, ReactNode } from "react";
import type { Track } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Hint } from "@/components/ui/tooltip";
import { Cover, Portrait } from "@/components/artwork";
import { ReviewIcon } from "@/components/feedback-actions";
import { MediaCard } from "@/components/media-card";
import { MobilePanel } from "@/components/screen";
import { MobileListRow } from "@/components/mobile-list-row";
import { TrackIdentity, TrackTitle } from "@/components/track-title";
import { TrackGenreLabel } from "@/components/track-genre";
import { ProviderIcon } from "@/components/provider-icon";
import { ExternalLink } from "@/components/shared";
import {
  isPlayable,
  primaryProviderLink,
  TrackPlaybackButton,
} from "@/features/playback";

type LibraryTrackRowProps = {
  track: Track;
  index: number;
  selected: boolean;
  onSelect: () => void;
  mobile?: boolean;
  footer?: ReactNode;
  showVerdict?: boolean;
  onPlay: (id: number) => void;
  onPerson: (id: number) => void;
  actions: ReactNode;
  secondary: ReactNode;
  providerControl?: ReactNode;
  enterDelay?: number;
};

function enterDelayStyle(enterDelay?: number): CSSProperties | undefined {
  return enterDelay
    ? ({ "--item-enter-delay": `${enterDelay}ms` } as CSSProperties)
    : undefined;
}

function MobileTrackCard({
  track,
  index,
  selected,
  onSelect,
  footer,
  showVerdict = true,
  onPlay,
  actions,
  enterDelay,
}: LibraryTrackRowProps) {
  const verdict = showVerdict && track.verdict;
  return (
    <MediaCard
      layout="cover"
      className={selected ? "track-row selected" : "track-row"}
      style={enterDelayStyle(enterDelay)}
      data-outcome-track-id={track.track_id}
      data-selected={!!footer || undefined}
      artwork={
        <>
          <Cover track={track} className="row-cover" />
          {isPlayable(track) && (
            <TrackPlaybackButton
              track={track}
              position={index + 1}
              onPlay={onPlay}
            />
          )}
        </>
      }
      identity={
        <Button
          variant="ghost"
          className="track-select"
          data-track-id={track.track_id}
          aria-current={selected}
          aria-label={`Track details: ${track.title}`}
          onClick={onSelect}
        >
          <TrackTitle track={track} />
          {!actions && (
            <span className="row-details">
              {verdict && (
                <span
                  role="img"
                  aria-label={
                    { up: "Liked", down: "Disliked", dismiss: "Passed" }[
                      verdict
                    ]
                  }
                  className="text-primary"
                >
                  <ReviewIcon verdict={verdict} />
                </span>
              )}
              <ChevronRight aria-hidden />
            </span>
          )}
        </Button>
      }
      actions={
        actions
          ? (className) => <span className={className}>{actions}</span>
          : undefined
      }
      footer={footer}
    />
  );
}
export function LibraryTrackRow(props: LibraryTrackRowProps) {
  if (props.mobile) return <MobileTrackCard {...props} />;
  const {
    track,
    index,
    selected,
    onSelect,
    onPlay,
    onPerson,
    actions,
    secondary,
    providerControl,
    enterDelay,
  } = props;
  const people = track.facts?.dj_people || [];
  const provider = primaryProviderLink(track);
  const label = provider
    ? providerLabel(provider.provider, provider.label)
    : undefined;
  const latestSets = (
    track.facts?.latest_sets ??
    (track.facts?.latest_set ? [track.facts.latest_set] : [])
  ).slice(0, 3);
  const moreSets =
    latestSets.length === 3 ? Math.max(0, (track.facts?.sets || 0) - 3) : 0;
  const renderGenre = () => (
    <div className="track-genre">
      <TrackGenreLabel track={track} />
    </div>
  );
  const renderSelectorFacts = () => (
    <div className="track-facts">
      {people.slice(0, 5).map((person) => (
        <Hint key={person.person_id || person.name} content={person.name}>
          <a
            className="dj-profile"
            href={`?view=people&person=${person.person_id}`}
            aria-label={`Open ${person.name} profile`}
            onClick={(event) => {
              if (event.metaKey || event.ctrlKey) return;
              event.preventDefault();
              if (person.person_id) onPerson(person.person_id);
            }}
          >
            <Portrait person={person} />
          </a>
        </Hint>
      ))}
      {[2, 5].map(
        (limit) =>
          people.length > limit && (
            <Hint
              key={limit}
              content={people
                .slice(limit)
                .map((person) => person.name)
                .join(", ")}
            >
              <span
                className={
                  limit === 2 ? "compact-portrait-count" : "portrait-count"
                }
                // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to tooltip text or a scrollable region.
                tabIndex={0}
                aria-label={`${people.length - limit} more DJs`}
              >
                +{people.length - limit}
              </span>
            </Hint>
          ),
      )}
      {!people.length && (track.facts?.djs?.join(", ") || "—")}
    </div>
  );
  const renderLatestSets = () => (
    <div className="latest-set">
      {latestSets.length
        ? latestSets.map((set, index) => (
            <span className="latest-set-entry" key={index}>
              <Hint content={set}>
                <span
                  className="set-name"
                  // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard access to the full set name tooltip.
                  tabIndex={0}
                >
                  {set}
                </span>
              </Hint>
              {index === 2 && moreSets > 0 && (
                <span
                  className="set-count"
                  aria-label={`${moreSets} more sets`}
                >
                  +{moreSets}
                </span>
              )}
            </span>
          ))
        : "—"}
    </div>
  );
  const renderTrackEntry = () => (
    <div className="track-entry">
      <TrackPlaybackButton track={track} position={index + 1} onPlay={onPlay} />
      <div className="track-providers">
        {providerControl ??
          (provider?.url && (
            <Hint content={`Open in ${label}`}>
              <Button variant="ghost" size="icon" className="size-9" asChild>
                <ExternalLink
                  href={provider.url}
                  aria-description={
                    provider.playback_mode === "preview" ? "Preview" : undefined
                  }
                  aria-label={`Open ${track.title} in ${label}`}
                >
                  <ProviderIcon provider={provider.provider} />
                </ExternalLink>
              </Button>
            </Hint>
          ))}
      </div>
      <Button
        variant="ghost"
        className="track-select"
        data-track-id={track.track_id}
        aria-current={selected ? "true" : "false"}
        onClick={() => {
          onSelect();
        }}
      >
        <TrackIdentity track={track} />
      </Button>
    </div>
  );
  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Row clicks mirror the native select and play buttons inside.
    <div
      key={track.track_id}
      className={`track-row ${selected ? "selected" : ""}`}
      style={enterDelayStyle(enterDelay)}
      data-outcome-track-id={track.track_id}
      onDoubleClick={(event) => {
        const target = event.target;
        if (
          event.defaultPrevented ||
          !(target instanceof Element) ||
          !event.currentTarget.contains(target) ||
          target.closest(
            "a,button:not(.track-select),input,select,textarea,[role=button],[role=link],[role=checkbox],[role=combobox],[role=menuitem],[contenteditable]",
          )
        )
          return;
        if (isPlayable(track)) onPlay(track.track_id);
      }}
      onClick={(event) => {
        const target = event.target;
        if (
          event.defaultPrevented ||
          !(target instanceof Element) ||
          !event.currentTarget.contains(target) ||
          target.closest(
            "a,button,input,select,textarea,[role=button],[role=link],[role=checkbox],[role=combobox],[role=menuitem],[contenteditable]",
          )
        )
          return;
        onSelect();
      }}
    >
      {renderTrackEntry()}
      {renderSelectorFacts()}
      {renderGenre()}
      {renderLatestSets()}
      {secondary}
      {actions}
    </div>
  );
}

/** Shared phone interaction for tracks outside the main list. */
export function PhoneTrackRow({
  track,
  play,
  inspect,
  children,
}: {
  track: Track;
  play: () => void;
  inspect: () => void;
  children?: ReactNode;
}) {
  return (
    <div className="phone-song">
      <TrackPlaybackButton track={track} position={0} onPlay={play} />
      <MobileListRow
        variant="cover"
        className="track-select"
        onClick={inspect}
        aria-label={`Track details: ${track.title}`}
        leading={<Cover track={track} className="row-cover" />}
        trailing={track.verdict && <ReviewIcon verdict={track.verdict} />}
      >
        <TrackTitle track={track} />
      </MobileListRow>
      {children}
    </div>
  );
}

export function LibraryTrackHeading({
  mobile = false,
  dateHeading = "Last played",
  actionHeading = "Review",
  ...props
}: ComponentProps<"div"> & {
  mobile?: boolean;
  dateHeading?: string;
  actionHeading?: string;
}) {
  if (mobile) return null;
  return (
    <div className="list-heading" {...props}>
      <span className="column-track">Track</span>
      <span className="column-djs">Played by</span>
      <span className="column-genre">Genre</span>
      <span className="column-set">Latest sets</span>
      <span id="date-heading">{dateHeading}</span>
      {actionHeading && <span className="column-review">{actionHeading}</span>}
    </div>
  );
}

export function LibraryTrackSkeleton({
  mobile = false,
  dateHeading = "Last played",
  actionHeading = "Review",
  count = 6,
  showHeading = true,
  label = "Preparing your tracks",
}: {
  mobile?: boolean;
  dateHeading?: string;
  actionHeading?: string;
  count?: number;
  showHeading?: boolean;
  label?: string;
}) {
  if (mobile)
    return (
      <MobilePanel
        variant="stack"
        role="status"
        aria-label={label}
        className="track-skeleton"
      >
        <span className="sr-only">{label}…</span>
        {Array.from({ length: count }, (_, index) => (
          <MediaCard
            layout="cover"
            loading
            key={index}
            className="track-row-skeleton"
          />
        ))}
      </MobilePanel>
    );
  return (
    <div role="status" aria-label={label} className="track-skeleton">
      <span className="sr-only">{label}…</span>
      {showHeading && (
        <LibraryTrackHeading
          aria-hidden="true"
          dateHeading={dateHeading}
          actionHeading={actionHeading}
        />
      )}
      {Array.from({ length: count }, (_, index) => (
        <div
          className="track-row-skeleton pointer-events-none"
          aria-hidden="true"
          key={index}
        >
          <div className="track-entry">
            <Skeleton className="track-number mx-auto size-4" />
            <div className="track-providers">
              <Skeleton className="size-9" />
            </div>
            <div className="track-select-skeleton items-center">
              <Skeleton className="row-cover rounded-md" />
              <div className="space-y-2 min-w-0">
                <Skeleton className="h-4 w-2/3" />
                <Skeleton className="h-3 w-1/3" />
              </div>
            </div>
          </div>
          <div className="track-facts">
            {[0, 1, 2].map((person) => (
              <Skeleton key={person} className="portrait size-9 rounded-full" />
            ))}
          </div>
          <div className="track-genre">
            <Skeleton className="h-[1.625rem] w-20 max-w-full rounded-full" />
          </div>
          <div className="latest-set space-y-2">
            <Skeleton className="h-3 w-full" />
            <Skeleton className="h-3 w-2/3" />
          </div>
          <div className="last-seen">
            <Skeleton className="h-3 w-16 max-w-full" />
          </div>
          <div className="review-actions flex shrink-0 gap-1">
            {[0, 1, 2].map((action) => (
              <Skeleton key={action} className="size-8" />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
