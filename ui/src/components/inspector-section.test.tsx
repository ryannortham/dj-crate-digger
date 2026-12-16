import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it } from "vitest";
import { MobilePanel } from "./screen";
import { InspectorSection } from "./inspector-section";
import { ProgressSections } from "./progress-panel";
import { Accordion } from "./ui/accordion";

afterEach(cleanup);

it("keeps download progress open when the number of active jobs changes", () => {
  function Downloads({ count }: { count: number }) {
    const [sections, setSections] = useState<string[]>([]);
    return (
      <ProgressSections
        title="Download progress"
        count={count}
        value={sections}
        onValueChange={setSections}
      >
        <button type="button">Cancel</button>
      </ProgressSections>
    );
  }
  const { rerender } = render(<Downloads count={2} />);
  const toggle = screen.getByRole("button", { name: "Download progress · 2" });
  fireEvent.click(toggle);
  const cancel = screen.getByRole("button", { name: "Cancel" });
  cancel.focus();
  rerender(<Downloads count={1} />);
  expect(toggle).toHaveAccessibleName("Download progress · 1");
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(cancel).toHaveFocus();
});

it("adds a grouped phone surface without replacing the original accordion", () => {
  const { container } = render(
    <MobilePanel asChild variant="stack">
      <Accordion type="multiple" defaultValue={["history"]}>
        <InspectorSection value="history" title="Sets" count={2}>
          <span>Both</span>
        </InspectorSection>
      </Accordion>
    </MobilePanel>,
  );
  expect(container.firstElementChild).toHaveAttribute(
    "data-mobile-panel",
    "stack",
  );
  const trigger = screen.getByRole("button", { name: "Sets · 2" });
  expect(trigger).toHaveAttribute("data-mobile-trigger");
  expect(trigger).toHaveAttribute("aria-expanded", "true");
  expect(trigger.closest("[data-mobile-panel]")).toHaveAttribute(
    "data-mobile-panel",
    "list",
  );
  fireEvent.click(trigger);
  expect(trigger).toHaveAttribute("aria-expanded", "false");
});
