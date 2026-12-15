import { useRef } from "react";
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAppendStagger, useInfiniteScroll } from "./use-infinite-scroll";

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
  waitForScroll,
  disconnectOnIntersect,
  scope,
}: {
  enabled?: boolean;
  hasNextPage?: boolean;
  isFetching?: boolean;
  isError?: boolean;
  onLoad: () => unknown;
  rootMargin?: string;
  waitForScroll?: boolean;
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
    waitForScroll,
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
    rootMargin: "0px 0px 1200px 0px",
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

it("defers the expanded prefetch margin on initial pages until the user scrolls", () => {
  const onLoad = vi.fn();
  const view = render(<List onLoad={onLoad} waitForScroll scope="queue" />);
  const main = view.container.querySelector("main")!;
  expect(observers).toHaveLength(1);
  expect(observers[0].options.rootMargin).toBe("0px");

  act(() => {
    main.scrollTop = 12;
    main.dispatchEvent(new Event("scroll"));
  });
  expect(observers).toHaveLength(2);
  expect(observers[0].disconnect).toHaveBeenCalledOnce();
  expect(observers[1].options.rootMargin).toBe("0px 0px 1200px 0px");

  view.rerender(<List onLoad={onLoad} waitForScroll scope="reviewed" />);
  expect(observers).toHaveLength(3);
  expect(observers[2].options.rootMargin).toBe("0px 0px 1200px 0px");

  main.scrollTop = 0;
  view.rerender(<List onLoad={onLoad} waitForScroll scope="downloads" />);
  expect(observers).toHaveLength(4);
  expect(observers[3].options.rootMargin).toBe("0px");
});

function StaggerProbe({ count, scope }: { count: number; scope: string }) {
  const delay = useAppendStagger(count, scope);
  return (
    <output data-testid="delays">
      {Array.from({ length: count }, (_, i) => delay(i) ?? "-").join(",")}
    </output>
  );
}

it("staggers only newly appended items and resets on scope change", () => {
  const view = render(<StaggerProbe count={3} scope="queue" />);
  expect(view.getByTestId("delays").textContent).toBe("-,-,-");

  view.rerender(<StaggerProbe count={10} scope="queue" />);
  expect(view.getByTestId("delays").textContent).toBe(
    "-,-,-,0,30,60,90,120,150,-",
  );

  view.rerender(<StaggerProbe count={10} scope="queue" />);
  expect(view.getByTestId("delays").textContent).toBe(
    "-,-,-,0,30,60,90,120,150,-",
  );

  view.rerender(<StaggerProbe count={4} scope="reviewed" />);
  expect(view.getByTestId("delays").textContent).toBe("-,-,-,-");
});
