import type { SettingValue } from "./types";

interface Snapshot {
  value: SettingValue;
  saving: boolean;
  error: string;
}
let queue: Promise<unknown> = Promise.resolve();
export function serialise<T>(work: () => Promise<T>): Promise<T> {
  const result = queue.then(work);
  queue = result.catch(() => undefined);
  return result;
}

/** A draft outlives its field so navigation cannot discard an in-flight edit. */
export class Draft {
  private listeners = new Set<() => void>();
  private timer?: ReturnType<typeof setTimeout>;
  private pending?: Promise<boolean>;
  private stored: SettingValue;
  private dirty = false;
  private discarded = false;
  private uncertain = false;
  private snapshot: Snapshot;
  constructor(
    value: SettingValue,
    private write: (value: SettingValue) => Promise<SettingValue>,
  ) {
    this.stored = value;
    this.uncertain = false;
    this.snapshot = { value, saving: false, error: "" };
  }
  cancel() {
    clearTimeout(this.timer);
    this.dirty = false;
    this.discarded = true;
  }
  suspend() {
    clearTimeout(this.timer);
  }
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  getSnapshot = () => this.snapshot;
  private update(change: Partial<Snapshot>) {
    this.snapshot = { ...this.snapshot, ...change };
    this.listeners.forEach((listener) => listener());
  }
  edit(value: SettingValue, delay: number | null = 700) {
    clearTimeout(this.timer);
    this.dirty = true;
    this.update({ value, error: "" });
    if (delay !== null) this.timer = setTimeout(() => void this.flush(), delay);
  }
  flush = async (): Promise<boolean> => {
    clearTimeout(this.timer);
    if (this.pending) {
      if (!(await this.pending)) return false;
      return this.flush();
    }
    if (!this.dirty) return true;
    const sent = this.snapshot.value;
    if (sent === this.stored && !this.uncertain) {
      this.dirty = false;
      return true;
    }
    this.update({ saving: true, error: "" });
    this.pending = serialise(() => {
      if (this.discarded) throw new Error("Signed out");
      return this.write(sent);
    })
      .then((value) => {
        this.stored = value;
        this.uncertain = false;
        if (this.snapshot.value === sent) {
          this.dirty = false;
          this.update({ value });
        }
        this.update({ saving: false, error: "" });
        return true;
      })
      .catch((error: Error) => {
        this.uncertain = true;
        this.update({ saving: false, error: error.message });
        return false;
      });
    const success = await this.pending;
    this.pending = undefined;
    return success && this.dirty && this.snapshot.value !== sent
      ? this.flush()
      : success;
  };
}
export const drafts = new Map<string, Draft>();
export function getDraft(
  key: string,
  initial: SettingValue,
  write: (value: SettingValue) => Promise<SettingValue>,
) {
  if (!drafts.has(key)) drafts.set(key, new Draft(initial, write));
  return drafts.get(key)!;
}
export async function flushDrafts(prefix = "") {
  return (
    await Promise.all(
      [...drafts]
        .filter(([key]) => key.startsWith(prefix))
        .map(([, draft]) => draft.flush()),
    )
  ).every(Boolean);
}

export function clearDrafts() {
  drafts.forEach((draft) => draft.cancel());
  drafts.clear();
}

export function suspendDrafts() {
  drafts.forEach((draft) => draft.suspend());
}
