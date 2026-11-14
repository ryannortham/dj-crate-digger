import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { CollectionHosts } from "./collection-hosts";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function mount(local = false, installers: string[] = []) {
  const host = {
    id: local ? "host-migrate" : "host-test",
    label: "Laptop",
    address: "https://native.local",
    status: "registered",
    error: null,
    collections: [
      {
        collection_id: "library",
        label: "Music",
        available: true,
        error: null,
      },
    ],
    instances: [],
    certificate_expiring: false,
  };
  const fetch = vi.fn<typeof window.fetch>().mockImplementation(
    async () =>
      new Response(
        JSON.stringify({
          hosts: [host],
          installers,
          local_collections: local ? ["rekordbox"] : [],
        }),
      ),
  );
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={client}>
      <CollectionHosts />
    </QueryClientProvider>,
  );
  return { fetch, view };
}

it("requires a successful test before saving and retains address drafts across navigation", async () => {
  const { fetch, view } = mount();
  const address = await screen.findByLabelText("Address for Laptop");
  fireEvent.change(address, { target: { value: "https://my-laptop:8743" } });
  fireEvent.click(screen.getByRole("checkbox"));
  expect(
    screen.getByRole("button", { name: "Save selected libraries" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Test" }));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Save selected libraries" }),
    ).toBeEnabled(),
  );
  expect(
    fetch.mock.calls.some(
      ([url, options]) =>
        typeof url === "string" &&
        url.endsWith("/test") &&
        (JSON.parse(options!.body as string) as { address: string }).address ===
          "https://my-laptop:8743",
    ),
  ).toBe(true);
  view.unmount();
  mount();
  expect(await screen.findByLabelText("Address for Laptop")).toHaveValue(
    "https://my-laptop:8743",
  );
});

it("requires an explicit separate-library choice when a local collection exists", async () => {
  mount(true);
  await screen.findByText("Laptop");
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Test" }));
  await screen.findByText("Connection verified. Choose libraries, then save.");
  expect(
    screen.getByRole("button", { name: "Save selected libraries" }),
  ).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Local collection to migrate"), {
    target: { value: "" },
  });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Save selected libraries" }),
    ).toBeEnabled(),
  );
});

it("offers the supplied Mac architectures with authenticated checksum links", async () => {
  mount(false, ["macos-arm64", "macos-x86_64"]);
  expect(
    await screen.findByRole("link", { name: "Download Mac (Apple silicon)" }),
  ).toHaveAttribute("href", "/api/collection-hosts/installers/macos-arm64");
  expect(
    screen.getByRole("link", { name: "Download Mac (Intel)" }),
  ).toHaveAttribute("href", "/api/collection-hosts/installers/macos-x86_64");
  expect(
    screen.getByRole("link", { name: "Checksum for Mac (Apple silicon)" }),
  ).toHaveAttribute(
    "href",
    "/api/collection-hosts/installers/macos-arm64?checksum=true",
  );
  expect(screen.queryByText("Download Windows")).not.toBeInTheDocument();
});
