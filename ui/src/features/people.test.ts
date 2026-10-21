import { expect, it } from "vitest";
import { addParams, preferenceRequest } from "./people";
it.each(["dj", "producer", "remixer"] as const)(
  "scopes %s preferences independently",
  (role) => {
    const [path, request] = preferenceRequest("A & B", role, "more");
    expect(path).toBe("/api/prefs");
    expect(JSON.parse(request.body as string)).toEqual({
      name: "A & B",
      role,
      preference: "more",
    });
  },
);
it("Normal deletes only the named role", () => {
  const [path, request] = preferenceRequest("A & B", "dj", "");
  expect(request.method).toBe("DELETE");
  expect(new URL(path, "https://test").searchParams.get("name")).toBe("A & B");
  expect(path).toContain("role=dj");
});
it("rejects unknown preference levels", () =>
  expect(() => preferenceRequest("A", "dj", "invalid")).toThrow());
it("submits unambiguous tracklist sources", () => {
  expect(addParams("https://example.test/set", "", "")).toEqual({
    url: "https://example.test/set",
  });
  expect(addParams("", " A - B ", "Set")).toEqual({
    text: "A - B",
    title: "Set",
  });
  expect(() => addParams("https://example.test", "A - B", "")).toThrow();
  expect(() => addParams("", "", "")).toThrow();
  expect(() => addParams("javascript:alert(1)", "", "")).toThrow();
});
