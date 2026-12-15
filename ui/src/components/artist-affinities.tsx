import { useEffect, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { Minus, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Failure, Loading } from "@/components/shared";
import { LoadingTransition } from "@/components/loading-transition";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { affinityEditor, type AffinityEditor } from "@/lib/affinities";
import type { Affinities, AffinityRole } from "@/lib/types";

function Ratings({ editor }: { editor: AffinityEditor }) {
  const { saved, saving, error } = useSyncExternalStore(
    editor.subscribe,
    editor.getSnapshot,
  );
  return (
    <div className="artist-affinities" aria-busy={saving}>
      {(["producer", "selector"] as AffinityRole[]).map((role) => {
        const label = role === "producer" ? "Producer" : "Selector";
        const value = (saved.display_roles ?? saved.roles)[role].value;
        return (
          <div className="artist-affinity" key={role}>
            <span className="text-muted-foreground">{label}:</span>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Decrease ${label} affinity for ${saved.name}`}
              tooltip="Trust less"
              disabled={saving || !!error || value <= -1}
              onClick={() => void editor.step(role, -1)}
            >
              <Minus />
            </Button>
            <div
              className={`artist-affinity-meter ${value < 0 ? "text-destructive" : "text-primary"}`}
              role="meter"
              aria-label={`${label} affinity for ${saved.name}`}
              aria-valuemin={-1}
              aria-valuemax={1}
              aria-valuenow={value}
              aria-valuetext={value.toLocaleString(undefined, {
                maximumFractionDigits: 2,
                signDisplay: "exceptZero",
              })}
            >
              <span className="artist-affinity-track" aria-hidden="true">
                <span
                  className="artist-affinity-fill"
                  style={{
                    left: `${value < 0 ? (1 + value) * 50 : 50}%`,
                    width: `${Math.abs(value) * 50}%`,
                  }}
                />
              </span>
              <span className="artist-affinity-zero" aria-hidden="true" />
            </div>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Increase ${label} affinity for ${saved.name}`}
              tooltip="Trust more"
              disabled={saving || !!error || value >= 1}
              onClick={() => void editor.step(role, 1)}
            >
              <Plus />
            </Button>
          </div>
        );
      })}
      {error && (
        <Failure
          error={`Could not confirm the saved affinity. ${error}`}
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
          <span className="flex size-8 items-center justify-center">
            <Skeleton className="size-4 rounded-sm" />
          </span>
          <Skeleton className="h-3 w-full" />
          <span className="flex size-8 items-center justify-center">
            <Skeleton className="size-4 rounded-sm" />
          </span>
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
      {editor && <Ratings editor={editor} />}
    </LoadingTransition>
  );
}
