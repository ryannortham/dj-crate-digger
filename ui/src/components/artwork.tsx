import { memo, useState } from "react";
import type { CSSProperties } from "react";
import type { Person, Track } from "@/lib/types";
import { cn } from "@/lib/utils";
export function artworkUrl(value?: string) {
  try {
    const url = new URL(value || "");
    return url.protocol === "https:" &&
      url.hostname === "resources.tidal.com" &&
      !url.username &&
      !url.password &&
      !url.port
      ? url.href
      : null;
  } catch {
    return null;
  }
}
export function artworkSources(value?: string) {
  const url = artworkUrl(value);
  return !url
    ? []
    : /\/320x320\.jpg$/.test(url)
      ? [url, url.replace(/320x320\.jpg$/, "160x160.jpg")]
      : [url];
}
const recovered = new Map<string, string | number>();
export const Artwork = memo(function Artwork({
  name,
  url,
  className,
}: {
  name: string;
  url?: string;
  className?: string;
}) {
  const sources = artworkSources(url);
  const cached = recovered.get(sources[0]);
  const [source, setSource] = useState(
    typeof cached === "string"
      ? cached
      : typeof cached === "number" && Date.now() - cached < 60000
        ? undefined
        : sources[0],
  );
  const [ready, setReady] = useState(false);
  let hash = 0;
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) | 0;
  return (
    <span
      className={cn("artwork", className)}
      aria-hidden="true"
      data-artwork={ready ? "ready" : source ? "loading" : "missing"}
      style={{ "--art-hue": (hash >>> 0) % 360 } as CSSProperties}
    >
      <span>
        {name
          .trim()
          .split(/\s+/)
          .slice(0, 2)
          .map((word) => word[0])
          .join("")
          .toUpperCase() || "?"}
      </span>
      {source && (
        <img
          src={source}
          alt=""
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onLoad={() => {
            setReady(true);
            recovered.set(sources[0], source);
          }}
          onError={() => {
            const next = sources[sources.indexOf(source) + 1];
            setSource(next);
            if (!next) recovered.set(sources[0], Date.now());
          }}
        />
      )}
    </span>
  );
});
export function Cover({
  track,
  className,
}: {
  track: Track;
  className?: string;
}) {
  const url = (track.links || track.facts?.links || []).find((link) =>
    artworkUrl(link.artwork_url),
  )?.artwork_url;
  return (
    <Artwork
      key={`${track.track_id}:${url}`}
      name={track.title}
      url={url}
      className={className}
    />
  );
}
export function Portrait({
  person,
  className,
}: {
  person: Pick<Person, "name" | "artwork">;
  className?: string;
}) {
  const url = person.artwork?.find((image) => artworkUrl(image.url))?.url;
  return (
    <Artwork
      key={`${person.name}:${url}`}
      name={person.name}
      url={url}
      className={cn("portrait", className)}
    />
  );
}
