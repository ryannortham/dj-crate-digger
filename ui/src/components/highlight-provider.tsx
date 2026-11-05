import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { readStorage, writeStorage } from "@/lib/api";

export const highlights = ["violet", "lime", "cyan", "pink", "amber"] as const;
type Highlight = (typeof highlights)[number];
const storageKey = "crate-digger-highlight";
const HighlightContext = createContext<{
  highlight: Highlight;
  setHighlight: (value: Highlight) => void;
}>({ highlight: "violet", setHighlight: () => {} });

export function HighlightProvider({ children }: { children: ReactNode }) {
  const [highlight, setHighlight] = useState<Highlight>(() => {
    const stored = readStorage(storageKey);
    return highlights.find((value) => value === stored) ?? "violet";
  });
  useEffect(() => {
    document.documentElement.dataset.highlight = highlight;
    writeStorage(storageKey, highlight);
  }, [highlight]);
  return (
    <HighlightContext.Provider value={{ highlight, setHighlight }}>
      {children}
    </HighlightContext.Provider>
  );
}

export function useHighlight() {
  return useContext(HighlightContext);
}
