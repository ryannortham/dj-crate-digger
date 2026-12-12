import { authHeaders, expireAuth, hasOwnerSession, authEpoch } from "./auth";
import { QueryClient } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false, staleTime: 30_000 },
    mutations: { retry: false },
  },
});

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export async function apiResponse(
  path: string,
  options: RequestInit = {},
): Promise<Response> {
  if (!hasOwnerSession()) throw new ApiError("Sign in to continue.", 401);
  const epoch = authEpoch();
  const request = () =>
    fetch(path, {
      credentials: "same-origin",
      ...options,
      headers: {
        "X-Crate-Digger-Web": "1",
        ...authHeaders(),
        "Content-Type": "application/json",
        ...options.headers,
      },
    });
  const response = await request();
  if (epoch !== authEpoch())
    throw new ApiError("This request belongs to a previous session.", 401);
  if (response.status === 401) {
    expireAuth();
    throw new ApiError("Sign in to continue.", 401);
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const detail: unknown =
      body && typeof body === "object" && "detail" in body ? body.detail : null;
    if (
      response.status === 422 &&
      Array.isArray(detail) &&
      /^\/api\/people\/(history|search)\?/.test(path) &&
      detail.some((item: unknown) => {
        if (!item || typeof item !== "object" || !("loc" in item)) return false;
        return (
          Array.isArray(item.loc) &&
          item.loc[0] === "path" &&
          item.loc[1] === "person_id"
        );
      })
    )
      throw new Error(
        "Restart Crate Digger to finish this update, then refresh the page.",
      );
    throw new ApiError(
      response.status === 409
        ? "Another task is running. Wait for it to finish, then try again."
        : [422, 502].includes(response.status)
          ? (typeof detail === "string"
              ? detail
              : Array.isArray(detail)
                ? detail
                    .map((item: unknown) =>
                      item &&
                      typeof item === "object" &&
                      "msg" in item &&
                      typeof item.msg === "string"
                        ? item.msg
                        : "",
                    )
                    .filter(Boolean)
                    .join("; ")
                : "") || "Check the values and try again."
          : "The request could not be completed. Try again or check Settings → Activity.",
      response.status,
    );
  }
  return response;
}
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await apiResponse(path, options);
  try {
    return (await response.json()) as T;
  } catch (error) {
    if ((error as Error)?.name !== "SyntaxError") throw error;
    throw new ApiError("Invalid response.", response.status);
  }
}
export const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
});
export function readStorage(key: string, fallback = "") {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}
export function writeStorage(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* The app also works without browser storage. */
  }
}
