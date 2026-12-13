import { ArtistGenreFilterPicker } from "./artist-filters";
import { FilterOptionContent } from "./filter-option-content";
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { queryClient } from "@/lib/api";
import { addFilter, type FilterValue } from "@/lib/filters";
import { useStoredFilters } from "@/hooks/use-stored-filters";
import { useFilterWorkflow } from "@/hooks/use-filter-workflow";
import { Collapsible } from "@/components/ui/collapsible";
import { TooltipProvider } from "@/components/ui/tooltip";
import { FilterSearch, FilterPanel, FilterBar, FilterPicker } from "./index";

type Kind = "labels" | "formats" | "contains";
const house: FilterValue<Kind> = {
  kind: "labels",
  value: "house",
  label: "House",
};
const vinyl: FilterValue<Kind> = {
  kind: "formats",
  value: "vinyl",
  label: "Vinyl",
};
const originalScroll = HTMLElement.prototype.scrollIntoView;
beforeEach(() => {
  localStorage.clear();
  queryClient.clear();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  HTMLElement.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.unstubAllGlobals();
  HTMLElement.prototype.scrollIntoView = originalScroll;
});

it("can show a flat option list without contains or secondary headings", async () => {
  mount(<CatalogueFilters storageKey="flat" flat />);
  const input = screen.getByRole("combobox", { name: "Filter flat" });
  fireEvent.change(input, { target: { value: "catalogue-house" } });
  const list = screen.getByRole("listbox", { name: "Matching filters" });
  expect(list.querySelectorAll("[cmdk-group-heading]")).toHaveLength(0);
  expect(within(list).getAllByRole("option")).toHaveLength(1);
  await waitFor(() =>
    expect(within(list).getByRole("option", { name: "House" })).toHaveAttribute(
      "aria-selected",
      "true",
    ),
  );
  fireEvent.keyDown(input, { key: "Enter" });
  expect(screen.getByTestId("flat-applied")).toHaveTextContent("House");
});

function parse(value: unknown): FilterValue<Kind>[] {
  if (!Array.isArray(value)) return [];
  return value.filter(
    (filter: unknown): filter is FilterValue<Kind> =>
      !!filter &&
      typeof filter === "object" &&
      "kind" in filter &&
      ["labels", "formats", "contains"].includes(String(filter.kind)) &&
      "value" in filter &&
      typeof filter.value === "string" &&
      "label" in filter &&
      typeof filter.label === "string",
  );
}

// A second domain demonstrates that the shared workflow has no artist/API dependency.
function CatalogueFilters({
  storageKey,
  flat = false,
}: {
  storageKey: string;
  flat?: boolean;
}) {
  const [filters, setFilters] = useStoredFilters(storageKey, parse);
  const { enabled, setEnabled, appliedFilters } = useFilterWorkflow(filters);
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerSearch, setPickerSearch] = useState("");
  return (
    <section aria-label={storageKey}>
      <Collapsible open={enabled} onOpenChange={setEnabled}>
        <FilterSearch<Kind>
          label={`Filter ${storageKey}`}
          placeholder="Filter catalogue…"
          search={search}
          onSearchChange={setSearch}
          open={open}
          onOpenChange={setOpen}
          allowContains={!flat}
          showGroupHeadings={!flat}
          groups={[
            {
              label: "Labels",
              options: [
                {
                  filter: house,
                  presentation: "badge" as const,
                  keywords: ["catalogue-house"],
                },
              ],
            },
            { label: "Formats", options: [{ filter: vinyl }] },
          ]}
          filters={filters}
          onChange={setFilters}
          onSelect={() => setEnabled(true)}
          panelOpen={enabled}
          onTogglePanel={() => setEnabled((value) => !value)}
          panelId={`${storageKey}-panel`}
          toggleLabel={`Toggle ${storageKey} filters`}
        />
        <FilterPanel id={`${storageKey}-panel`}>
          <FilterBar
            label={`${storageKey} filters`}
            filters={filters}
            onChange={setFilters}
          >
            <FilterPicker<Kind>
              label="Format"
              options={[{ filter: vinyl }]}
              filters={filters}
              onAdd={(filter) => setFilters(addFilter(filters, filter))}
              open={pickerOpen}
              onOpenChange={setPickerOpen}
              search={pickerSearch}
              onSearchChange={setPickerSearch}
              showOnEmpty
              searchable={false}
              allowContains={false}
            />
          </FilterBar>
        </FilterPanel>
      </Collapsible>
      <output data-testid={`${storageKey}-applied`}>
        {appliedFilters.map((filter) => filter.label).join(", ")}
      </output>
    </section>
  );
}
function mount(children: React.ReactNode) {
  return render(
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>,
  );
}

