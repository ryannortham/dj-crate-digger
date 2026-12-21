import { useEffect, useId, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { useDial } from "@/hooks/use-dial";
import { Failure, Loading } from "@/components/shared";
import { LoadingTransition } from "@/components/loading-transition";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { affinityEditor, type AffinityEditor } from "@/lib/affinities";
import type { Affinities, AffinityRole } from "@/lib/types";

const trustNumber = new Intl.NumberFormat(undefined, {
  maximumFractionDigits: 2,
  signDisplay: "exceptZero",
});

const dialNumber = new Intl.NumberFormat(undefined, {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  signDisplay: "exceptZero",
});

function TrustDial({
  editor,
  trustRole: role,
  hint,
}: {
  editor: AffinityEditor;
  trustRole: AffinityRole;
  hint: string;
}) {
  const { saved, error } = useSyncExternalStore(
    editor.subscribe,
    editor.getSnapshot,
  );
  const savedValue = saved.roles[role].value;
  const { preview, ...gestures } = useDial(
    savedValue,
    !!error,
    (next) => void editor.setValue(role, next),
  );
  const value = preview ?? savedValue;
  const label = role === "producer" ? "Producer" : "Selector";
  const angle = value * 144;
  return (
    <div
      className="artist-affinity"
      role="slider"
      tabIndex={error ? -1 : 0}
      aria-label={`${label} trust for ${saved.name}`}
      aria-describedby={hint}
      aria-valuemin={-1}
      aria-valuemax={1}
      aria-valuenow={value}
      aria-valuetext={trustNumber.format(value)}
      aria-disabled={!!error}
      data-active={preview !== null}
      data-negative={value < 0}
      onContextMenu={(event) => event.preventDefault()}
      {...gestures}
    >
      <span className="trust-value">{dialNumber.format(value)}</span>
      <svg
        className="trust-dial"
        viewBox="0 0 48 43"
        fill="none"
        aria-hidden="true"
      >
        <g strokeWidth="2.8">
          <circle
            cx="24"
            cy="24"
            r="18.5"
            pathLength="360"
            stroke="var(--trust-rail)"
            strokeDasharray="288 360"
            transform="rotate(126 24 24)"
          />
          <circle
            cx="24"
            cy="24"
            r="18.5"
            pathLength="360"
            stroke="var(--trust-colour)"
            strokeDasharray={`${Math.abs(angle)} 360`}
            transform={`rotate(${-90 + Math.min(angle, 0)} 24 24)`}
          />
        </g>
        <path d="M24 1v3" stroke="var(--muted-foreground)" />
        <path
          d="M24 24V8.5"
          stroke="currentColor"
          strokeWidth="1.9"
          transform={`rotate(${angle} 24 24)`}
        />
      </svg>
      <span className="text-muted-foreground">{label}</span>
    </div>
  );
}

function Ratings({ editor }: { editor: AffinityEditor }) {
  const hint = useId();
  const { saving, error } = useSyncExternalStore(
    editor.subscribe,
    editor.getSnapshot,
  );
  return (
    <div className="artist-affinities" aria-busy={saving}>
      <span hidden id={hint}>
        Drag sideways or hold and drag vertically. Double-tap or press Delete to
        reset to zero.
      </span>
      <TrustDial trustRole="producer" editor={editor} hint={hint} />
      <TrustDial trustRole="selector" editor={editor} hint={hint} />
      {error && (
        <Failure
          error={`Could not confirm the saved trust setting. ${error}`}
          retry={() => void editor.retry()}
        />
      )}
    </div>
  );
}
export function ArtistAffinitiesSkeleton() {
  return (
    <div className="artist-affinities" aria-hidden="true">
      {[0, 1].map((row) => (
        <div className="artist-affinity" key={row}>
          <Skeleton className="h-3 w-10" />
          <Skeleton className="trust-dial rounded-full" />
          <Skeleton className="h-3 w-16" />
        </div>
      ))}
    </div>
  );
}

export function ArtistAffinities({
  personId,
  initial,
}: {
  personId: number;
  initial?: Affinities;
}) {
  const query = useQuery({
    queryKey: ["affinities", personId],
    queryFn: () => api<Affinities>(`/api/affinities/${personId}`),
    initialData: initial,
    staleTime: initial ? Infinity : 0,
  });
  const editor = query.data ? affinityEditor(query.data) : undefined;
  useEffect(() => {
    if (editor && query.data) editor.reconcile(query.data);
  }, [editor, query.data]);
  if (query.error && !editor)
    return <Failure error={query.error} retry={() => void query.refetch()} />;
  return (
    <LoadingTransition
      loading={!editor}
      className="artist-affinities-transition"
      fallback={
        <Loading text="Loading trust settings…">
          <ArtistAffinitiesSkeleton />
        </Loading>
      }
    >
      {editor && <Ratings key={personId} editor={editor} />}
    </LoadingTransition>
  );
}
