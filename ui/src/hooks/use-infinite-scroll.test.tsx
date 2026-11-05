import { useRef } from "react";
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useInfiniteScroll } from "./use-infinite-scroll";

const observers: {
  notify: (intersecting: boolean) => void;
  disconnect: ReturnType<typeof vi.fn>;
  observe: ReturnType<typeof vi.fn>;
  options: IntersectionObserverInit;
}[] = [];
beforeEach(() => {
  observers.length = 0;
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      disconnect = vi.fn();
      observe = vi.fn();
      constructor(
        callback: IntersectionObserverCallback,
        options: IntersectionObserverInit,
      ) {
        observers.push({
          notify: (isIntersecting) =>
            callback(
              [{ isIntersecting } as IntersectionObserverEntry],
              this as unknown as IntersectionObserver,
            ),
          disconnect: this.disconnect,
          observe: this.observe,
          options,
        });
      }
    },
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
function List({
  enabled = true,
  hasNextPage = true,
  isFetching = false,
  isError = false,
  onLoad,
  rootMargin,
  disconnectOnIntersect,
  scope,
}: {
  enabled?: boolean;
  hasNextPage?: boolean;
  isFetching?: boolean;
  isError?: boolean;
  onLoad: () => unknown;
  rootMargin?: string;
  disconnectOnIntersect?: boolean;
  scope?: string;
}) {
  const sentinel = useRef<HTMLDivElement>(null);
  useInfiniteScroll(sentinel, {
    enabled,
    hasNextPage,
    isFetching,
    isError,
    onLoad,
    rootMargin,
    disconnectOnIntersect,
    scope,
  });
  return (
    <main>
      <div ref={sentinel} data-testid="sentinel" />
    </main>
  );
}
it("observes only while loading is allowed and cleans up on disable/unmount", () => {
  const onLoad = vi.fn();
  const view = render(<List enabled={false} onLoad={onLoad} />);
  expect(observers).toHaveLength(0);
  view.rerender(<List onLoad={onLoad} />);
  const first = observers[0];
  expect(first.options).toEqual({
    root: view.container.querySelector("main"),
    rootMargin: "0px 0px 400px 0px",
  });
  act(() => first.notify(false));
  expect(onLoad).not.toHaveBeenCalled();
  act(() => first.notify(true));
  expect(onLoad).toHaveBeenCalledTimes(1);
  expect(first.disconnect).toHaveBeenCalledTimes(1);
  view.rerender(<List enabled={false} onLoad={onLoad} />);
  expect(first.disconnect).toHaveBeenCalledTimes(2);
  view.rerender(<List onLoad={onLoad} />);
  view.unmount();
  expect(observers[1].disconnect).toHaveBeenCalledOnce();
});
it("preserves continuous observers, custom margins and resets when the list scope changes", () => {
  const onLoad = vi.fn();
  const view = render(
    <List
      onLoad={onLoad}
      rootMargin="80px"
      disconnectOnIntersect={false}
      scope="queue"
    />,
  );
  act(() => observers[0].notify(true));
  expect(onLoad).toHaveBeenCalledOnce();
  expect(observers[0].disconnect).not.toHaveBeenCalled();
  expect(observers[0].options.rootMargin).toBe("80px");
  view.rerender(
    <List
      onLoad={onLoad}
      rootMargin="80px"
      disconnectOnIntersect={false}
      scope="history"
    />,
  );
  expect(observers[0].disconnect).toHaveBeenCalledOnce();
  expect(observers).toHaveLength(2);
});

it("does not observe exhausted, fetching or failed lists", () => {
  const onLoad = vi.fn();
  const view = render(<List onLoad={onLoad} hasNextPage={false} />);
  view.rerender(<List onLoad={onLoad} isFetching />);
  view.rerender(<List onLoad={onLoad} isError />);
  expect(observers).toHaveLength(0);
  expect(onLoad).not.toHaveBeenCalled();
});
