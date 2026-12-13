import { useMedia } from "./use-media";

// A landscape phone can be wider than a portrait tablet.
export const mobileQuery =
  "(max-width: 850px), (max-width: 1100px) and (max-height: 540px) and (pointer: coarse)";
export const useMobile = () => useMedia(mobileQuery);
