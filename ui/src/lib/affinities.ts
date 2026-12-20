import { api, json, queryClient } from "./api";
import type { Affinities, AffinityRole } from "./types";

export class AffinityEditor {
  private listeners = new Set<() => void>();
  private pending = new Map<AffinityRole, number>();
  private state: { saved: Affinities; saving: boolean; error: string };
  constructor(saved: Affinities) {
    this.state = { saved, saving: false, error: "" };
  }
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  getSnapshot = () => this.state;
  private update(change: Partial<typeof this.state>) {
    this.state = { ...this.state, ...change };
    this.listeners.forEach((listener) => listener());
  }
  reconcile(saved: Affinities) {
    if (!this.pending.size) this.update({ saved });
  }
  setValue(role: AffinityRole, value: number) {
    const { saved } = this.state;
    const current = saved.roles[role];
    const adjustment = value - current.automatic;
    // Keep only the latest target per role while a previous save is in flight.
    this.pending.set(role, adjustment);
    this.update({
      saved: {
        ...saved,
        roles: {
          ...saved.roles,
          [role]: { ...current, value, adjustment },
        },
      },
    });
    return this.retry();
  }
  retry = async () => {
    if (!this.pending.size || this.state.saving) return;
    this.update({ saving: true, error: "" });
    const id = this.state.saved.person_id;
    const path = `/api/affinities/${id}`;
    try {
      let saved = this.state.saved;
      while (this.pending.size) {
        const [role, adjustment] = this.pending.entries().next().value!;
        try {
          saved = await api<Affinities>(
            path,
            json("PUT", { role, adjustment }),
          );
        } catch (error) {
          // A lost response can follow a successful write. PUT is safe to repeat.
          saved = await api<Affinities>(path);
          if (
            saved.roles[role].adjustment !== adjustment &&
            this.pending.get(role) === adjustment
          )
            throw error;
        }
        if (this.pending.get(role) === adjustment) this.pending.delete(role);
      }
      this.update({ saved, saving: false, error: "" });
      queryClient.setQueryData(["affinities", id], saved);
      void queryClient.invalidateQueries({ queryKey: ["library"] });
      void queryClient.invalidateQueries({ queryKey: ["track"] });
    } catch (error) {
      this.update({ saving: false, error: (error as Error).message });
    }
  };
}

// In-flight saves and uncertain retries survive navigation and component unmounting.
export const affinityEditors = new Map<number, AffinityEditor>();
export function affinityEditor(saved: Affinities) {
  if (!affinityEditors.has(saved.person_id))
    affinityEditors.set(saved.person_id, new AffinityEditor(saved));
  return affinityEditors.get(saved.person_id)!;
}
