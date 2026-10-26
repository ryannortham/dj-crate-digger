import { api, json } from "./api";
import type { PreparedDig, Verdict } from "./types";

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
