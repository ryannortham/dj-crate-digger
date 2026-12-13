import { useLayoutEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Hint } from "@/components/ui/tooltip";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";

export function ArtistGenreTags({
  genres,
  expandable = false,
}: {
  genres: string[];
  expandable?: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);
  const measurements = useRef<HTMLUListElement>(null);
  const [visible, setVisible] = useState(genres.length);
  useLayoutEffect(() => {
    const row = container.current!;
    const measure = measurements.current!;
    const update = () => {
      const items = Array.from(measure.children) as HTMLElement[];
      const gap = parseFloat(getComputedStyle(measure).columnGap) || 0;
      const widths = items
        .slice(0, genres.length)
        .map((item) => item.getBoundingClientRect().width);
      const available = row.clientWidth;
      let count = genres.length;
      while (count > 0) {
        const used = widths
          .slice(0, count)
          .reduce((sum, width) => sum + width, 0);
        const hidden = genres.length - count;
        const counter = hidden
          ? items[genres.length + hidden - 1].getBoundingClientRect().width
          : 0;
        if (
          used + gap * (count - 1 + Number(hidden > 0)) + counter <=
          available
        )
          break;
        count -= 1;
      }
      setVisible(count);
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(row);
    void document.fonts?.ready.then(update);
    return () => observer.disconnect();
  }, [genres, expandable]);
  const hidden = genres.slice(visible);
  return (
    <div className="person-genre-overflow" ref={container}>
      <ul className="profile-genre-tags" aria-label="Genres">
        {genres.slice(0, visible).map((genre) => (
          <Badge key={genre} variant="secondary" asChild>
            <li>{genre}</li>
          </Badge>
        ))}
        {hidden.length > 0 &&
          (expandable ? (
            <li>
              <Popover>
                <PopoverTrigger
                  className="genre-counter flex items-center"
                  aria-label={`Show ${hidden.length} more ${hidden.length === 1 ? "genre" : "genres"}`}
                >
                  <Badge variant="secondary">{`+${hidden.length}`}</Badge>
                </PopoverTrigger>
                <PopoverContent
                  aria-label="More genres"
                  collisionPadding={12}
                  className="w-fit max-w-[min(18rem,calc(100vw-2rem))] p-3 text-sm break-words"
                >
                  {hidden.join(", ")}
                </PopoverContent>
              </Popover>
            </li>
          ) : (
            <Hint content={hidden.join(", ")}>
              <Badge variant="secondary" asChild>
                <li aria-label={hidden.join(", ")}>{`+${hidden.length}`}</li>
              </Badge>
            </Hint>
          ))}
      </ul>
      <ul
        className="profile-genre-tags person-genre-measure"
        ref={measurements}
        aria-hidden="true"
      >
        {genres.map((genre) => (
          <Badge key={genre} variant="secondary" asChild>
            <li>{genre}</li>
          </Badge>
        ))}
        {genres.map((_, index) => (
          <Badge key={index} variant="secondary" asChild>
            <li
              className={expandable ? "genre-counter" : undefined}
            >{`+${index + 1}`}</li>
          </Badge>
        ))}
      </ul>
    </div>
  );
}
