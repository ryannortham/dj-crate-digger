import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { InspectorSection } from "./inspector-section";
import { Accordion } from "./ui/accordion";

afterEach(cleanup);

it("keeps download progress open when the number of active jobs changes", () => {
  const progress = (count: number) => (
    <Accordion type="multiple">
      <InspectorSection title="Download progress" count={count}>
        <button type="button">Cancel</button>
      </InspectorSection>
    </Accordion>
  );
  const { rerender } = render(progress(2));
  const toggle = screen.getByRole("button", { name: "Download progress · 2" });
  fireEvent.click(toggle);
  const cancel = screen.getByRole("button", { name: "Cancel" });
  cancel.focus();
  rerender(progress(1));
  expect(toggle).toHaveAccessibleName("Download progress · 1");
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(cancel).toHaveFocus();
});
