import { useMedia } from "@/hooks/use-media";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Check, PlusCircle } from "lucide-react";
import { useState, type ComponentProps, type ReactNode } from "react";
import {
  FILTER_OPTION_LIMIT,
  type FilterOption,
  type FilterValue,
  containsFilter,
  matchingOptions,
  sameFilter,
} from "@/lib/filters";
import { Button } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Command,
  CommandInput,
  CommandList,
  CommandGroup,
  CommandItem,
} from "@/components/ui/command";
import { FilterOptionContent } from "./filter-option-content";
import { FilterStatus } from "./filter-status";

export function FilterPicker<Kind extends string>({
  label,
  pluralLabel = `${label}s`,
  options,
  filters,
  onAdd,
  open,
  onOpenChange,
  search,
  onSearchChange,
  showOnEmpty = false,
  loading = false,
  error = false,
  retry,
  allowContains = true,
  notice,
  searchable = true,
}: {
  label: string;
  pluralLabel?: string;
  options: FilterOption<Kind | "contains">[];
  filters: FilterValue<Kind | "contains">[];
  onAdd: (filter: FilterValue<Kind | "contains">) => void;
  open: boolean;
  onOpenChange: (value: boolean) => void;
  search: string;
  onSearchChange: (value: string) => void;
  showOnEmpty?: boolean;
  loading?: boolean;
  error?: boolean;
  retry?: () => void;
  allowContains?: boolean;
  notice?: ReactNode;
  searchable?: boolean;
}) {
  const term = searchable ? search.trim() : "";
  const contains = containsFilter(term);
  const showMatches = !searchable || showOnEmpty || !!term;
  const matches = showMatches ? matchingOptions(options, term) : [];
  function choose(filter: FilterValue<Kind | "contains">) {
    onAdd(filter);
    onSearchChange("");
    onOpenChange(false);
  }
  const compact = useMedia("(max-width: 600px)");
  function changeOpen(next: boolean) {
    onOpenChange(next);
    if (!next) onSearchChange("");
  }
  const trigger = (
    <Button
      variant="outline"
      size="sm"
      className="border-dashed"
      aria-label={`Filter ${pluralLabel.toLowerCase()}`}
    >
      <PlusCircle />
      {pluralLabel}
    </Button>
  );
  const choices = (
    <Command shouldFilter={false} className="gap-2 p-2">
      {searchable && (
        <CommandInput
          variant="search"
          className="rounded-lg border-transparent bg-card shadow-none hover:bg-accent dark:bg-card dark:hover:bg-accent"
          aria-label={`Search ${label.toLowerCase()} filters`}
          placeholder={`Search ${pluralLabel.toLowerCase()}…`}
          value={search}
          onValueChange={onSearchChange}
          maxLength={200}
        />
      )}
      <CommandList
        hidden={!showMatches}
        label={pluralLabel}
        tabIndex={searchable ? undefined : 0}
      >
        <FilterStatus
          loading={loading}
          error={error}
          retry={retry}
          notice={notice}
          empty={!matches.length && (!allowContains || !term)}
          loadingMessage={`Loading ${pluralLabel.toLowerCase()}…`}
          emptyMessage={`No ${pluralLabel.toLowerCase()} available.`}
        />
        <CommandGroup>
          {allowContains && term && (
            <CommandItem
              value={`contains-${term}`}
              onSelect={() => choose(contains)}
              disabled={filters.some((filter) => sameFilter(filter, contains))}
            >
              Contains “{term}”
            </CommandItem>
          )}
          {matches.slice(0, FILTER_OPTION_LIMIT).map((option) => {
            const selected = filters.some((filter) =>
              sameFilter(filter, option.filter),
            );
            return (
              <CommandItem
                key={`${option.filter.kind}:${option.filter.value}`}
                value={`${option.filter.kind}:${option.filter.value}`}
                aria-label={option.filter.label}
                disabled={selected}
                onSelect={() => choose(option.filter)}
              >
                <FilterOptionContent option={option} />
                {selected && <Check className="ml-auto" />}
              </CommandItem>
            );
          })}
        </CommandGroup>
        {matches.length > FILTER_OPTION_LIMIT && (
          <p className="px-3 py-2 text-xs text-muted-foreground">
            Type to find more {pluralLabel.toLowerCase()}.
          </p>
        )}
      </CommandList>
    </Command>
  );
  if (compact)
    return (
      <Sheet open={open} onOpenChange={changeOpen}>
        <SheetTrigger asChild>{trigger}</SheetTrigger>
        <SheetContent
          side="bottom"
          aria-describedby={undefined}
          className="filter-sheet gap-0 rounded-t-2xl"
          onKeyDownCapture={(event) => {
            // Dismiss even when a focused listbox consumes Escape.
            if (event.key === "Escape" && !event.nativeEvent.isComposing) {
              event.preventDefault();
              changeOpen(false);
            }
          }}
        >
          <SheetHeader>
            <SheetTitle>{pluralLabel}</SheetTitle>
          </SheetHeader>
          {choices}
        </SheetContent>
      </Sheet>
    );
  return (
    <Popover open={open} onOpenChange={changeOpen}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-96 max-w-[calc(100vw-2rem)] p-0"
        aria-label={`${label} filter`}
      >
        {choices}
      </PopoverContent>
    </Popover>
  );
}

/** Fixed choices use the same controlled picker with local popover state. */
export function FilterChoicePicker<Kind extends string>(
  props: Omit<
    ComponentProps<typeof FilterPicker<Kind>>,
    | "open"
    | "onOpenChange"
    | "search"
    | "onSearchChange"
    | "showOnEmpty"
    | "searchable"
    | "allowContains"
  >,
) {
  const [open, setOpen] = useState(false);
  return (
    <FilterPicker<Kind>
      {...props}
      open={open}
      onOpenChange={setOpen}
      search=""
      onSearchChange={() => {}}
      showOnEmpty
      searchable={false}
      allowContains={false}
    />
  );
}
