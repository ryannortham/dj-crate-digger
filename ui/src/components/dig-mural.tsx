import { ArtworkMural } from "@/components/artwork-mural";
import { artworkUrl } from "@/components/artwork";
import type { Person } from "@/lib/types";

export function DigMural({ people, seed }: { people: Person[]; seed: string }) {
  return (
    <ArtworkMural
      seed={seed}
      portraits
      items={people.map((person) => ({
        id: person.person_id ?? person.name,
        personId: person.person_id,
        name: person.name,
        image: person.artwork?.find((image) => artworkUrl(image.url)),
      }))}
    />
  );
}
