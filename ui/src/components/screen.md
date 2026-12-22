# Shared screens and responsive panels

## What the app shares

New Dig, Listen and Downloads use [`ScreenTabs`](screen.tsx) for segmented navigation.
The screen supplies the labels, values and event handlers. Its Radix `Tabs` root owns
selection and connects each trigger to the matching `TabsContent`.

In an existing workspace, put `ScreenHeading` and `ScreenTabs` directly inside the
header rendered by [`WorkspaceHeader`](workspace-panel.tsx). The heading accepts a
`leading` element such as a Back button. Give the tab list an `aria-label`.
The `listening-header` class on a header containing `ScreenTabs` arranges the title,
search and tabs according to the available width. Keep search and filters in the
fixed header so scrolling either Listen list leaves the controls in reach.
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

- `WorkspacePanel` places the phone logo at the top right, including during search.
  In the signed-in workspace, `SettingsNavigation` gives `ScreenBrandMark` a 44px
  Settings button around the 20px mark. The tab list already reserves its space.
  For a different trailing control in the same row, allow `var(--mobile-brand-space)`
  at its inline end. `SelectionScreen` and the player sheet use the same mark
  and action through their portals. Back restores the previous screen or sheet.
  Outside the signed-in workspace the mark is decorative.
- Use `SearchField` around the input. Listen and Downloads share `TrackFilterSearch`.
  On Deck keeps artist search visible below the phone tabs, above the dig summary.
  Choosing a match adds the artist to the dig. Escape dismisses matches and keeps the draft.
- Keep Back and section links in the same `WorkspaceHeader` through loading,
  errors and loaded content. The [artist profile](../features/people.tsx)
  uses a navigation landmark and buttons to jump to sections of one page.
  Use `ScreenTabs` when the user selects between distinct views.
- Use the [shared styles](../styles.css) for typography, colour, `--item-inset` and
  `--touch-target`. Add shared variations to the component so that all consumers
  inherit future fixes.

## Choosing a surface

[`MobilePanel`](screen.tsx) handles phone spacing for the workspace and portals.
Use `variant="stack"` for an 8px gap between cards or groups, `variant="list"` for
a single surface with borderless rows, and the default `content` variant for a padded
section. Use `asChild` to keep an existing nav, list, form or accordion as the
root. Components that already own that element can set `data-mobile-panel` to the
same variant. Desktop keeps its grid and sidebar layout.

| Screen                                                     | Shared surface                                                       | Interaction                                                                                    |
| ---------------------------------------------------------- | -------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| New Dig, On Deck                                           | Portrait cards in a stack                                            | Tap the card to open the artist. Choose the hand to pass or the pickaxe to dig.                |
| New Dig, History                                           | Portrait cards in a stack                                            | Show track count and date. The card opens Last dig.                                            |
| Artists and profile                                        | Portrait cards, then content panels and section lists on the profile | Show collection count and the next-dig toggle. Keep trust controls and reviews in the profile. |
| Listen, Reviewed and Downloads                             | Cover cards in a stack                                               | Tap artwork to play and the title to inspect. Download progress expands below the row.         |
| Last dig, recommendations, profile tracks and player queue | Compact rows inside lists                                            | Keep play and details separate. Queue rows start playback directly.                            |
| Settings, folders and Logs                                 | Icon rows, grouped lists and disclosures                             | Keep the existing navigation, disclosure or selection semantics.                               |
| Artist search                                              | Search field and command list                                        | Keep cmdk’s option roles, filtering and keyboard navigation.                                   |

## Composing cards and rows

- Group provider links on the left of a row, first in keyboard order. Keep the
  companion control on the right. On phones, pair the links with Play queue
  in Now Playing, the genre in Track details and Read more below an artist
  biography. In Now Playing, place the genre opposite the title and artist.
  Keep the provider and queue controls on their own row below.
- Render genre names with [`GenreTag`](genre-tag.tsx), including picker options.
  Keep the whole option clickable and place selection indicators outside the
  tag. For a row of genres, [`ArtistGenreTags`](artist-genre-tags.tsx) measures
  the same tags it displays and reserves space for the overflow count.
