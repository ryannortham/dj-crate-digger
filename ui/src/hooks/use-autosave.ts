import { useEffect, useState, useSyncExternalStore } from "react";
import { getDraft } from "@/lib/autosave";
import type { SettingValue } from "@/lib/types";

export function useAutosave(
  key: string,
  initial: SettingValue,
  write: (value: SettingValue) => Promise<SettingValue>,
) {
  const [draft] = useState(() => getDraft(key, initial, write));
  const snapshot = useSyncExternalStore(draft.subscribe, draft.getSnapshot);
  useEffect(
    () => () => {
      void draft.flush();
    },
    [draft],
  );
  return { ...snapshot, edit: draft.edit.bind(draft), flush: draft.flush };
}
