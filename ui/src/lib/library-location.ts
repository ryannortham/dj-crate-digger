import type { Track } from "./types";

export interface LibraryLocation {
  search?: string;
  genreId?: number | null;
  selected?: Track | null;
  scrollTop?: number;
  count?: number;
  sections?: string[];
  showAll?: boolean;
  sheetOpen?: boolean;
  inspectSelection?: boolean;
}
export function readLibraryLocation(view: string): LibraryLocation {
  try {
    return JSON.parse(
      sessionStorage.getItem(`crate-digger-library-${view}`) || "{}",
    ) as LibraryLocation;
  } catch {
    return {};
  }
}
export function saveLibraryLocation(
  view: string,
  value: Partial<LibraryLocation>,
) {
  try {
    sessionStorage.setItem(
      `crate-digger-library-${view}`,
      JSON.stringify({ ...readLibraryLocation(view), ...value }),
    );
  } catch {
    // Browsing still works when session storage is unavailable.
  }
}
