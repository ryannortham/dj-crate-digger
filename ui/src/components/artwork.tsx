import { BrandMark } from "@/components/brand-mark";
import { LoaderCircle } from "lucide-react";
import { Hint } from "@/components/ui/tooltip";
import {
  coverKey,
  portraitKey,
  useArtworkPending,
} from "@/lib/artwork-pending";
import { memo, useCallback, useState, useEffect, useRef } from "react";
import type { CSSProperties } from "react";
import type { Person, Track, PortraitCrop } from "@/lib/types";
import { portraitPlacement } from "@/lib/portrait-crop";
import { cn } from "@/lib/utils";
import { useVisibleGenre } from "@/lib/visible-genres";
export function artworkUrl(value?: string) {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" &&
      [
        "resources.tidal.com",
        "geo-media.beatport.com",
        "i1.sndcdn.com",
        "i2.sndcdn.com",
      ].includes(url.hostname) &&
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
      : url.includes("geo-media.beatport.com/image_size/500x500/")
        ? [url, url.replace("/500x500/", "/250x250/")]
        : /^https:\/\/i[12]\.sndcdn\.com\/.*-t500x500\.(jpg|jpeg|png|webp)$/.test(
              url,
            )
          ? [url, url.replace(/-t500x500\./, "-large.")]
          : [url];
}
const recovered = new Map<string, string | number>();
function artworkStyle(name: string) {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) | 0;
  return { "--art-hue": (hash >>> 0) % 360 } as CSSProperties;
}

export function PlayingArtwork({ track }: { track: Track }) {
  return (
    <div className="playing-art" style={artworkStyle(track.title)}>
      <Cover track={track} className="hero-cover" />
      <div className="record-sleeve" aria-hidden="true">
        <BrandMark className="playing-art-mark" />
      </div>
    </div>
  );
}

export const Artwork = memo(function Artwork({
  name,
  url,
  className,
  pending = false,
  attribution,
  visibilityRef,
  crop,
}: {
  crop?: PortraitCrop | null;
  visibilityRef?: React.Ref<HTMLSpanElement>;
  attribution?: string;
  pending?: boolean;
  name: string;
  url?: string;
  className?: string;
}) {
  const frame = useRef<HTMLSpanElement>(null);
  const attachFrame = useCallback(
    (element: HTMLSpanElement | null) => {
      frame.current = element;
      if (typeof visibilityRef === "function") visibilityRef(element);
      else if (visibilityRef) visibilityRef.current = element;
    },
    [visibilityRef],
  );
  const [size, setSize] = useState({ width: 0, height: 0 });
  const faceAware =
    /person-card-image|profile-hero-image|dig-mural-portrait/.test(
      className || "",
    );
  useEffect(() => {
    if (!faceAware || !frame.current) return;
    const observer = new ResizeObserver(([entry]) =>
      setSize({
        width: entry.contentRect.width,
        height: entry.contentRect.height,
      }),
    );
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, [faceAware]);
  const sources = artworkSources(url);
  const cached = recovered.get(sources[0]);
  const [source, setSource] = useState(
    typeof cached === "string"
      ? cached
      : typeof cached === "number" && Date.now() - cached < 60000
        ? undefined
        : sources[0],
  );
  const [ready, setReady] = useState(typeof cached === "string");
  const loading =
    !ready && (source !== undefined || (!sources.length && pending));
  return (
    <Hint content={attribution ? `Artwork from ${attribution}` : undefined}>
      <span
        ref={attachFrame}
        className={cn("artwork", className)}
        aria-hidden="true"
        data-face-aware={faceAware || undefined}
        data-artwork={ready ? "ready" : loading ? "loading" : "missing"}
        style={artworkStyle(name)}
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
            style={
              faceAware
                ? crop && size.width
                  ? portraitPlacement(crop, size.width, size.height)
                  : undefined
                : undefined
            }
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
              setReady(false);
              const next = sources[sources.indexOf(source) + 1];
              setSource(next);
              if (!next) recovered.set(sources[0], Date.now());
            }}
          />
        )}
        {loading && (
          <span className="artwork-spinner">
            <LoaderCircle className="motion-safe:animate-spin" />
          </span>
        )}
      </span>
    </Hint>
  );
});
export function Cover({
  track,
  className,
}: {
  track: Track;
  className?: string;
}) {
  const pending = useArtworkPending(coverKey(track.track_id));
  const visibilityRef = useVisibleGenre<HTMLSpanElement>(track);
  const links = track.links || track.facts?.links || [];
  const link = links.find((link) => artworkUrl(link.artwork_url));
  const fallback = links
    .flatMap((link) => link.fallback_artwork || [])
    .find((image) => artworkUrl(image.url));
  const url = link?.artwork_url || fallback?.url;
  return (
    <Artwork
      visibilityRef={visibilityRef}
      key={`${track.track_id}:${url}`}
      pending={pending}
      name={track.title}
      url={url}
      className={cn("track-artwork", className)}
      attribution={link?.label || fallback?.label}
    />
  );
}
export function Portrait({
  person,
  className,
}: {
  person: Pick<Person, "name" | "artwork" | "person_id">;
  className?: string;
}) {
  const pending = useArtworkPending(
    person.person_id === undefined ? undefined : portraitKey(person.person_id),
  );
  const image = person.artwork?.find((image) => artworkUrl(image.url));
  const url = image?.url;
  return (
    <Artwork
      key={`${person.name}:${url}`}
      pending={pending}
      name={person.name}
      url={url}
      className={cn("portrait", className)}
      crop={image?.crop}
      attribution={image?.provider_label || image?.provider}
    />
  );
}
