import {
  type CSSProperties,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";
import { useQuery } from "@tanstack/react-query";
import { Slider } from "@/components/ui/slider";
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

function TrustSlider({
  editor,
  trustRole: role,
}: {
  editor: AffinityEditor;
  trustRole: AffinityRole;
}) {
  const { saved, error } = useSyncExternalStore(
    editor.subscribe,
    editor.getSnapshot,
  );
  const [drag, setDrag] = useState<number | null>(null);
  const value = drag ?? saved.roles[role].value;
  const label = role === "producer" ? "Producer" : "Selector";
  return (
    <div className="artist-affinity">
      <span className="text-muted-foreground">{label}:</span>
      <Slider
        className="artist-trust-slider"
        style={{ "--trust-position": `${(value + 1) * 50}%` } as CSSProperties}
        data-negative={value < 0}
        aria-label={`${label} trust for ${saved.name}`}
        aria-valuetext={trustNumber.format(value)}
        min={-1}
        max={1}
        step={0.01}
        value={[value]}
        disabled={!!error}
        onPointerDown={() => setDrag(value)}
        onPointerUp={() => setDrag(null)}
        onPointerCancel={() => setDrag(null)}
        onLostPointerCapture={() => setDrag(null)}
        onValueChange={([next]) =>
          setDrag((current) => (current === null ? null : next))
        }
        onValueCommit={([next]) => void editor.setValue(role, next)}
      />
    </div>
  );
}

function Ratings({ editor }: { editor: AffinityEditor }) {
  const { saving, error } = useSyncExternalStore(
    editor.subscribe,
    editor.getSnapshot,
  );
  return (
    <div className="artist-affinities" aria-busy={saving}>
      <TrustSlider trustRole="producer" editor={editor} />
      <TrustSlider trustRole="selector" editor={editor} />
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
          <Skeleton className="h-3 w-16" />
          <Skeleton className="h-1.5 w-full" />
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
