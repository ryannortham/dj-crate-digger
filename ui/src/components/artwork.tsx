import { useTrackSteps } from "@/hooks/use-track-steps";
import { BrandMark } from "@/components/brand-mark";
import { LoaderCircle } from "lucide-react";
import { Hint } from "@/components/ui/tooltip";
import {
  coverKey,
  portraitKey,
  useArtworkPending,
} from "@/lib/artwork-pending";
import {
  createContext,
  useContext,
  memo,
  useCallback,
  useState,
  useEffect,
  useRef,
} from "react";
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

function resolveSource(sources: string[]) {
  const first = sources[0];
  const cached = first ? recovered.get(first) : undefined;
  const source =
    typeof cached === "string"
      ? cached
      : typeof cached === "number" && Date.now() - cached < 60000
        ? undefined
        : first;
  return { source, cached: typeof cached === "string" };
}

export type PlayerCover = { src: string; pixels: Uint8ClampedArray | null };
type PublishCover = (cover: PlayerCover) => void;
export const PlayerCoverContext = createContext<PublishCover | undefined>(
  undefined,
);

// Sample only the actual player image. Never retain a detached DOM tree or
// start a second download while the audio relay is preparing the track.
function sampleCover(image: HTMLImageElement) {
  if (!image.crossOrigin) return null;
  try {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 96;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.drawImage(image, 0, 0, 96, 96);
    return ctx.getImageData(0, 0, 96, 96).data;
  } catch {
    return null;
  }
}

function useImageRequest(
  source: string | undefined,
  cover: boolean,
  publish?: PublishCover,
  preview?: boolean,
) {
  // A display-only Tidal response can be cached for a day without Vary: Origin.
  // Request readable covers even in the list, but sample only the active player cover.
  const [unreadable, setUnreadable] = useState<string>();
  const [retry, setRetry] = useState<string>();
  const anonymous = (cover || !!publish) && source !== unreadable;
  const refresh = anonymous && !!source && retry === source;
  const src = refresh ? `${source}?palette=1` : source;
  function retryImage() {
    // Give stale Tidal entries one fresh cache key without changing signed
    // URLs, issuing a fetch outside img-src or reloading on every play.
    if (
      publish &&
      !refresh &&
      source?.startsWith("https://resources.tidal.com/") &&
      !/[?#]/.test(source)
    ) {
      setRetry(source);
    } else {
      setUnreadable(source);
    }
  }
  return {
    src,
    key: anonymous ? `sample:${src}` : source,
    crossOrigin: anonymous ? ("anonymous" as const) : undefined,
    loading: publish || preview ? ("eager" as const) : ("lazy" as const),
    retryImage: anonymous ? retryImage : undefined,
  };
}

// Adjacent sleeves are display-only. Only the live cover publishes a palette.
function NeighbouringArtwork() {
  const { previousTrack, nextTrack } = useTrackSteps();
  return (
    <>
      {previousTrack && (
        <Artwork
          cover
          preview
          url={coverSource(previousTrack)}
          className="sleeve-preview previous"
        />
      )}
      {nextTrack && (
        <Artwork
          cover
          preview
          url={coverSource(nextTrack)}
          className="sleeve-preview next"
        />
      )}
    </>
  );
}

export function PlayingArtwork({
  track,
  player,
  swipeable,
}: {
  track: Track;
  player?: boolean;
  swipeable?: boolean;
}) {
  return (
    <div className="playing-art">
      <div className="sleeve-face" data-track-motion="sleeve">
        <Cover
          track={track}
          className="hero-cover"
          player={player ? "full" : undefined}
        />
        <div className="record-sleeve" aria-hidden="true">
          <BrandMark centered className="playing-art-mark" />
        </div>
        {swipeable && <NeighbouringArtwork />}
      </div>
    </div>
  );
}

function portraitMonogram(name: string | undefined, cover: boolean) {
  if (cover || !name) return;
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => Array.from(word)[0])
    .join("")
    .toUpperCase();
}

