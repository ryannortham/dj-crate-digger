/**
 * Controlled filtering UI for any screen. Supply filter kinds, grouped options and
 * optional icons/badges; these components do not fetch data or own saved state.
 * Pair useStoredFilters with useFilterWorkflow for persistence, initial activation
 * and suspend/resume. Enable the workflow from FilterSearch.onSelect, and pass its
 * appliedFilters to the screen's query. FilterPanel belongs inside Collapsible.
 */
export { FilterSearch } from "./filter-search";
export { FilterPicker, FilterChoicePicker } from "./filter-picker";
export { FilterBar } from "./filter-bar";
export { FilterPanel } from "./filter-panel";
export type { FilterValue, FilterOption, FilterGroup } from "@/lib/filters";
