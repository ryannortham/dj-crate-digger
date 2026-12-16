import type { Link } from "./types";

const providerLabels: Record<string, string> = {
  tidal: "Tidal",
  beatport: "Beatport",
  soundcloud: "SoundCloud",
};

export function providerLabel(provider: string, label?: string) {
  return label || providerLabels[provider] || provider;
}

// Legacy responses predate playback_mode. An explicit null always disables playback.
const legacyModes = new Map([["tidal", "full"]]);
export function canPlay(link: Link) {
  return link.playback_mode === undefined
    ? legacyModes.has(link.provider)
    : !!link.playback_mode;
}

export function providerLinksFor(links: Link[]) {
  const byProvider = new Map<string, Link>();
  for (const link of links) {
    if (link.url && !byProvider.has(link.provider))
      byProvider.set(link.provider, link);
  }
  // Keep the existing display order, then include newly registered providers.
  return [
    ...new Set([...Object.keys(providerLabels), ...byProvider.keys()]),
  ].flatMap((name) => byProvider.get(name) ?? []);
}