export const Artwork = memo(function Artwork({
  name,
  url,
  className,
  pending = false,
  revealOnMount = false,
  attribution,
  onImage,
  cover = false,
  preview,
  motion,
  visibilityRef,
  crop,
}: {
  crop?: PortraitCrop | null;
  visibilityRef?: React.Ref<HTMLSpanElement>;
  attribution?: string;
  onImage?: PublishCover;
  cover?: boolean;
  preview?: boolean;
  motion?: "cover";
  pending?: boolean;
  revealOnMount?: boolean;
  name?: string;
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
    if (!faceAware || !frame.current || typeof ResizeObserver === "undefined")
      return;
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
  const firstSource = sources[0];
  const [state, setState] = useState(() => {
    const initial = resolveSource(sources);
    return {
      firstSource,
      source: initial.source,
      ready: initial.cached,
      reveal: initial.cached && revealOnMount,
    };
  });
  if (state.firstSource !== firstSource) {
    const next = resolveSource(sources);
    setState({
      firstSource,
      source: next.source,
      ready: next.cached,
      reveal: next.cached,
    });
  }
  const { source, ready, reveal } = state;
  const request = useImageRequest(source, cover, onImage, preview);
  const loading =
    !ready && (source !== undefined || (!sources.length && pending));
  return (
    <span
      ref={attachFrame}
      data-track-motion={motion}
      className={cn("artwork", className)}
      aria-hidden="true"
      data-face-aware={faceAware || undefined}
      data-artwork={ready ? "ready" : loading ? "loading" : "missing"}
      data-monogram={portraitMonogram(name, cover)}
      data-artwork-reveal={ready && reveal ? "true" : undefined}
    >
      <span className="artwork-fallback">
        <BrandMark centered className="artwork-fallback-mark" />
      </span>
      {source && (
        <Hint content={attribution ? `Artwork from ${attribution}` : undefined}>
          <img
            key={request.key}
            crossOrigin={request.crossOrigin}
            style={
              faceAware
                ? crop && size.width
                  ? portraitPlacement(crop, size.width, size.height)
                  : undefined
                : undefined
            }
            src={request.src}
            alt=""
            loading={request.loading}
            decoding="async"
            referrerPolicy="no-referrer"
            onLoad={(event) => {
              if (firstSource) recovered.set(firstSource, source);
              onImage?.({
                src: firstSource,
                pixels: sampleCover(event.currentTarget),
              });
              setState((prev) =>
                prev.source === source && !prev.ready
                  ? { ...prev, ready: true, reveal: true }
                  : prev,
              );
            }}
            onError={() => {
              if (request.retryImage) return request.retryImage();
              const next = sources[sources.indexOf(source) + 1];
              if (!next && firstSource) {
                recovered.set(firstSource, Date.now());
                onImage?.({ src: firstSource, pixels: null });
              }
              setState((prev) =>
                prev.source === source
                  ? { ...prev, source: next, ready: false, reveal: false }
                  : prev,
              );
            }}
            onAnimationEnd={(event) => {
              if (
                !event.animationName ||
                event.animationName === "artwork-reveal"
              ) {
                setState((prev) =>
                  prev.reveal ? { ...prev, reveal: false } : prev,
                );
              }
            }}
          />
        </Hint>
      )}
      {loading && (
        <span className="artwork-spinner">
          <LoaderCircle className="motion-safe:animate-spin" />
        </span>
      )}
    </span>
  );
});
function coverArtwork(track: Track) {
  const links = track.links || track.facts?.links || [];
  const link = links.find((link) => artworkUrl(link.artwork_url));
  const fallback = links
    .flatMap((link) => link.fallback_artwork || [])
    .find((image) => artworkUrl(image.url));
  const url = link?.artwork_url || fallback?.url;
  return { url, attribution: link?.label || fallback?.label };
}

export function coverSource(track: Track) {
  const sources = artworkSources(coverArtwork(track).url);
  // Match every fallback rendition by its original URL. A cached miss won't
  // mount an image, so there will be no load event to clear the old palette.
  return resolveSource(sources).source ? sources[0] : undefined;
}

export function Cover({
  track,
  player,
  className,
}: {
  track: Track;
  player?: "compact" | "full";
  className?: string;
}) {
  const onImage = useContext(PlayerCoverContext);
  const pending = useArtworkPending(coverKey(track.track_id));
  const visibilityRef = useVisibleGenre<HTMLSpanElement>(track);
  const { url, attribution } = coverArtwork(track);
  return (
    <Artwork
      cover
      visibilityRef={visibilityRef}
      key={track.track_id}
      pending={pending}
      onImage={player ? onImage : undefined}
      motion={player === "compact" ? "cover" : undefined}
      name={track.title}
      url={url}
      className={cn("track-artwork", className)}
      attribution={attribution}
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
      key={person.person_id ?? person.name}
      pending={pending}
      name={person.name}
      url={url}
      className={cn("portrait", className)}
      crop={image?.crop}
      attribution={image?.provider_label || image?.provider}
    />
  );
}
