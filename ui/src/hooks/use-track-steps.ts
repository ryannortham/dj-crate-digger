import { createContext, useContext } from "react";

// The audio clock must not trigger renders in gesture and navigation consumers.
export const TrackSteps = createContext<{
  previous?: () => void;
  next?: () => void;
  direction: 1 | -1;
}>({ direction: 1 });

export function useTrackSteps() {
  return useContext(TrackSteps);
}
