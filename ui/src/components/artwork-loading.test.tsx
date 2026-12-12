import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { Artwork } from "./artwork";

afterEach(cleanup);
it("keeps the overlay through image download and removes it on load", () => {
  const view = render(<Artwork name="Cover" pending />);
  expect(view.container.querySelector(".artwork-spinner")).not.toBeNull();
  view.rerender(<Artwork name="Cover" pending={false} />);
  expect(view.container.querySelector(".artwork-spinner")).toBeNull();
  view.rerender(
    <Artwork
      key="download"
      name="Cover"
      url="https://resources.tidal.com/images/download/320x320.jpg"
    />,
  );
  expect(view.container.querySelector(".artwork-spinner")).not.toBeNull();
  fireEvent.load(view.container.querySelector("img")!);
  expect(view.container.querySelector(".artwork-spinner")).toBeNull();
  expect(
    view.container.querySelector(".artwork")?.getAttribute("data-artwork"),
  ).toBe("ready");
});
it("keeps spinning through the fallback rendition, then stops on a failed download", () => {
  const view = render(
    <Artwork
      name="Broken"
      pending
      url="https://resources.tidal.com/images/broken/320x320.jpg"
    />,
  );
  fireEvent.error(view.container.querySelector("img")!);
  expect(view.container.querySelector("img")?.getAttribute("src")).toContain(
    "160x160.jpg",
  );
  expect(view.container.querySelector(".artwork-spinner")).not.toBeNull();
  fireEvent.error(view.container.querySelector("img")!);
  expect(view.container.querySelector(".artwork-spinner")).toBeNull();
  expect(
    view.container.querySelector(".artwork")?.getAttribute("data-artwork"),
  ).toBe("missing");
});

it("uses the same cover at the smaller size when its first rendition fails", () => {
  const url = "https://resources.tidal.com/images/recover/320x320.jpg";
  const { container } = render(<Artwork name="Recover" url={url} />);
  expect(container.querySelector("img")).toHaveAttribute("src", url);
  fireEvent.error(container.querySelector("img")!);
  const fallback = container.querySelector("img")!;
  expect(fallback).toHaveAttribute("src", url.replace("320x320", "160x160"));
  fireEvent.load(fallback);
  expect(container.querySelector(".artwork")).toHaveAttribute(
    "data-artwork",
    "ready",
  );
  expect(container.querySelector(".artwork-spinner")).toBeNull();
});
