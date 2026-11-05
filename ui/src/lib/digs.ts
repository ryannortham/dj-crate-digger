import { api, json, queryClient } from "./api";
import type { DigSelector, Person, PreparedDig, Verdict } from "./types";

export async function removeSelector(
  source: string,
  personId: number,
): Promise<PreparedDig> {
  const query = new URLSearchParams({ source });
  try {
    return await api<PreparedDig>(`/api/digs/selectors/${personId}?${query}`, {
      method: "DELETE",
    });
  } catch (error) {
    const saved = await api<PreparedDig>(`/api/digs?${query}`);
    const person = saved.selectors.find((row) => row.person_id === personId);
    if (!person?.removed || person.included) throw error;
    return saved;
  }
}

export async function saveSelectorReview(
  source: string,
  personId: number,
  verdict: Verdict | "clear",
): Promise<PreparedDig> {
  const query = new URLSearchParams({ source });
  try {
    return await api<PreparedDig>(
      `/api/digs/selectors/${personId}/review?${query}`,
      json("POST", { verdict }),
    );
  } catch (error) {
    // An HTTP failure can follow a committed write. Reconcile before rolling back.
    const saved = await api<PreparedDig>(`/api/digs?${query}`);
    const person = saved.selectors.find((row) => row.person_id === personId);
    if (
      !person ||
      (person.verdict ?? null) !== (verdict === "clear" ? null : verdict)
    )
      throw error;
    return saved;
  }
}

export const personKey = (person: Person) =>
  person.name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLocaleLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, "");
export const profileUrl = (person: Person) =>
  person.profile_url ||
  person.artwork?.find((image) => image.profile_url)?.profile_url;

export const isOnDeck = (person: DigSelector) =>
  person.included &&
  !person.removed &&
  (person.manual || person.in_batch !== false) &&
  (person.manual ||
    !!person.sets.length ||
    ["queued", "preparing", "failed", "blocked"].includes(person.status));

export function cacheDig(next: PreparedDig) {
  queryClient.setQueriesData<PreparedDig>({ queryKey: ["dig"] }, (old) =>
    old?.source === next.source ? next : old,
  );
  queryClient.setQueryData(["dig", next.source], next);
}
