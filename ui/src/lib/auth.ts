export interface AuthState {
  configured: boolean;
  authenticated: boolean;
  username?: string;
  csrf: string;
  expires?: number | null;
  legacy_key_ignored?: boolean;
}
declare global {
  interface Window {
    crateDiggerOwnerState?: Promise<Response | null>;
  }
}

export async function initialOwnerState(): Promise<AuthState> {
  const pending = window.crateDiggerOwnerState;
  delete window.crateDiggerOwnerState;
  const response = await pending;
  return response?.ok
    ? (response.json() as Promise<AuthState>)
    : authRequest<AuthState>("state");
}

let csrf = "";
let authenticated = true;
let epoch = 0;
export const authEpoch = () => epoch;
export const authHeaders = () => ({ "X-CSRF-Token": csrf });
export const hasOwnerSession = () => authenticated;
export function setAuth(state: AuthState) {
  if (authenticated !== state.authenticated) epoch += 1;
  csrf = state.csrf;
  authenticated = state.authenticated;
}
export function expireAuth() {
  epoch += 1;
  authenticated = false;
  window.dispatchEvent(new Event("owner-expired"));
}
export async function authRequest<T>(
  path: string,
  body?: unknown,
  method = "POST",
): Promise<T> {
  const response = await fetch(`/api/auth/${path}`, {
    credentials: "same-origin",
    cache: "no-store",
    method: body === undefined && method === "POST" ? "GET" : method,
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data: unknown = await response.json();
  const detail =
    data && typeof data === "object" && "detail" in data ? data.detail : null;
  if (!response.ok)
    throw new Error(
      typeof detail === "string" ? detail : "Check the values and try again.",
    );
  return data as T;
}
export function broadcastLogout() {
  epoch += 1;
  authenticated = false;
  window.dispatchEvent(new Event("owner-logout"));
  try {
    localStorage.setItem("crate-digger-logout", crypto.randomUUID());
  } catch {
    /* Optional storage. */
  }
}
