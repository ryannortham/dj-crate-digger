import { ArtworkMural } from "@/components/artwork-mural";
import { artworkUrl } from "@/components/artwork";
import type { Person } from "@/lib/types";

export function DigMural({
  people,
  seed,
  compact,
}: {
  people: Person[];
  seed: string;
  compact?: boolean;
}) {
  return (
    <ArtworkMural
      seed={seed}
      portraits
      limit={compact ? 4 : 16}
      items={people.map((person) => ({
        id: person.person_id ?? person.name,
        personId: person.person_id,
        name: person.name,
        image: person.artwork?.find((image) => artworkUrl(image.url)),
      }))}
    />
  );
}
