# Shared mobile screens

## What the app shares

New Dig, Listen and Downloads use [`ScreenTabs`](screen.tsx) for segmented navigation.
The screen supplies the labels, values and event handlers. Its Radix `Tabs` root owns
selection and connects each trigger to the matching `TabsContent`.

In an existing workspace, put `ScreenHeading` and `ScreenTabs` directly inside the
header rendered by [`WorkspaceHeader`](workspace-panel.tsx). The heading accepts a
`leading` element such as a Back button. Give the tab list an `aria-label`.
The `listening-header` class on a header containing `ScreenTabs` arranges the title,
search and tabs according to the available width. The optional tab list `id` is
for screen-specific behaviour such as collapsing search when scrolling in Listen.
This example uses the tab list from [New Dig](../features/dig.tsx).

```tsx
import { ScreenTabs } from "@/components/screen";
import { TabsTrigger } from "@/components/ui/tabs";

export function DigViewTabs() {
  return (
    <ScreenTabs aria-label="Dig views">
      <TabsTrigger value="next">On Deck</TabsTrigger>
      <TabsTrigger value="history">History</TabsTrigger>
    </ScreenTabs>
  );
}
```

## Adopting the layout

- Use `SearchField` around the input. Listen and Downloads share `TrackFilterSearch`.
  New Dig adds its own open and close behaviour for artist search.
- Keep Back and section links in the same `WorkspaceHeader` through loading,
  errors and loaded content. The [artist profile](../features/people.tsx)
  uses a navigation landmark and buttons to jump to sections of one page.
  Use `ScreenTabs` when the user selects between distinct views.
- Pass `person` to [`MediaCard`](media-card.tsx) for artist portraits. Use
  `layout="portrait"` for the compact photographic card in New Dig. It handles
  the crop, artist name and one line of genres with a tappable `+N`. Pass a set
  count as `summary` and apply the class supplied by `actions` to the primary
  button. Use `identity` for an interactive name and `footer` for expanded content.
  Set `loading` on the same layout to reserve the card's space.
- In the artist directory, pass `iconOnly` to [`DigToggle`](../features/dig-toggle.tsx)
  to keep the pickaxe beside the artist name and trust summary. The profile uses
  the labelled toggle. Both expose the same pressed state and accessible name.
- Use [`SetLink`](set-link.tsx) in lists of sets on the profile and in History.
  It separates the recording date from the title on phones. On Deck cards
  summarise the number of sets instead.
- Use [`MobileListRow`](mobile-list-row.tsx) for a single navigation button.
  Choose `variant="icon"` for Settings, `"portrait"` for History or `"cover"` for
  tracks. Supply `leading` artwork or an icon, text as children and optional
  `trailing` information such as a date. The row adds the chevron.
  `MobileListRowSkeleton` takes the same variant and a trailing placeholder.
- [`LibraryTrackRow`](library-track-row.tsx) accepts actions and secondary content.
  Set `showVerdict={false}` for lists where every row has the same verdict.
  Use `PhoneTrackRow` for recommendations. It keeps playback in a separate
  button beside the details row so each action has its own focus target.
- Use the [shared styles](../styles.css) for typography, colour, `--item-inset` and
  `--touch-target`. If two screens need the same variation, add it to the shared
  component so both screens inherit future fixes.

## Checking a change

Compare the running screens at 320, 390 and 430 CSS pixels wide, then on desktop.
Switch tabs, open search and go Back. Check the title alignment, selected tab,
outer spacing and any movement when content loads. Check visible edges separately
from the hit area. A 36px icon tile can still have a 44px tap target. Try long
names and tap `+N` near the edge of the screen.

In the [gallery](../gallery.tsx), select a phone width to try the On Deck,
History and Loading samples alongside the track list. Check navigation and
live data in the app. See
[focused verification](../../../docs/verification.md) for test selection.
