// Only the verified artwork and player origins are rendered as embedded content.
export function artworkUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "resources.tidal.com" &&
      !url.username && !url.password && !url.port ? url.href : null;
  } catch { return null; }
}
export function embedUrl(value) {
  try {
    const url = new URL(value);
    return url.origin === "https://embed.tidal.com" &&
      /^\/tracks\/\d+$/.test(url.pathname) && !url.search && !url.hash &&
      !url.username && !url.password ? url.href : null;
  } catch { return null; }
}
// Retry only another rendition of the same saved provider image, never a new search.
export function artworkSources(value) {
  const safe = artworkUrl(value);
  if (!safe) return [];
  const url = new URL(safe);
  const sources = [safe];
  if (/\/320x320\.jpg$/.test(url.pathname)) {
    url.pathname = url.pathname.replace(/320x320\.jpg$/, "160x160.jpg");
    sources.push(url.href);
  }
  return sources;
}
const imageResults = new Map();
export function artwork(name, url, className = "") {
  const box = document.createElement("span");
  box.className = `artwork ${className}`;
  box.setAttribute("aria-hidden", "true");
  const initials = document.createElement("span");
  initials.textContent = (name || "?").trim().split(/\s+/).slice(0, 2).map(x => x[0]).join("").toUpperCase();
  box.append(initials);
  // Stable, recognisable placeholders stay visible while the real image loads.
  let hash = 0;
  for (const char of name || "?") hash = ((hash * 31) + char.charCodeAt(0)) | 0;
  box.style.setProperty("--art-hue", String((hash >>> 0) % 360));
  box.dataset.artwork = "missing";
  box.title = "No verified artwork available";
  const sources = artworkSources(url);
  const cached = imageResults.get(sources[0]);
  if (cached?.failedAt && Date.now() - cached.failedAt < 60000) return box;
  if (sources.length) {
    const image = document.createElement("img");
    image.alt = "";
    image.loading = "lazy";
    image.decoding = "async";
    image.referrerPolicy = "no-referrer";
    const attempts = cached?.url ? [cached.url, ...sources.filter(src => src !== cached.url)] : sources;
    let index = 0;
    box.dataset.artwork = "loading";
    image.onload = () => {
      box.dataset.artwork = "ready";
      box.title = "";
      imageResults.set(sources[0], { url: attempts[index] });
    };
    image.onerror = () => {
      if (++index < attempts.length) {
        image.src = attempts[index];
        return;
      }
      imageResults.set(sources[0], { failedAt: Date.now() });
      box.dataset.artwork = "unavailable";
      box.title = "Artwork temporarily unavailable";
      image.remove();
    };
    image.src = attempts[0];
    box.append(image);
  }
  return box;
}
export function cover(item, className = "") {
  return artwork(item.title, (item.links || item.facts?.links || []).find(link => artworkUrl(link.artwork_url))?.artwork_url, className);
}
export function portrait(person, className = "") {
  return artwork(person.name, (person.artwork || []).find(image => artworkUrl(image.url))?.url, `portrait ${className}`);
}
