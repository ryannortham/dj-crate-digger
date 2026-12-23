import { useCallback, useEffect, useRef, useState } from "react";
import type { PreparedDig, Run } from "@/lib/types";

// The phone and desktop shells mount different workspaces. Keep the submitted
// batch and its results for the whole visit, even as the live draft advances.
export function useDigVisit(active: boolean) {
  const deck = useRef<{ refresh: (() => Promise<void>) | null }>(null);
  const [passedHere, setPassedHere] = useState<Set<number>>(new Set());
  const [activeDraft, setActiveDraft] = useState<PreparedDig | null>(null);
  const [finished, setFinished] = useState<Run | null>(null);
  const [sections, setSections] = useState(["Recommended tracks"]);
  const clear = useCallback(() => {
    setPassedHere(new Set());
    setActiveDraft(null);
    setFinished(null);
    setSections(["Recommended tracks"]);
  }, []);
  useEffect(() => {
    if (!active && (activeDraft || passedHere.size)) clear();
  }, [active, activeDraft, passedHere.size, clear]);
  return {
    deck,
    passedHere,
    setPassedHere,
    activeDraft,
    setActiveDraft,
    finished,
    setFinished,
    sections,
    setSections,
    clear,
  };
}
