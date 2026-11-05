import { useEffect, useState, type ReactNode } from "react";
import { Funnel } from "lucide-react";
import {
  FILTER_OPTION_LIMIT,
  type FilterGroup,
  type FilterValue,
  addFilter,
  containsFilter,
  matchingOptions,
  sameFilter,
} from "@/lib/filters";
import { InputGroup, InputGroupAddon } from "@/components/ui/input-group";
import { FieldActionButton } from "@/components/field-action-button";
import {
  Command,
  CommandInput,
  CommandList,
  CommandGroup,
  CommandItem,
} from "@/components/ui/command";
import { FilterOptionContent } from "./filter-option-content";
import { FilterStatus } from "./filter-status";

/** Controlled suggestions: callers supply data and decide when/where filters take effect. */
export function FilterSearch<Kind extends string>({
  label,
  placeholder,
  suggestionsLabel = "Matching filters",
  inputClassName,
  search,
  onSearchChange,
  open,
  onOpenChange,
  groups,
  filters,
  onChange,
  onSelect,
  panelOpen,
  onTogglePanel,
  panelId,
  toggleLabel = "Toggle filters",
  loading = false,
  error = false,
  retry,
  allowContains = true,
  showGroupHeadings = true,
  extraSuggestions,
  disabled = false,
}: {
  label: string;
  placeholder: string;
  suggestionsLabel?: string;
  inputClassName?: string;
  search: string;
  onSearchChange: (value: string) => void;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  groups: FilterGroup<Kind | "contains">[];
  filters: FilterValue<Kind | "contains">[];
  onChange: (filters: FilterValue<Kind | "contains">[]) => void;
  onSelect?: (filter: FilterValue<Kind | "contains">) => void;
  panelOpen: boolean;
  onTogglePanel: () => void;
  panelId: string;
  toggleLabel?: string;
  loading?: boolean;
  error?: boolean;
  retry?: () => void;
  allowContains?: boolean;
  showGroupHeadings?: boolean;
  extraSuggestions?: ReactNode;
  disabled?: boolean;
}) {
  const term = search.trim();
  const contains = containsFilter(term);
  const matches = groups.map((group) => ({
    ...group,
    options: term
      ? matchingOptions(group.options, term)
          .filter(
            ({ filter }) =>
              !filters.some((selected) => sameFilter(selected, filter)),
          )
          .slice(0, FILTER_OPTION_LIMIT)
      : [],
  }));
  const first = matches.flatMap((group) => group.options)[0]?.filter;
  const displayGroups = showGroupHeadings
    ? matches
    : [{ label: "", options: matches.flatMap((group) => group.options) }];
  const firstMatch =
    allowContains && !filters.some((filter) => sameFilter(filter, contains))
      ? `contains:${term}`
      : first
        ? `${first.kind}:${first.value}`
        : "";
  const [active, setActive] = useState("");
  useEffect(() => setActive(firstMatch), [firstMatch, term]);
  function choose(filter: FilterValue<Kind | "contains">) {
    onChange(addFilter(filters, filter));
    onSearchChange("");
    onOpenChange(false);
    onSelect?.(filter);
  }
  return (
    <Command
      className="relative h-auto overflow-visible bg-transparent"
      shouldFilter={false}
      value={active}
      onValueChange={setActive}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget))
          onOpenChange(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") onOpenChange(false);
        if (event.key === "ArrowDown" && term) onOpenChange(true);
      }}
    >
      <InputGroup
        className={`overflow-hidden rounded-lg border-transparent bg-card shadow-none dark:bg-card ${inputClassName ?? ""}`}
      >
        <CommandInput
          variant="plain"
          data-slot="input-group-control"
          className="flex-1 rounded-none border-0 bg-transparent shadow-none focus-visible:ring-0 dark:bg-transparent"
          aria-label={label}
          placeholder={placeholder}
          aria-expanded={open && !!term}
          value={search}
          maxLength={200}
          disabled={disabled}
          readOnly={disabled}
          onValueChange={(value) => {
            onSearchChange(value);
            onOpenChange(!!value.trim());
          }}
          onFocus={() => onOpenChange(!!term)}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              (event.nativeEvent.isComposing || !open)
            ) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
        />
        <InputGroupAddon
          align="inline-end"
          className="self-stretch py-0 pr-0 has-[>button]:mr-0"
        >
          <FieldActionButton
            disabled={disabled}
            aria-label={toggleLabel}
            aria-expanded={panelOpen}
            aria-controls={panelId}
            tooltip="Filters"
            onKeyDown={(event) => event.stopPropagation()}
            onClick={() => {
              onOpenChange(false);
              onTogglePanel();
            }}
          >
            <Funnel className="size-4" />
          </FieldActionButton>
        </InputGroupAddon>
      </InputGroup>
      <CommandList
        hidden={!open || !term}
        className="filter-suggestions mt-2 rounded-md bg-popover shadow-md"
        label={suggestionsLabel}
        aria-busy={loading}
      >
        {allowContains && term && (
          <CommandGroup>
            <CommandItem
              value={`contains:${term}`}
              disabled={
                disabled ||
                filters.some((filter) => sameFilter(filter, contains))
              }
              onSelect={() => choose(contains)}
            >
              Contains “{term}”
            </CommandItem>
          </CommandGroup>
        )}
        <FilterStatus
          loading={loading}
          error={error}
          retry={retry}
          empty={!allowContains && !first}
        />
        {displayGroups
          .filter((group) => group.options.length)
          .map((group) => (
            <CommandGroup key={group.label} heading={group.label || undefined}>
              {group.options.map((option) => (
                <CommandItem
                  key={`${option.filter.kind}:${option.filter.value}`}
                  value={`${option.filter.kind}:${option.filter.value}`}
                  disabled={disabled}
                  aria-label={option.filter.label}
                  onSelect={() => choose(option.filter)}
                >
                  <FilterOptionContent option={option} />
                </CommandItem>
              ))}
            </CommandGroup>
          ))}
        {extraSuggestions}
      </CommandList>
    </Command>
  );
}