- Pass `person` to [`MediaCard`](media-card.tsx) with `layout="portrait"`. It owns
  the crop, name placement and expandable single line of genres. Put counts in
  `summary`. Supply either an interactive `identity` or a labelled `selection` button
  for the whole card. The extra action and `+N` remain independent hit targets.
  Pass the class from `actions` to the primary control, such as an `iconOnly`
  [`DigToggle`](../features/dig-toggle.tsx). Use `loading` on the same layout to
  reserve geometry without enabling actions.
- For lists of unknown length, use [`ListLoading`](shared.tsx) inside a
  [`LoadingTransition`](loading-transition.tsx). Keep the section heading visible.
  Use `page` for the initial watermark and place one indicator below existing
  rows when fetching another page. Keep skeletons for fixed-size content.
- Pass the same `mobile` flag to [`LibraryTrackRow` and
  `LibraryTrackHeading`](library-track-row.tsx). The mobile row uses
  `MediaCard layout="cover"`. Pass `onPlay` for the card and `onSelect` for
  the separate details chevron. Without a playable link the card opens details.
  Keep independent actions and full-width job details in the footer. Set
  `showVerdict={false}` where every row has the same verdict.
- On phones, `TrackHeading` uses `DetailDock` for the sticky cover, identity and
  controls. Show the shared transport for the current track or a separate Play
  button for another playable selection. Keep genre and provider controls in
  the scrolling content, clear of the artwork.
- [`InspectorSection`](inspector-section.tsx) owns the card, heading, optional
  help button and disclosure at every width. Use a stable `value` for saved
  state, `count` for totals and `subtitle` for context visible when collapsed.
  Use `rows` for compact children or set `data-mobile-rows` on a nested list.
  Set `panel={false}` for a disclosure already inside a card.
- Use [`SetsPanel`](sets-panel.tsx) inside the screen’s accordion for every
  set list. Keep `value` stable for saved disclosure state. The panel owns the
  Sets heading, total, optional signal summary, full titles and dates.
  Below `expandAt` (480 CSS pixels of panel width), `previewRows` (three by
  default) appear before Show all. A paged list supplies the total, scroll ref,
  location key and a footer that pauses automatic loading during the preview.
  Count-only summaries and the Latest sets table column stay compact.
- Use [`TrackListPanel`](track-list-panel.tsx) for artist recommendations,
  Collection, Related tracks and dig results. It shares [preview and expansion
  state](row-preview.tsx) with Sets. Give each list a distinct `locationKey`
  when it needs to retain expansion through navigation. Pass the complete
  loaded list for playback. Use `previewRows={0}` for the completed dig’s
  top ten. Related tracks play directly. Other phone rows have separate play
  and detail targets. Desktop cards accept metadata, review and assessment slots.
- Dig and Downloads compose [progress panels](progress-panel.tsx) from
  `ProgressHeading`, `ProgressCounts` and `ProgressSections`. Keep the selected
  job and open sections in the owning view when switching between the sidebar
  and inline controls.
- Use [`SettingsTrigger`](settings-disclosure.tsx) for labelled disclosures in
  Settings and Logs. Choose the variant for the existing accordion, collapsible,
  native summary, button or trace. Keep fields mounted when switching a compact
  disclosure to an inline desktop form with `useSettingsDisclosure`.
- Use [`MobileListRow`](mobile-list-row.tsx) for one navigation or playback button.
  Choose `variant="icon"` for Settings or `"cover"` for tracks. Supply `leading`,
  text as children and optional `trailing` information. Use `chevron={false}` for
  direct actions.
- For a native summary or Radix disclosure, put `data-mobile-trigger` on the
  existing trigger and pass its label, leading icon, subtitle and trailing status
  to `MobileRowContent`. Keep the disclosure chevron last so that it follows
  the open state. Avoid nesting interactive controls inside the trigger.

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
