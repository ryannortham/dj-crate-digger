import { api, json, queryClient } from "./api";
import type { Affinities, AffinityRole } from "./types";

export class AffinityEditor {
  private listeners = new Set<() => void>();
  private operation?: {
    role: AffinityRole;
    direction: number;
    operation_id: string;
  };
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
    if (!this.operation) this.update({ saved });
  }
  async step(role: AffinityRole, direction: -1 | 1) {
    if (this.operation) return;
    this.operation = {
      role,
      direction,
      operation_id:
        crypto.randomUUID?.() ||
        `${Date.now()}-${Math.random().toString(36).slice(2)}`,
    };
    const saved = this.state.saved;
    const field = saved.display_roles ? "display_roles" : "roles";
    const roles = saved[field]!;
    const value = Math.min(1, Math.max(-1, roles[role].value + direction / 10));
    this.update({
      saved: {
        ...saved,
        [field]: { ...roles, [role]: { ...roles[role], value } },
      },
    });
    await this.retry();
  }
  retry = async () => {
    if (!this.operation || this.state.saving) return;
    this.update({ saving: true, error: "" });
    const id = this.state.saved.person_id;
    const operation = this.operation;
    try {
      let saved: Affinities;
      try {
        saved = await api<Affinities>(
          `/api/affinities/${id}/step`,
          json("POST", operation),
        );
      } catch (error) {
        saved = await api<Affinities>(
          `/api/affinities/${id}?operation_id=${operation.operation_id}`,
        );
        if (!saved.applied) throw error;
      }
      this.operation = undefined;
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
