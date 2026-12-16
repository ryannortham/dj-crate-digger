import {
  getShaderColorFromString,
  type MeshGradientUniforms,
} from "@paper-design/shaders";
import { DefaultGenerator } from "@vibrant/generator-default";
import { MMCQ } from "@vibrant/quantizer-mmcq";

type Palette = MeshGradientUniforms["u_colors"];
export const preset = ["#626262", "#414141", "#858585", "#b5b5b5"].map(
  getShaderColorFromString,
);

export async function coverPalette(
  pixels: Uint8ClampedArray | null,
  dark: boolean,
): Promise<Palette> {
  if (!pixels || !CSS.supports("color", "oklch(from red 0.5 min(0.2, c) h)"))
    return preset;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 1;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return preset;
  // Ignore tiny accents and compression noise. A grey has no meaningful hue:
  // forcing its chroma up would turn the browser's default hue into pink.
  const swatches = MMCQ(pixels, { colorCount: 32 });
  const colours = swatches.filter(
    ({ rgb, population }) =>
      population >= (pixels.length / 4) * 0.015 &&
      Math.max(...rgb) - Math.min(...rgb) > 16,
  );
  const { Muted, DarkMuted, Vibrant } = colours.length
    ? await DefaultGenerator(colours)
    : {};
  // Vibrant synthesises missing swatches. Only use colours present on the cover.
  const main =
    [Muted, Vibrant, DarkMuted].find((s) => s?.population) ??
    colours.sort((a, b) => b.population - a.population)[0];
  const tone = (
    hex: string | undefined,
    lightness: number,
    chroma: number,
  ): Palette[number] => {
    ctx.fillStyle = hex
      ? `oklch(from ${hex} ${lightness} min(${chroma}, calc(c * 1.6)) h)`
      : `oklch(${lightness} 0 0)`;
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
    return [r / 255, g / 255, b / 255, 1];
  };
  return [
    tone(
      DarkMuted?.population ? DarkMuted.hex : main?.hex,
      dark ? 0.49 : 0.79,
      0.168,
    ),
    tone(
      Vibrant?.population ? Vibrant.hex : main?.hex,
      dark ? 0.38 : 0.64,
      0.2,
    ),
    tone(main?.hex, dark ? 0.57 : 0.735, 0.218),
    tone(main?.hex, dark ? 0.756 : 0.899, 0.119),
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
