# Editable lists

Import the shared components from `@/components/editable-list`. They compose the app's
shadcn Item, Accordion and ButtonGroup components. Styles load with the components and use
the app's spacing, colour, radius, focus and motion tokens.

## Flat list with an add row

```tsx
import {
  EditableList,
  EditableListRows,
  EditableListItem,
  EditableListRow,
  EditableListAddRow,
  EditableListAddField,
  ListActionButton,
} from "@/components/editable-list";
import { ItemSeparator } from "@/components/ui/item";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

<EditableList>
  <EditableListRows aria-label="Saved labels">
    <EditableListItem role="listitem">
      <EditableListRow
        aria-label="Actions for House"
        action={
          <ListActionButton
            kind="remove"
            aria-label="Remove House"
            onClick={remove}
          />
        }
      >
        House
      </EditableListRow>
    </EditableListItem>
    {/* Insert ItemSeparator between items. */}
  </EditableListRows>
  <EditableListAddRow onSubmit={submit}>
    <Label htmlFor="new-label">New label</Label>
    <EditableListAddField
      actionLabel="Add label"
      disabled={busy || !draft.trim()}
    >
      <Input
        id="new-label"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        maxLength={120}
        disabled={busy}
        placeholder="Add a label…"
      />
    </EditableListAddField>
  </EditableListAddRow>
</EditableList>;
```

`EditableListAddField` supplies the submit button. It also accepts `CommandInput` with
`variant="plain"`; place the Command wrapper and suggestion list inside the add row, as in
`features/names.tsx`. Labels stay accessible while placeholders describe the visible action.
The row works when the collection is empty.

## Expandable groups and tree branches

Inside `EditableList`, use `EditableListGroups` with the ordinary Accordion props, then
`EditableListGroup value="…"` for each group. Put an `EditableListTrigger` inside an
`EditableListRow` and the children inside `EditableListContent`. The trigger fills its cell;
the trailing action remains independent. Use a span with `editable-list-heading` when mixing
a title with badges or counts.

Use `EditableListTree` and `EditableListBranch` for nested rows. Follow the tree with
`EditableListTreeAdd` containing an add row. The trunk continues into that final add leaf,
including when there are no saved branches. The add leaf's text and action align with the
saved rows. See `features/genres.tsx` for this composition with a separate editor below it.

## Behaviour belongs to the caller

These components provide presentation and semantics; they do not fetch, save or delete data.
Keep controlled values, persisted drafts, sorting, suggestion selection, pending-operation guards
and error/undo handling in the feature. A rejected save must retain the draft; clear it only
after success. Prevent Enter submissions during IME composition.

For owner-entered names, use `validateName` from `@/lib/name-validation` before submitting.
Supply an explicit `maxLength` appropriate to the field (artist names: 200; genre names: 120).
The service must enforce the same policy independently. Pass names as React text children;
do not render them as HTML. Every icon-only action needs an accessible label.

The shared action component owns both the + and ×: their dimensions, focus and hover treatment
must stay identical. The artist/genre browser tests cover geometry, keyboard suggestions,
drafts, full-cell hover, tree rendering, validation and literal-text rendering on desktop and phone.
