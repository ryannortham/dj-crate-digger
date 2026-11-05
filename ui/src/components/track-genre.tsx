import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent } from "@/components/ui/collapsible";
import { Select, SelectContent, SelectItem } from "@/components/ui/select";
import { Select as SelectPrimitive } from "radix-ui";
import { LoaderCircle, Pencil } from "lucide-react";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, json, queryClient } from "@/lib/api";
import { loadGenres } from "@/lib/genres";
import { applyGenres, useGenrePending } from "@/lib/visible-genres";
import { showErrorToast } from "@/components/error-toast";
import type { Track } from "@/lib/types";

export function TrackGenreLabel({ track }: { track: Track }) {
  const pending = useGenrePending(track.track_id);
  if (track.primary_genre)
    return (
      <Badge
        variant="secondary"
        className="max-w-full whitespace-normal break-words"
      >
        {track.primary_genre.label}
      </Badge>
    );
  return pending ? (
    <span role="status" aria-label="Retrieving genre">
      <LoaderCircle
        aria-hidden="true"
        className="size-4 motion-safe:animate-spin"
      />
    </span>
  ) : (
    "—"
  );
}

function GenrePicker({
  trackId,
  genre,
}: {
  trackId: number;
  genre: NonNullable<Track["primary_genre"]>;
}) {
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const catalogue = useQuery({
    queryKey: ["genres"],
    queryFn: ({ signal }) => loadGenres(signal),
    enabled: open,
  });
  const buckets = (catalogue.data?.buckets ?? [])
    .filter((bucket) => bucket.state === "active" && bucket.id > 0)
    .sort((a, b) => a.name.localeCompare(b.name));
  async function save(value: string) {
    setSaving(true);
    try {
      const saved = await api<Pick<Track, "track_id" | "primary_genre">>(
        `/api/tracks/${trackId}/genre`,
        json("PATCH", { bucket_id: Number(value) }),
      );
      applyGenres([saved]);
      void queryClient.invalidateQueries({ queryKey: ["genres"] });
      void queryClient.invalidateQueries({
        predicate: ({ queryKey }) =>
          queryKey[0] === "library" &&
          queryKey.some(
            (key) =>
              typeof key === "string" &&
              (key.startsWith("genre:") ||
                key === "filter-options" ||
                new URLSearchParams(key).has("genres") ||
                new URLSearchParams(key).has("contains")),
          ),
      });
    } catch (error) {
      showErrorToast(error instanceof Error ? error : String(error), {
        title: "Couldn’t save track genre",
      });
    } finally {
      setSaving(false);
    }
  }
  return (
    <Select
      open={open}
      onOpenChange={setOpen}
      value={String(genre.id)}
      onValueChange={(value) => void save(value)}
      disabled={saving}
    >
      <SelectPrimitive.Trigger
        asChild
        aria-label={`Edit genre: ${genre.label}`}
      >
        <Badge
          asChild
          variant="secondary"
          className="max-w-full whitespace-normal break-words cursor-pointer hover:bg-secondary-hover motion-safe:animate-in motion-safe:fade-in duration-(--motion-content) ease-(--ease-standard)"
        >
          <button type="button" disabled={saving} aria-busy={saving}>
            {genre.label}
            <Pencil aria-hidden="true" />
          </button>
        </Badge>
      </SelectPrimitive.Trigger>
      <SelectContent
        position="popper"
        align="end"
        aria-label="Approved genres"
        className="max-h-72 motion-reduce:animate-none"
      >
        {buckets.map((bucket) => (
          <SelectItem key={bucket.id} value={String(bucket.id)}>
            <Badge variant="secondary">{bucket.name}</Badge>
          </SelectItem>
        ))}
        {!buckets.length && (
          <p role="status" className="px-2 py-2 text-sm text-muted-foreground">
            {catalogue.isPending
              ? "Loading genres…"
              : catalogue.error
                ? "Couldn’t load genres. Close and try again."
                : "No approved genres yet."}
          </p>
        )}
      </SelectContent>
    </Select>
  );
}

export function TrackGenre({
  genre,
  trackId,
  owned,
}: {
  genre: Track["primary_genre"];
  trackId: number;
  owned: boolean;
}) {
  return (
    <Collapsible open={!!genre} className="track-primary-genre">
      <CollapsibleContent className="overflow-hidden data-[state=open]:animate-collapsible-down data-[state=closed]:animate-collapsible-up">
        <div>
          {genre &&
            (!owned && genre.basis !== "collection" ? (
              <GenrePicker trackId={trackId} genre={genre} />
            ) : (
              <Badge
                variant="secondary"
                className="max-w-full whitespace-normal break-words motion-safe:animate-in motion-safe:fade-in duration-(--motion-content) ease-(--ease-standard)"
              >
                {genre.label}
              </Badge>
            ))}
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
