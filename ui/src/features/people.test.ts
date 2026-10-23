import { expect, it } from "vitest";
import { preferenceRequest } from "./people";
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
it("Neutral deletes only the named role", () => {
  const [path, request] = preferenceRequest("A & B", "dj", "");
  expect(request.method).toBe("DELETE");
  expect(new URL(path, "https://test").searchParams.get("name")).toBe("A & B");
  expect(path).toContain("role=dj");
});
it("rejects unknown preference levels", () =>
  expect(() => preferenceRequest("A", "dj", "invalid")).toThrow());
