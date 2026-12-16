import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { Accordion } from "@/components/ui/accordion";
import { SetsPanel } from "./sets-panel";

afterEach(cleanup);

it("uses one disclosure for a configurable preview and keeps expansion on reopen", () => {
  const items = [
    { title: "First 2026-12-12", recorded_at: "2026-12-12" },
    {
      title: "Second",
      recorded_at: "2026-12-11",
      url: "https://example.test/second",
    },
  ];
  render(
    <Accordion type="multiple" defaultValue={["history"]}>
      <SetsPanel value="history" items={items} previewRows={1} />
    </Accordion>,
  );
  const trigger = screen.getByRole("button", { name: "Sets · 2" });
  expect(screen.getByText("First")).toBeVisible();
  expect(screen.getByText("12 Dec 2026")).toBeVisible();
  expect(screen.queryByText("Second")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show all 2" }));
  fireEvent.click(trigger);
  expect(screen.queryByText("Second")).toBeNull();
  fireEvent.click(trigger);
  expect(
    screen.getByRole("link", { name: "Second" }),
  ).toHaveAccessibleDescription("11 Dec 2026");
});

it("keeps missing history distinct from an empty list and never offers unavailable rows", () => {
  const panel = (items: null | [], total?: number) => (
    <Accordion type="multiple" defaultValue={["history"]}>
      <SetsPanel
        value="history"
        items={items}
        total={total}
        emptyMessage={items ? "No new sets checked." : "Titles unavailable."}
      />
    </Accordion>
  );
  const { rerender } = render(panel(null));
  expect(screen.getByRole("button", { name: "Sets" })).toBeVisible();
  rerender(panel(null, 9));
  expect(screen.getByText("Titles unavailable.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Sets · 9" })).toBeVisible();
  expect(screen.queryByText(/Show all/)).toBeNull();
  rerender(panel([]));
  expect(screen.getByRole("button", { name: "Sets · 0" })).toBeVisible();
  expect(screen.getByText("No new sets checked.")).toBeVisible();
});
