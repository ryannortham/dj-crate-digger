import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useDial } from "./use-dial";

function Dial({ save }: { save: (value: number) => void }) {
  const { preview, ...gestures } = useDial(-0.25, false, save);
  return <div {...gestures}>{preview ?? "idle"}</div>;
}

const point = (x = 0, y = 0) => [{ identifier: 1, clientX: x, clientY: y }];
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("allows a held vertical drag and commits only its final position", () => {
  vi.useFakeTimers();
  const save = vi.fn();
  const dial = render(<Dial save={save} />).getByText("idle");
  fireEvent.touchStart(dial, { touches: point() });
  act(() => {
    vi.advanceTimersByTime(250);
  });
  expect(dial).toHaveTextContent("-0.25");
  fireEvent.touchMove(dial, { touches: point(0, -24) });
  expect(dial).toHaveTextContent("0");
  expect(save).not.toHaveBeenCalled();
  fireEvent.touchEnd(dial, { changedTouches: point(80, -60) });
  expect(save).toHaveBeenCalledExactlyOnceWith(0.35);
});

it("abandons an edit on a second touch or blur and only resets on a double tap", () => {
  vi.useFakeTimers();
  const save = vi.fn();
  const dial = render(<Dial save={save} />).getByText("idle");
  for (const cancel of [
    () => fireEvent.blur(window),
    () =>
      fireEvent.touchStart(dial, { touches: [...point(), ...point(5, 20)] }),
  ]) {
    fireEvent.touchStart(dial, { touches: point() });
    fireEvent.touchMove(dial, { touches: point(50) });
    expect(dial).toHaveTextContent("0.25");
    cancel();
    fireEvent.touchEnd(dial, { changedTouches: point(50) });
    expect(dial).toHaveTextContent("idle");
  }
  function tap() {
    fireEvent.touchStart(dial, { touches: point() });
    fireEvent.touchEnd(dial, { changedTouches: point() });
  }
  tap();
  vi.advanceTimersByTime(500);
  tap();
  expect(save).not.toHaveBeenCalled();
  tap();
  expect(save).toHaveBeenCalledExactlyOnceWith(0);
});
