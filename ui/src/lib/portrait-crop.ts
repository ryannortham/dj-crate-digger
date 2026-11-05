import type { PortraitCrop } from "@/lib/types";

// Keep the normal cover scale and horizontal centre; detection only moves the crop vertically.
export function portraitPlacement(
  crop: PortraitCrop,
  width: number,
  height: number,
) {
  const renderedHeight = Math.max(height, width / crop.aspect);
  const overflow = renderedHeight - height;
  if (!crop.faces) return { objectPosition: "center 30%" };
  if (overflow <= 0) return { objectPosition: "center 50%" };

  const [, y0, , y1] = crop.region;
  const safeHeight = height * 0.85;
  // Centre the combined head region in the clear area above the bottom fade.
  const desiredTop =
    y0 === 0 ? 0 : safeHeight / 2 - ((y0 + y1) / 2) * renderedHeight;
  const top = Math.max(-overflow, Math.min(0, desiredTop));
  return { objectPosition: `center ${(-top / overflow) * 100}%` };
}
