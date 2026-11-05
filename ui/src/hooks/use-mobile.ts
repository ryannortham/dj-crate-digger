import { useSyncExternalStore } from "react";
const media = window.matchMedia("(max-width: 850px)");
const subscribe = (listener: () => void) => {
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
};
export const useMobile = () =>
  useSyncExternalStore(subscribe, () => media.matches);
