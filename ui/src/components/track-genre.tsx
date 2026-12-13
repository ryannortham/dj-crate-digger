import { useMobile } from "@/hooks/use-mobile";
import { usePhoneLayer } from "@/hooks/use-phone-navigation";
import { MobilePanel, SearchField } from "@/components/screen";
import { InputGroupInput } from "@/components/ui/input-group";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent } from "@/components/ui/collapsible";
import {
  Select,
  SelectAnchor,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { Check, LoaderCircle, Pencil } from "lucide-react";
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
      <Badge variant="secondary" className="min-w-0 max-w-full">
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

type GenreProps = {
  trackId: number;
  genre: NonNullable<Track["primary_genre"]>;
};

function useGenreOptions(trackId: number, open: boolean) {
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
      return true;
    } catch (error) {
      showErrorToast(error instanceof Error ? error : String(error), {
        title: "Couldn’t save track genre",
      });
    } finally {
      setSaving(false);
    }
  }
  return { saving, save, catalogue, buckets };
}

export function GenreSelection({ trackId, genre }: GenreProps) {
  const [, pick] = usePhoneLayer("genre");
  const { saving, save, catalogue, buckets } = useGenreOptions(trackId, true);
  const [term, setTerm] = useState("");
  async function selectGenre(id: number) {
    if (id === genre.id || (await save(String(id)))) pick();
  }
  const matching = buckets.filter((bucket) =>
    bucket.name.toLocaleLowerCase().includes(term.trim().toLocaleLowerCase()),
  );
  return (
    <div className="overflow-y-auto px-4 pb-6">
      {!!buckets.length && (
        <SearchField className="mb-2">
          <InputGroupInput
            aria-label="Search genres"
            placeholder="Search genres…"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
          />
        </SearchField>
      )}
      {!!buckets.length && !matching.length && (
        <p role="status">No matching genres</p>
      )}
      {!!matching.length && (
        <MobilePanel variant="list">
          {matching.map((bucket) => (
            <Button
              key={bucket.id}
              variant="ghost"
              className="min-h-12 h-auto w-full justify-between whitespace-normal text-left wrap-anywhere px-0 rounded-none"
              aria-pressed={bucket.id === genre.id}
              disabled={saving}
              onClick={() => void selectGenre(bucket.id)}
            >
              {bucket.name}
              {bucket.id === genre.id && <Check />}
            </Button>
          ))}
        </MobilePanel>
      )}
      {!buckets.length && (
        <p role="status">
          {catalogue.isPending
            ? "Loading genres…"
            : catalogue.error
              ? "Couldn’t load genres. Close and try again."
              : "No approved genres yet."}
        </p>
      )}
    </div>
  );
}

function GenrePicker({ trackId, genre }: GenreProps) {
  const mobile = useMobile();
  const [, pick] = usePhoneLayer("genre");
  const [open, setOpen] = useState(false);
  const { saving, save, catalogue, buckets } = useGenreOptions(trackId, open);
  if (mobile)
    return (
      <Button
        variant="ghost"
        className="genre-action"
        onClick={() => pick(String(trackId))}
        aria-label={`Edit genre: ${genre.label}`}
      >
        <span className="min-w-0 truncate">{genre.label}</span>
        <Pencil />
      </Button>
    );
  return (
    <Select
      open={open}
      onOpenChange={setOpen}
      value={String(genre.id)}
      onValueChange={(value) => void save(value)}
      disabled={saving}
    >
      <SelectAnchor aria-label={`Edit genre: ${genre.label}`}>
        <Badge
          asChild
          variant="secondary"
          className="min-w-0 max-w-full cursor-pointer hover:bg-secondary-hover motion-safe:animate-in motion-safe:fade-in duration-(--motion-content) ease-(--ease-standard)"
        >
          <button type="button" disabled={saving} aria-busy={saving}>
            {genre.label}
            <Pencil aria-hidden="true" />
          </button>
        </Badge>
      </SelectAnchor>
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
                className="min-w-0 max-w-full motion-safe:animate-in motion-safe:fade-in duration-(--motion-content) ease-(--ease-standard)"
              >
                {genre.label}
              </Badge>
            ))}
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
