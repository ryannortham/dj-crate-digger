import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMobile } from "@/hooks/use-mobile";
import { Funnel, X } from "lucide-react";
import {
  FILTER_OPTION_LIMIT,
  type FilterGroup,
  type FilterValue,
  addFilter,
  containsFilter,
  matchingOptions,
  sameFilter,
} from "@/lib/filters";
import { SearchField } from "@/components/screen";
import { InputGroupAddon } from "@/components/ui/input-group";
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

function useSearchText<Kind extends string>(
  allowContains: boolean,
  panelId: string,
  filters: FilterValue<Kind | "contains">[],
  search: string,
) {
  const mobile = useMobile();
  const live = mobile && allowContains && panelId !== "activity-filter-bar";
  const textFilter = live
    ? filters.find((filter) => filter.kind === "contains")
    : undefined;
  // Store keystrokes synchronously. Query notifications can arrive later than
  // the next input event. Return to the applied value when editing ends.
  const [draft, setDraft] = useState<string>();
  const input = live ? (draft ?? textFilter?.value ?? "") : search;
  const term = input.trim();
  const otherFilters = filters.filter((filter) => filter !== textFilter);
  return { live, mobile, otherFilters, input, term, setDraft };
}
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
  const { live, mobile, otherFilters, input, term, setDraft } = useSearchText(
    allowContains,
    panelId,
    filters,
    search,
  );
  const root = useRef<HTMLDivElement>(null);
  // Inline suggestions change the list position. Wait for the actual tap
  // before collapsing them so that blur cannot move a row out from under it.
  useEffect(() => {
    if (!live || !open) return;
    const dismiss = (event: MouseEvent) => {
      if (event.target instanceof Node && !root.current?.contains(event.target))
        onOpenChange(false);
    };
    document.addEventListener("click", dismiss);
    return () => document.removeEventListener("click", dismiss);
  }, [live, open, onOpenChange]);
  function edit(value: string) {
    setNavigated(false);
    onSearchChange(value);
    if (live) {
      setDraft(value || undefined);
      onChange(
        value.trim()
          ? [...otherFilters, { ...containsFilter(value), value }]
          : otherFilters,
      );
    }
    onOpenChange(!!value.trim());
  }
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
  function initialMatch() {
    const firstMatch =
      !live &&
      allowContains &&
      !filters.some((filter) => sameFilter(filter, contains))
        ? `contains:${term}`
        : first
          ? `${first.kind}:${first.value}`
          : "";
    return firstMatch;
  }
  const firstMatch = initialMatch();
  const [active, setActive] = useState("");
  const [navigated, setNavigated] = useState(false);
  useEffect(() => setActive(firstMatch), [firstMatch, term]);
  function choose(filter: FilterValue<Kind | "contains">) {
    setDraft(undefined);
    onChange(addFilter(live ? otherFilters : filters, filter));
    onSearchChange("");
    onOpenChange(false);
    onSelect?.(filter);
  }
  const suggestions = () => (
    <CommandList
      hidden={!open || !term || (live && !first && !extraSuggestions)}
      className={
        live
          ? "phone-suggestions"
          : "filter-suggestions mt-2 rounded-md bg-popover shadow-md"
      }
      label={suggestionsLabel}
      aria-busy={loading}
    >
      {!live && allowContains && term && (
        <CommandGroup>
          <CommandItem
            value={`contains:${term}`}
            disabled={
              disabled || filters.some((filter) => sameFilter(filter, contains))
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
                aria-description={option.description}
                onSelect={() => choose(option.filter)}
              >
                <FilterOptionContent option={option} />
              </CommandItem>
            ))}
          </CommandGroup>
        ))}
      {extraSuggestions}
    </CommandList>
  );
  return (
    <Command
      ref={root}
      className="relative h-auto overflow-visible bg-transparent"
      shouldFilter={false}
      value={active}
      onValueChange={setActive}
      onBlur={(event) => {
        if (!live && !event.currentTarget.contains(event.relatedTarget))
          onOpenChange(false);
      }}
      onKeyDownCapture={(event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp")
          setNavigated(true);
        if (
          live &&
          event.key === "Enter" &&
          !event.nativeEvent.isComposing &&
          !navigated &&
          event.target instanceof HTMLInputElement
        ) {
          event.preventDefault();
          event.stopPropagation();
          onOpenChange(false);
          event.target.blur();
        }
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") onOpenChange(false);
        if (event.key === "ArrowDown" && term) onOpenChange(true);
      }}
    >
      <SearchField
        className={`overflow-hidden rounded-lg border-transparent bg-card shadow-none dark:bg-card ${inputClassName ?? ""}`}
      >
        <CommandInput
          variant="plain"
          data-slot="input-group-control"
          className="flex-1 rounded-none border-0 bg-transparent shadow-none focus-visible:ring-0 dark:bg-transparent"
          aria-label={label}
          placeholder={placeholder}
          aria-expanded={
            open && !!term && (!live || !!first || !!extraSuggestions)
          }
          value={input}
          maxLength={200}
          disabled={disabled}
          readOnly={disabled}
          onValueChange={edit}
          onBlur={() => setDraft(undefined)}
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
          {live && input && (
            <FieldActionButton
              aria-label="Clear search"
              onClick={() => edit("")}
            >
              <X />
            </FieldActionButton>
          )}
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
            {mobile && otherFilters.length > 0 && (
              <span className="filter-count">{otherFilters.length}</span>
            )}
          </FieldActionButton>
        </InputGroupAddon>
      </SearchField>
      {suggestions()}
    </Command>
  );
}
