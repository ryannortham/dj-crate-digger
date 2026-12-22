import type { MeshGradientUniforms } from "@paper-design/shaders";

type Palette = MeshGradientUniforms["u_colors"];

// The app can use the palette without loading the mobile WebGL renderer.
function grey(value: number): Palette[number] {
  const channel = value / 255;
  return [channel, channel, channel, 1];
}
export const preset = [0x62, 0x41, 0x85, 0xb5].map(grey);
const lightPreset = [0xc4, 0x96, 0xdc, 0xef].map(grey);

export function rgb([r, g, b]: Palette[number]) {
  return `rgb(${r * 255} ${g * 255} ${b * 255})`;
}

type Hue = { degrees: number; chroma: number; count: number };

const radians = Math.PI / 180;
const linear = Array.from({ length: 256 }, (_, i) => {
  const x = i / 255;
  return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
});

// Standard sRGB -> OKLab transform. Group shadows and highlights by hue,
// ignoring lightness until we build the gradient for the current theme.
function histogram(pixels: Uint8ClampedArray) {
  const bins = Array.from({ length: 360 }, (_, degrees) => ({
    degrees,
    chroma: 0,
    count: 0,
  }));
  let opaque = 0;
  let neutral = 0;
  let brightness = 0;
  for (let i = 0; i < pixels.length; i += 4) {
    if (pixels[i + 3] < 128) continue;
    const high = Math.max(pixels[i], pixels[i + 1], pixels[i + 2]);
    const low = Math.min(pixels[i], pixels[i + 1], pixels[i + 2]);
    opaque++;
    const r = linear[pixels[i]];
    const g = linear[pixels[i + 1]];
    const b = linear[pixels[i + 2]];
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
    const labB = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
    const chroma = Math.hypot(a, labB);
    // Near-grey pixels have unstable hues.
    if (high - low <= 16 || chroma < 0.025) {
      neutral++;
      brightness += (high + low) / (2 * 255);
      continue;
    }
    const bin = bins[(Math.round(Math.atan2(labB, a) / radians) + 360) % 360];
    bin.count++;
    bin.chroma += chroma;
  }
  return { bins, opaque, neutral, brightness };
}

function distance(a: number, b: number) {
  const delta = Math.abs(a - b);
  return Math.min(delta, 360 - delta);
}

// Slide a 45° window around the hue circle, including across red's wrap.
// Use the median occupied degree so we never invent a hue between two peaks.
function strongest(bins: Hue[], minimum: number, main?: Hue) {
  let best: Hue | undefined;
  let bestScore = 0;
  for (let start = 0; start < 360; start += 5) {
    let count = 0;
    let chroma = 0;
    for (let i = start; i < start + 45; i++) {
      const bin = bins[i % 360];
      count += bin.count;
      chroma += bin.chroma;
    }
    if (count < minimum) continue;
    let halfway = count / 2;
    let degrees = start;
    while (halfway > bins[degrees % 360].count) {
      halfway -= bins[degrees % 360].count;
      degrees++;
    }
    degrees %= 360;
    chroma /= count;
    // Coverage drives the base. Give a smaller accent credit for contrast.
    const score = main
      ? Math.sqrt(count) *
        chroma *
        Math.sin((distance(main.degrees, degrees) * radians) / 2) ** 2
      : count * Math.sqrt(chroma);
    if (score > bestScore) {
      bestScore = score;
      best = { degrees, chroma, count };
    }
  }
  return best;
}

export function coverPalette(pixels: Uint8ClampedArray | null, dark: boolean) {
  const fallback = () => ({
    mesh: dark ? preset : lightPreset,
    control: tone(undefined, dark ? 0.66 : 0.43, 0.23),
    highlights: null,
  });
  if (!pixels?.length) return fallback();
  const { bins, opaque, neutral, brightness } = histogram(pixels);
  if (!opaque) return fallback();
  const minimum = opaque * 0.015;
  const strongestColour = strongest(bins, minimum);

  // A black or white sleeve with coloured lettering should keep its neutral
  // ground. Vary the grey range with the paper's brightness in each theme.
  const neutralBase = !strongestColour || neutral >= opaque * 0.6;
  const main = neutralBase ? undefined : strongestColour;
  let accent = neutralBase ? strongestColour : undefined;
  if (main) {
    for (const bin of bins) {
      if (distance(main.degrees, bin.degrees) < 55) {
        bin.count = bin.chroma = 0;
      }
    }
    accent = strongest(bins, minimum, main);
  }

  const [shadow, highlight] = lightnessRange(
    dark,
    main,
    neutral ? brightness / neutral : 0.5,
  );
  const selected = accent ?? main;
  const tones = {
    dark: tone(selected, 0.66, 0.23),
    light: tone(selected, 0.43, 0.23),
  };
  const control = dark ? tones.dark : tones.light;
  // Faint tints work on the mesh and waveform but blend into inactive controls.
  // Check the sampled OKLab chroma before boosting it, for both themes.
  const highlights = selected && selected.chroma >= 0.05 ? tones : null;
  // With the mesh anchored at the sleeve, the last point leads about 15%
  // of the exposed background over a minute at typical phone sizes.
  const mesh: Palette = [
    tone(main, shadow + (highlight - shadow) * 0.48, 0.21),
    tone(main, shadow, 0.21),
    tone(main, highlight, 0.2),
    accent
      ? tone(accent, dark ? 0.66 : 0.59, 0.23)
      : tone(main, shadow + (highlight - shadow) * 0.75, 0.19),
  ];
  return { mesh, control, highlights };
}

function lightnessRange(dark: boolean, main: Hue | undefined, paper: number) {
  if (main) return dark ? [0.46, 0.86] : [0.66, 0.92];
  return dark
    ? [0.18 + 0.24 * paper, 0.55 + 0.27 * paper]
    : [0.5 + 0.2 * paper, 0.84 + 0.14 * paper];
}

function srgb(x: number) {
  return x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055;
}

// OKLab -> linear sRGB. Reduce chroma to fit the display gamut at the
// requested lightness. Clipping individual channels can shift the hue.
function tone(
  hue: Hue | undefined,
  lightness: number,
  limit: number,
): Palette[number] {
  const angle = (hue?.degrees ?? 0) * radians;
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  let chroma = Math.min(limit, (hue?.chroma ?? 0) * 2.3);
  while (chroma > 0.001) {
    const a = chroma * cos;
    const b = chroma * sin;
    const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
    const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
    const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;
    const red = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s;
    const green = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s;
    const blue = -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s;
    if (Math.min(red, green, blue) >= 0 && Math.max(red, green, blue) <= 1)
      return [srgb(red), srgb(green), srgb(blue), 1];
    chroma *= 0.9;
  }
  const grey = srgb(lightness ** 3);
  return [grey, grey, grey, 1];
}

export function blendPalette(from: Palette, to: Palette, t: number): Palette {
  return from.map(([r, g, b], i) => [
    r + (to[i][0] - r) * t,
    g + (to[i][1] - g) * t,
    b + (to[i][2] - b) * t,
    1,
  ]);
}
