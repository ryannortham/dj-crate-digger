import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoadingTransition } from "./loading-transition";

const originalAnimate = Object.getOwnPropertyDescriptor(
  HTMLElement.prototype,
  "animate",
);

function mockAnimations() {
  const calls: Array<{
    target: Element;
    keyframes: Keyframe[];
    options: KeyframeAnimationOptions;
    finish: () => void;
    cancel: ReturnType<typeof vi.fn>;
  }> = [];

  HTMLElement.prototype.animate = function (
    this: HTMLElement,
    keyframes: Keyframe[] | PropertyIndexedKeyframes | null,
    options?: number | KeyframeAnimationOptions,
  ) {
    let resolveFinished!: () => void;
    const finished = new Promise<Animation>((resolve) => {
      resolveFinished = () => resolve(animation);
    });
    const cancel = vi.fn();
    const animation = {
      id: "",
      finished,
      cancel,
    } as unknown as Animation;
    calls.push({
      target: this,
      keyframes: Array.isArray(keyframes) ? keyframes : [],
      options: typeof options === "object" && options ? options : {},
      finish: resolveFinished,
      cancel,
    });
    return animation;
  };

  return { calls };
}

function stubMotion(reduced: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: reduced && query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

afterEach(() => {
  cleanup();
  if (originalAnimate) {
    Object.defineProperty(HTMLElement.prototype, "animate", originalAnimate);
  } else {
    delete (HTMLElement.prototype as { animate?: unknown }).animate;
  }
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  document.documentElement.style.removeProperty("--motion-content");
  document.documentElement.style.removeProperty("--motion-card");
  document.documentElement.style.removeProperty("--motion-card-step");
  document.documentElement.style.removeProperty("--ease-standard");
});

describe("LoadingTransition", () => {
  it("crossfades from skeleton to loaded content using shared motion tokens and cleans up", async () => {
    stubMotion(false);
    document.documentElement.style.setProperty("--motion-content", "240ms");
    document.documentElement.style.setProperty("--ease-standard", "linear");
    const { calls } = mockAnimations();

    const { container, rerender } = render(
      <LoadingTransition
        loading
        fallback={
          <div id="loading-id" role="status" aria-label="Loading items">
            Skeleton
          </div>
        }
      >
        <div>Loaded content</div>
      </LoadingTransition>,
    );

    expect(screen.getByRole("status", { name: "Loading items" })).toBeTruthy();
    expect(calls).toHaveLength(0);

    rerender(
      <LoadingTransition
        loading={false}
        fallback={
          <div id="loading-id" role="status" aria-label="Loading items">
            Skeleton
          </div>
        }
      >
        <div>Loaded content</div>
      </LoadingTransition>,
    );

    expect(screen.getByText("Loaded content")).toBeTruthy();
    // Outgoing snapshot must not expose duplicate ids or status roles.
    expect(screen.queryByRole("status", { name: "Loading items" })).toBeNull();
    expect(container.querySelector("#loading-id")).toBeNull();
    expect(
      container.querySelector(".loading-transition-snapshot"),
    ).toBeTruthy();

    expect(calls).toHaveLength(2);
    expect(calls[0].keyframes).toEqual([{ opacity: 1 }, { opacity: 0 }]);
    expect(calls[1].keyframes).toEqual([{ opacity: 0 }, { opacity: 1 }]);
    expect(calls[0].options).toMatchObject({ duration: 240, easing: "linear" });
    expect(calls[1].options).toMatchObject({ duration: 240, easing: "linear" });

    calls.forEach((call) => call.finish());
    await waitFor(() => {
      expect(
        container.querySelector(".loading-transition-snapshot"),
      ).toBeNull();
    });
  });

  it("reveals each batch once, skipping cached mounts, existing rows and scope changes", () => {
    stubMotion(false);
    const style = document.documentElement.style;
    style.setProperty("--motion-card", "200ms");
    style.setProperty("--motion-card-step", "16ms");
    style.setProperty("--ease-standard", "linear");
    const { calls } = mockAnimations();
    const list = (
      count: number,
      scope = "queue",
      loading = false,
      first = 0,
    ) => (
      <LoadingTransition
        page
        cardCount={count}
        cardScope={scope}
        loading={loading}
        fallback={<div>Waiting</div>}
      >
        {Array.from({ length: count }, (_, i) => (
          <div className="track-row" key={first + i}>
            {first + i}
          </div>
        ))}
      </LoadingTransition>
    );
    const view = render(list(3));
    expect(calls).toHaveLength(0);
    view.rerender(list(11));
    expect(calls.map((call) => call.target.textContent)).toEqual([
      "3",
      "4",
      "5",
      "6",
      "7",
      "8",
      "9",
      "10",
    ]);
    expect(calls.map((call) => call.options.delay)).toEqual([
      0, 16, 32, 48, 64, 80, 96, 96,
    ]);
    expect(calls[0].options).toMatchObject({
      duration: 200,
      easing: "linear",
      fill: "backwards",
    });
    expect(calls[0].keyframes).toEqual([
      { opacity: 0, transform: "translateY(8px)" },
      { opacity: 1, transform: "translateY(0)" },
    ]);
    calls.length = 0;
    view.rerender(list(11));
    view.rerender(list(12, "queue", false, -1));
    expect(calls.map((call) => call.target.textContent)).toEqual(["-1"]);
    calls.length = 0;
    view.rerender(list(14, "reviewed"));
    expect(calls).toHaveLength(0);
    view.rerender(list(0, "search", true));
    view.rerender(list(3, "search"));
    expect(calls.map((call) => call.target.textContent)).toEqual([
      "0",
      "1",
      "2",
    ]);
    expect(
      view.container.querySelector(".loading-transition-snapshot"),
    ).toBeNull();
    stubMotion(true);
    view.rerender(list(6, "search"));
    expect(calls).toHaveLength(3);
  });

  it("does not animate when content is already loaded on initial mount", () => {
    stubMotion(false);
    document.documentElement.style.setProperty("--motion-content", "160ms");
    const { calls } = mockAnimations();

    render(
      <LoadingTransition loading={false} fallback={<div>Skeleton</div>}>
        <div>Already cached</div>
      </LoadingTransition>,
    );

    expect(screen.getByText("Already cached")).toBeTruthy();
    expect(calls).toHaveLength(0);
  });

  it("skips animation when prefers-reduced-motion is reduce", () => {
    stubMotion(true);
    document.documentElement.style.setProperty("--motion-content", "160ms");
    const { calls } = mockAnimations();

    const { container, rerender } = render(
      <LoadingTransition loading fallback={<div>Skeleton</div>}>
        <div>Loaded</div>
      </LoadingTransition>,
    );

    rerender(
      <LoadingTransition loading={false} fallback={<div>Skeleton</div>}>
        <div>Loaded</div>
      </LoadingTransition>,
    );

    expect(screen.getByText("Loaded")).toBeTruthy();
    expect(calls).toHaveLength(0);
    expect(container.querySelector(".loading-transition-snapshot")).toBeNull();
  });

  it("cancels an active crossfade if loading resumes before completion", () => {
    stubMotion(false);
    document.documentElement.style.setProperty("--motion-content", "240ms");
    const { calls } = mockAnimations();

    const { container, rerender } = render(
      <LoadingTransition loading fallback={<div>Skeleton</div>}>
        <div>Loaded</div>
      </LoadingTransition>,
    );
    rerender(
      <LoadingTransition loading={false} fallback={<div>Skeleton</div>}>
        <div>Loaded</div>
      </LoadingTransition>,
    );
    expect(calls).toHaveLength(2);

    rerender(
      <LoadingTransition loading fallback={<div>Skeleton</div>}>
        <div>Loaded</div>
      </LoadingTransition>,
    );

    expect(calls[0].cancel).toHaveBeenCalledTimes(1);
    expect(calls[1].cancel).toHaveBeenCalledTimes(1);
    expect(container.querySelector(".loading-transition-snapshot")).toBeNull();
  });
});
