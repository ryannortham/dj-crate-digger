import {
  createContext,
  useLayoutEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useTheme } from "next-themes";
import {
  coverSource,
  PlayerCoverContext,
  type PlayerCover,
} from "@/components/artwork";
import type { Track } from "@/lib/types";
import { coverPalette, rgb } from "./player-palette";

export const PlayerPaletteContext = createContext<
  ReturnType<typeof coverPalette> | undefined
>(undefined);

function clearHighlights() {
  const style = document.documentElement.style;
  style.removeProperty("--cover-dark");
  style.removeProperty("--cover-light");
}

// The mini player, desktop player and sheet share one playback selection.
// Keep the palette alive when the visible cover changes between those views.
export function PlayerPaletteProvider({
  track,
  children,
}: {
  track: Track | null;
  children: ReactNode;
}) {
  const [cover, setCover] = useState<PlayerCover | null>(null);
  const dark = useTheme().resolvedTheme !== "light";
  const source = useMemo(() => track && coverSource(track), [track]);
  const pixels = source
    ? cover?.src === source
      ? cover.pixels
      : undefined
    : null;
  const palette = useMemo(
    () => (pixels === undefined ? undefined : coverPalette(pixels, dark)),
    [pixels, dark],
  );

  useLayoutEffect(() => {
    // Hold the outgoing colours while the next cover loads. A missing or
    // unreadable cover clears them as soon as its fallback is displayed.
    if (!palette) return;
    if (!palette.highlights) return clearHighlights();
    const root = document.documentElement;
    // Both theme previews are visible together, even in System mode.
    root.style.setProperty("--cover-dark", rgb(palette.highlights.dark));
    root.style.setProperty("--cover-light", rgb(palette.highlights.light));
  }, [palette]);
  useLayoutEffect(() => clearHighlights, []);

  return (
    <PlayerCoverContext value={setCover}>
      <PlayerPaletteContext value={palette}>{children}</PlayerPaletteContext>
    </PlayerCoverContext>
  );
}