it("keeps saved selections and activation independent for two screens", async () => {
  localStorage.setItem("records", JSON.stringify([house]));
  mount(
    <>
      <CatalogueFilters storageKey="records" />
      <CatalogueFilters storageKey="sets" />
    </>,
  );
  const records = within(screen.getByRole("region", { name: "records" }));
  const sets = within(screen.getByRole("region", { name: "sets" }));
  expect(screen.getByTestId("records-applied")).toHaveTextContent("House");
  expect(screen.getByTestId("sets-applied")).toBeEmptyDOMElement();
  fireEvent.click(
    records.getByRole("button", { name: "Toggle records filters" }),
  );
  expect(screen.getByTestId("records-applied")).toBeEmptyDOMElement();
  expect(JSON.parse(localStorage.getItem("records")!)).toEqual([house]);
  fireEvent.click(sets.getByRole("button", { name: "Toggle sets filters" }));
  fireEvent.click(sets.getByRole("button", { name: "Filter formats" }));
  expect(
    within(screen.getByRole("listbox", { name: "Formats" })).queryByRole(
      "combobox",
    ),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("option", { name: "Vinyl" }));
  expect(screen.getByTestId("sets-applied")).toHaveTextContent("Vinyl");
  fireEvent.click(
    records.getByRole("button", { name: "Toggle records filters" }),
  );
  expect(screen.getByTestId("records-applied")).toHaveTextContent("House");
  const reset = records.getByRole("button", { name: "Reset" });
  expect(reset).toHaveAttribute("type", "button");
  expect(
    records
      .getByRole("button", { name: "Filter formats" })
      .compareDocumentPosition(reset) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    records
      .getByRole("button", { name: "Remove House filter" })
      .compareDocumentPosition(reset) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  fireEvent.click(reset);
  await waitFor(() =>
    expect(screen.getByTestId("records-applied")).toBeEmptyDOMElement(),
  );
  expect(screen.getByTestId("sets-applied")).toHaveTextContent("Vinyl");
});

it("supports grouped suggestions, contains, and selection without a screen-specific data source", async () => {
  mount(<CatalogueFilters storageKey="catalogue" />);
  const input = screen.getByRole("combobox", { name: "Filter catalogue" });
  fireEvent.change(input, { target: { value: "house" } });
  const suggestions = screen.getByRole("listbox", { name: "Matching filters" });
  expect(within(suggestions).getAllByRole("option")[0]).toHaveTextContent(
    "Contains “house”",
  );
  expect(
    within(suggestions).getByRole("group", { name: "Labels" }),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("option", { name: "House" }));
  expect(input).toHaveValue("");
  expect(
    screen.getByRole("button", { name: "Toggle catalogue filters" }),
  ).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByTestId("catalogue-applied")).toHaveTextContent("House");
  fireEvent.change(input, { target: { value: "house" } });
  expect(
    screen.queryByRole("option", { name: "House" }),
  ).not.toBeInTheDocument();
  await waitFor(() =>
    expect(
      screen.getByRole("option", { name: "Contains “house”" }),
    ).toHaveAttribute("aria-selected", "true"),
  );
  fireEvent.keyDown(input, { key: "Enter" });
  expect(screen.getByTestId("catalogue-applied")).toHaveTextContent(
    "House, Contains: house",
  );
  fireEvent.change(input, { target: { value: "HOUSE" } });
  expect(
    screen.getByRole("option", { name: "Contains “HOUSE”" }),
  ).toHaveAttribute("aria-disabled", "true");
});

it("uses explicit option presentation independently of kind and value", () => {
  const { rerender, container } = render(
    <FilterOptionContent
      option={{ filter: vinyl, presentation: "badge-plain" }}
    />,
    { wrapper: TooltipProvider },
  );
  expect(
    screen.getByText("Vinyl").closest("[data-slot=badge]"),
  ).toHaveAttribute("data-variant", "plain");
  rerender(
    <FilterOptionContent option={{ filter: vinyl, presentation: "badge" }} />,
  );
  expect(
    screen.getByText("Vinyl").closest("[data-slot=badge]"),
  ).toHaveAttribute("data-variant", "secondary");
  rerender(
    <FilterOptionContent
      option={{ filter: { kind: "genres", value: "0", label: "Unset" } }}
    />,
  );
  expect(container.querySelector("[data-slot=badge]")).toBeNull();
});

it("preserves picker metadata and explicit visibility after renaming its label", () => {
  const onRequest = vi.fn();
  const onAdd = vi.fn();
  mount(
    <ArtistGenreFilterPicker<Kind>
      label="Medium"
      showOnEmpty
      options={[
        {
          filter: vinyl,
          presentation: "badge-plain",
          keywords: ["analogue"],
          icon: <span data-testid="option-icon" />,
        },
      ]}
      chips={[]}
      onAdd={onAdd}
      onRequest={onRequest}
      loading={false}
      error={false}
      retry={() => {}}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Filter mediums" }));
  expect(onRequest).toHaveBeenCalledOnce();
  expect(screen.getByRole("option", { name: "Vinyl" })).toBeVisible();
  fireEvent.change(screen.getByPlaceholderText("Search mediums…"), {
    target: { value: "analogue" },
  });
  const option = screen.getByRole("option", { name: "Vinyl" });
  expect(within(option).getByTestId("option-icon")).toBeInTheDocument();
  expect(
    within(option).getByText("Vinyl").closest("[data-slot=badge]"),
  ).toHaveAttribute("data-variant", "plain");
  fireEvent.click(option);
  expect(onAdd).toHaveBeenCalledWith(vinyl);
});

it("uses a dismissible picker sheet on a phone and keeps applied chips outside it", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("850px"),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  mount(<CatalogueFilters storageKey="phone" />);
  fireEvent.click(screen.getByRole("button", { name: "Toggle phone filters" }));
  const trigger = screen.getByRole("button", { name: "Filter formats" });
  fireEvent.click(trigger);
  const sheet = await screen.findByRole("dialog", { name: "Formats" });
  async function dismiss(control: HTMLElement) {
    await act(async () => {
      const closed = new Promise<void>((resolve) => {
        window.addEventListener("popstate", () => resolve(), { once: true });
      });
      fireEvent.click(control);
      await closed;
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  }
  await dismiss(within(sheet).getByRole("option", { name: "Vinyl" }));
  expect(screen.getByTestId("phone-applied")).toHaveTextContent("Vinyl");
  fireEvent.click(trigger);
  await dismiss(screen.getByRole("button", { name: "Close" }));
  expect(
    screen.getByRole("button", { name: "Remove Vinyl filter" }),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Reset" }));
  await waitFor(() =>
    expect(screen.getByTestId("phone-applied")).toBeEmptyDOMElement(),
  );
});
