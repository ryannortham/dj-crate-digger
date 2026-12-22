import { ChevronRight } from "lucide-react";
import { labels } from "@/lib/format";
import { providerLabel } from "@/lib/providers";
import type { ComponentProps, ReactNode } from "react";
import type { Track } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Hint } from "@/components/ui/tooltip";
import { Cover, Portrait } from "@/components/artwork";
import { ReviewIcon } from "@/components/feedback-actions";
import { MediaCard } from "@/components/media-card";

import { TrackMeter } from "@/components/transport";
import { TrackIdentity, TrackTitle } from "@/components/track-title";
import { TrackGenreLabel } from "@/components/track-genre";
import { ProviderIcon } from "@/components/provider-icon";
import { ExternalLink } from "@/components/shared";
import { isPlayable, primaryProviderLink } from "@/features/playback-tracks";
import { TrackPlaybackButton, useTrackPlayback } from "@/features/playback";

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
};

function MobileTrackCard({
  track,
  selected,
  expanded,
  onSelect,
  footer,
  showVerdict = true,
  onPlay,
  actions,
}: Pick<
  LibraryTrackRowProps,
  "track" | "onSelect" | "onPlay" | "footer" | "showVerdict"
> & { selected?: boolean; expanded?: boolean; actions?: ReactNode }) {
  const verdict = showVerdict && track.verdict;
  const { toggle, showCurrent, playing, loading, preview, action } =
    useTrackPlayback(track, onPlay);
  const playable = isPlayable(track);
  const label = `Track details: ${track.title}`;
  return (
    <MediaCard
      layout="cover"
      className={selected ? "track-row selected" : "track-row"}
      data-outcome-track-id={track.track_id}
      data-selected={expanded || undefined}
      artwork={
        <>
          <Cover track={track} className="row-cover" />
          {showCurrent && <TrackMeter playing={playing} />}
        </>
      }
      identity={
        <Button
          variant="ghost"
          className="track-select"
          data-track-id={track.track_id}
          aria-current={selected}
          aria-label={playable ? `${action} ${track.title}` : label}
          // oxlint-disable-next-line jsx-a11y/role-supports-aria-props -- ARIA 1.3 global description.
          aria-description={preview ? "Preview" : undefined}
          aria-busy={loading}
          data-current={showCurrent || undefined}
          data-playing={playing}
          onClick={playable ? toggle : onSelect}
        >
          <TrackTitle track={track} />
          {verdict && (
            <span
              role="img"
              aria-label={labels[verdict]}
              className="text-primary"
            >
              <ReviewIcon verdict={verdict} />
            </span>
          )}
          {!playable && (
            <span className="row-details" aria-hidden>
              <ChevronRight />
            </span>
          )}
        </Button>
      }
      actions={
        playable
          ? (className) => (
              <Button
                variant="ghost"
                size="icon"
                className={className + " row-details"}
                aria-label={label}
                onClick={onSelect}
              >
                <ChevronRight aria-hidden />
              </Button>
            )
          : undefined
      }
      footer={
        actions || footer ? (
          <>
            {actions}
            {footer}
          </>
        ) : undefined
      }
    />
  );
}
export function LibraryTrackRow(props: LibraryTrackRowProps) {
  if (props.mobile)
    return <MobileTrackCard {...props} expanded={!!props.footer} />;
  return <DesktopTrackRow {...props} />;
}

function DesktopTrackRow(props: LibraryTrackRowProps) {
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
  } = props;
  const { playing, loading, toggle } = useTrackPlayback(track, onPlay);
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
        if (isPlayable(track) && !playing && !loading) toggle();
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
      <MobileTrackCard
        track={track}
        onPlay={play}
        onSelect={inspect}
        footer={children}
      />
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
