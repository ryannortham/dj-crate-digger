import {
  useRef,
  type ComponentProps,
  type ReactNode,
  type RefObject,
} from "react";
import { Info } from "lucide-react";
import { useMobile } from "@/hooks/use-mobile";
import type { Track } from "@/lib/types";
import { TrackPlaybackButton } from "@/features/playback";
import { useAppendedCards } from "./card-entrance";
import { EmptyState, RetryState } from "./empty-state";
import { InspectorSection } from "./inspector-section";
import { PhoneTrackRow } from "./library-track-row";
import { LoadingTransition } from "./loading-transition";
import { MediaCard } from "./media-card";
import { usePanelPreview, type PanelPreviewOptions } from "./row-preview";
import { ListLoading } from "./shared";
import { TrackTitle } from "./track-title";
import { Button } from "./ui/button";
import { useOpenTrack } from "./workspace-panel";

type RowExtras = Pick<
  ComponentProps<typeof MediaCard>,
  "facts" | "metadata" | "actions" | "footer"
>;

type TrackListProps = {
  tracks: Track[];
  play: (track: Track, tracks: Track[]) => void;
  card?: (track: Track) => RowExtras;
  phoneFacts?: (track: Track) => ReactNode;
} & (
  | { variant: "related" | "dig" }
  | {
      variant: "recommendation" | "collection";
      scrollRef: RefObject<HTMLDivElement | null>;
      loading: boolean;
      retry?: () => void;
      footer: (preview: boolean) => ReactNode;
    }
);

type TrackListPanelProps = TrackListProps &
  PanelPreviewOptions & {
    title: string;
    value?: string;
    help?: string;
    className?: string;
    emptyMessage?: string;
  };

function TrackRows({ list, limit }: { list: TrackListProps; limit?: number }) {
  const { tracks, variant, play } = list;
  const compact = variant === "dig" || variant === "related";
  const rowClass = variant === "dig" ? "dig-track" : "related-track";
  const inspect = useOpenTrack();
  const mobile = useMobile();
  const visible = tracks.slice(0, limit);
  const root = useRef<HTMLUListElement>(null);
  useAppendedCards(root, visible.length, variant, false);

  const rows = visible.map((track) => {
    // Preview only affects presentation. The player needs the complete loaded order.
    const onPlay = () => play(track, tracks);
    if (mobile && inspect && variant !== "related") {
      const row = (
        <PhoneTrackRow
          key={track.track_id}
          track={track}
          play={onPlay}
          inspect={() => inspect(track, tracks)}
        >
          {list.phoneFacts?.(track)}
        </PhoneTrackRow>
      );
      return compact ? (
        <li key={track.track_id} className={rowClass}>
          {row}
        </li>
      ) : (
        row
      );
    }
    return (
      <MediaCard
        key={track.track_id}
        layout={compact ? "compact" : variant}
        className={compact ? rowClass : undefined}
        {...list.card?.(track)}
        supplementary={
          !compact &&
          inspect && (
            <Button
              variant="ghost"
              size="icon-sm"
              className="profile-track-details"
              aria-label={`Track details: ${track.title}`}
              tooltip="Track details"
              onClick={() => inspect(track, tracks)}
            >
              <Info />
            </Button>
          )
        }
        identity={
          <TrackPlaybackButton
            track={track}
            position={0}
            artwork
            showTooltip={compact}
            onPlay={onPlay}
          >
            <TrackTitle track={track} />
          </TrackPlaybackButton>
        }
      />
    );
  });
  return compact ? (
    <ul
      ref={root}
      className={
        variant === "dig" ? "dig-recommendations" : "related-track-cards"
      }
      data-mobile-rows={variant === "related" || undefined}
    >
      {rows}
    </ul>
  ) : (
    rows
  );
}

export function TrackListPanel(props: TrackListPanelProps) {
  const { title, value, total, tracks, locationKey, emptyMessage } = props;
  const preview = usePanelPreview({
    ...props,
    total: tracks.length ? total : undefined,
  });
  const rows = (
    <>
      {!tracks.length ? (
        <EmptyState compact>
          <p>{emptyMessage}</p>
        </EmptyState>
      ) : (
        <TrackRows list={props} limit={preview.limit} />
      )}
      {preview.button}
    </>
  );
  return (
    <InspectorSection
      ref={preview.panel}
      title={title}
      value={value}
      count={total}
      help={props.help}
      className={`track-list-panel ${props.className ?? ""}`}
    >
      {"scrollRef" in props ? (
        <LoadingTransition
          loading={props.loading}
          cardCount={preview.limit ?? tracks.length}
          cardScope={locationKey}
          className="profile-fill-transition"
          fallback={
            <ListLoading
              label={
                props.variant === "collection"
                  ? "Loading collection"
                  : "Loading tracks"
              }
            />
          }
        >
          {props.retry ? (
            <RetryState retry={props.retry} />
          ) : (
            <div
              ref={props.scrollRef}
              className="profile-rows"
              // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- The bounded profile column is independently scrollable.
              tabIndex={total ? 0 : undefined}
              role="region"
              aria-label={title}
            >
              {rows}
              {props.footer(!!preview.limit)}
            </div>
          )}
        </LoadingTransition>
      ) : (
        rows
      )}
    </InspectorSection>
  );
}
