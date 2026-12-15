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
