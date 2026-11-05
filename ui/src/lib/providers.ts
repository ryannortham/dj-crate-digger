const providerLabels: Record<string, string> = {
  tidal: "Tidal",
  beatport: "Beatport",
  soundcloud: "SoundCloud",
};

export function providerLabel(provider: string, label?: string) {
  return label || providerLabels[provider] || provider;
}
