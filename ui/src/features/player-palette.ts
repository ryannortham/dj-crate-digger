import {
  getShaderColorFromString,
  type MeshGradientUniforms,
} from "@paper-design/shaders";
import { DefaultGenerator } from "@vibrant/generator-default";
import { MMCQ } from "@vibrant/quantizer-mmcq";

type Palette = MeshGradientUniforms["u_colors"];
export const preset = ["#e0eaff", "#241d9a", "#f75092", "#9f50d3"].map(
  getShaderColorFromString,
);

export async function coverPalette(
  url: string | undefined,
  dark: boolean,
): Promise<Palette> {
  if (!url || !CSS.supports("color", "oklch(from red 0.5 0.2 h)"))
    return preset;
  // Keep the visible cover independent of whether its CDN allows pixel reads.
  const image = new Image();
  image.crossOrigin = "anonymous";
  image.referrerPolicy = "no-referrer";
  image.src = url;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 96;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return preset;
  ctx.drawImage(image, 0, 0, 96, 96);
  const pixels = ctx.getImageData(0, 0, 96, 96).data;
  const { Muted, DarkMuted, Vibrant } = await DefaultGenerator(
    MMCQ(pixels, { colorCount: 64 }),
  );
  const main = Muted ?? Vibrant ?? DarkMuted;
  if (!main) return preset;
  const tone = (
    hex: string,
    lightness: number,
    chroma: number,
  ): Palette[number] => {
    ctx.fillStyle = `oklch(from ${hex} ${lightness} ${chroma} h)`;
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
    return [r / 255, g / 255, b / 255, 1];
  };
  return [
    tone((DarkMuted ?? main).hex, dark ? 0.49 : 0.79, 0.168),
    tone((Vibrant ?? main).hex, dark ? 0.38 : 0.64, 0.2),
    tone(main.hex, dark ? 0.57 : 0.735, 0.218),
    tone(main.hex, dark ? 0.756 : 0.899, 0.119),
  ];
}

export function blendPalette(from: Palette, to: Palette, t: number): Palette {
  return from.map(([r, g, b], i) => [
    r + (to[i][0] - r) * t,
    g + (to[i][1] - g) * t,
    b + (to[i][2] - b) * t,
    1,
  ]);
}
