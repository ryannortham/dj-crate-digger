import { useMemo, useState, type ReactNode } from "react";
import {
  closestCenter,
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  type Announcements,
} from "@dnd-kit/core";
import {
  restrictToParentElement,
  restrictToVerticalAxis,
} from "@dnd-kit/modifiers";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
  type UseSortableArguments,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripHorizontal } from "lucide-react";
import { milliseconds } from "@/components/card-entrance";
import { Button } from "@/components/ui/button";
import { useMedia } from "@/hooks/use-media";
import type { Track } from "@/lib/types";

type SortableTransition = NonNullable<UseSortableArguments["transition"]>;

function SortableTrack({
  track,
  motion,
  children,
}: {
  track: Track;
  motion: SortableTransition | null;
  children: ReactNode;
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id: track.track_id, transition: motion });
  return (
    <div
      ref={setNodeRef}
      className="queue-item"
      style={{
        transform: CSS.Translate.toString(transform),
        transition,
        opacity: isDragging ? 0 : undefined,
      }}
    >
      {children}
      <Button
        ref={setActivatorNodeRef}
        variant="ghost"
        type="button"
        className="queue-grip"
        data-base-ui-swipe-ignore=""
        aria-label={`Reorder ${track.title} by ${track.artist}`}
        {...attributes}
        {...listeners}
      >
        <GripHorizontal className="size-5" />
      </Button>
    </div>
  );
}

const modifiers = [restrictToVerticalAxis, restrictToParentElement];

export function QueueSort({
  tracks,
  row,
  onReorder,
}: {
  tracks: Track[];
  row: (track: Track) => ReactNode;
  onReorder: (fromId: number, toId: number) => void;
}) {
  const ids = useMemo(() => tracks.map((track) => track.track_id), [tracks]);
  const [held, setHeld] = useState<Track>();
  const [timing, setTiming] = useState<SortableTransition | null>(null);
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  const motion = reduced ? null : timing;
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );
  const announcements: Announcements = {
    onDragStart: ({ active }) =>
      `Picked up ${tracks[ids.indexOf(Number(active.id))]?.title}.`,
    onDragOver: ({ over }) =>
      over
        ? `Position ${ids.indexOf(Number(over.id)) + 1} of ${ids.length}.`
        : undefined,
    onDragEnd: ({ over }) =>
      over
        ? `Dropped at position ${ids.indexOf(Number(over.id)) + 1} of ${ids.length}.`
        : "Move cancelled.",
    onDragCancel: () => "Move cancelled.",
  };
  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      modifiers={modifiers}
      accessibility={{ announcements }}
      onDragStart={({ active, activatorEvent }) => {
        const style = getComputedStyle(activatorEvent.target as Element);
        setTiming({
          duration: milliseconds(style, "--motion-panel"),
          easing: style.getPropertyValue("--ease-standard").trim(),
        });
        setHeld(tracks.find((track) => track.track_id === active.id));
      }}
      onDragCancel={() => setHeld(undefined)}
      onDragEnd={({ active, over }) => {
        setHeld(undefined);
        if (over && active.id !== over.id)
          onReorder(Number(active.id), Number(over.id));
      }}
    >
      <SortableContext items={ids} strategy={verticalListSortingStrategy}>
        {tracks.map((track) => (
          <SortableTrack key={track.track_id} track={track} motion={motion}>
            {row(track)}
          </SortableTrack>
        ))}
      </SortableContext>
      <DragOverlay
        dropAnimation={motion}
        transition={(event) =>
          event instanceof KeyboardEvent && motion
            ? "transform var(--motion-panel) var(--ease-standard)"
            : undefined
        }
      >
        {held && (
          <div className="queue-item queue-lifted" inert>
            {row(held)}
            <span className="queue-grip">
              <GripHorizontal className="size-5" />
            </span>
          </div>
        )}
      </DragOverlay>
    </DndContext>
  );
}
