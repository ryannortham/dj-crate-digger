import type { ReactNode } from "react";
import type { Track } from "@/lib/types";

export function ArtistLinks({
  track,
  detail,
  onPerson,
}: {
  track: Track;
  detail?: Track;
  onPerson?: (id: number) => void;
}) {
  const matches = (detail?.facts?.credits || track.facts?.credits || [])
    .filter((person) => person.role === "artist")
    .flatMap((person) => {
      const start = track.artist
        .toLocaleLowerCase()
        .indexOf(person.name.toLocaleLowerCase());
      return person.person_id && start >= 0
        ? [
            {
              start,
              end: start + person.name.length,
              personId: person.person_id,
            },
          ]
        : [];
    })
    .sort((a, b) => a.start - b.start || b.end - a.end);
  let offset = 0;
  const children: ReactNode[] = [];
  for (const match of matches) {
    if (match.start < offset) continue;
    children.push(
      track.artist.slice(offset, match.start),
      <a
        key={match.start}
        href={`?view=people&person=${match.personId}`}
        onClick={(event) => {
          if (
            !onPerson ||
            event.metaKey ||
            event.ctrlKey ||
            event.shiftKey ||
            event.altKey
          )
            return;
          event.preventDefault();
          onPerson(match.personId);
        }}
      >
        {track.artist.slice(match.start, match.end)}
      </a>,
    );
    offset = match.end;
  }
  children.push(track.artist.slice(offset));
  return <span className="player-artist">{children}</span>;
}
