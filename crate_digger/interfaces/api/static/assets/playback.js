// One audio element stays mounted while its controls move between layouts.
export function createPlayback(api, navigation = {}) {
  const audio = document.createElement("audio");
  audio.preload = "none";
  document.body.append(audio);
  const root = document.createElement("section");
  root.className = "audio-player";
  root.setAttribute("aria-label", "Track playback");
  const label = document.createElement("p");
  label.textContent = "Tidal";
  const play = document.createElement("button");
  play.type = "button";
  play.className = "transport-play";
  function symbol(button, name, path) {
    button.setAttribute("aria-label", name); button.title = name;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    const shape = document.createElementNS(svg.namespaceURI, "path");
    shape.setAttribute("d", path); svg.append(shape); button.replaceChildren(svg);
  }
  const previous = document.createElement("button"), next = document.createElement("button");
  previous.type = next.type = "button";
  previous.className = next.className = "transport-step";
  symbol(previous, "Previous track", "M6 5v14M18 5l-9 7 9 7z");
  symbol(next, "Next track", "M18 5v14M6 5l9 7-9 7z");
  previous.onclick = () => navigation.previous?.(); next.onclick = () => navigation.next?.();
  const transport = document.createElement("div"); transport.className = "transport";
  transport.append(previous, play, next);
  const seek = document.createElement("input");
  seek.type = "range"; seek.min = "0"; seek.max = "0"; seek.step = "0.1"; seek.value = "0";
  seek.setAttribute("aria-label", "Playback position"); seek.disabled = true;
  const time = document.createElement("span"); time.className = "elapsed";
  const durationText = document.createElement("span"); durationText.className = "duration";
  label.className = "sr-only";
  const status = document.createElement("p");
  status.className = "muted"; status.setAttribute("role", "status");
  status.className = "playback-status muted";
  root.append(label, transport, time, seek, durationText, status);
  let track = null, generation = 0, loading = false;
  const stamp = value => `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;
  function update() {
    const duration = Number.isFinite(audio.duration) ? audio.duration : 0;
    seek.max = String(duration); seek.value = String(audio.currentTime || 0); seek.disabled = !duration;
    time.textContent = stamp(audio.currentTime || 0); durationText.textContent = stamp(duration);
    seek.style.setProperty("--progress", `${duration ? audio.currentTime / duration * 100 : 0}%`);
    const name = loading ? "Loading…" : audio.paused ? "Play" : "Pause";
    if (play.getAttribute("aria-label") !== name)
      symbol(play, name, loading ? "M12 3v3m0 12v3M3 12h3m12 0h3M6 6l2 2m8 8 2 2M6 18l2-2M16 8l2-2" : audio.paused ? "M8 5l11 7-11 7z" : "M8 5v14M16 5v14");
    play.disabled = loading;
  }
  function stop() {
    generation++; loading = false; audio.pause(); audio.removeAttribute("src"); audio.load();
    status.textContent = ""; update();
  }
  async function start() {
    if (!audio.paused) { audio.pause(); return; }
    const version = generation;
    try {
      if (!audio.getAttribute("src") || audio.error) {
        loading = true; update(); status.textContent = "Connecting to Tidal…";
        const result = await api(`/api/tracks/${track}/playback`, { method: "POST" });
        if (version !== generation) return;
        // The server returns a local route, never a provider URL or account credential.
        const expected = `/api/tracks/${track}/playback`;
        if (result.url !== expected) throw new Error("Invalid playback response.");
        audio.src = expected;
      }
      await audio.play();
      if (version === generation) status.textContent = "";
    } catch (error) {
      if (version === generation) status.textContent = error.name === "NotAllowedError"
        ? "Press Play to allow audio in this browser." : error.message;
    } finally {
      if (version === generation) { loading = false; update(); }
    }
  };
  play.onclick = start;
  seek.oninput = () => { audio.currentTime = Number(seek.value); };
  for (const event of ["timeupdate", "durationchange", "play", "pause", "ended", "loadedmetadata"])
    audio.addEventListener(event, update);
  audio.addEventListener("error", () => {
    if (!audio.getAttribute("src")) return;
    status.textContent = "Playback stopped. Press Play to reconnect, or open this track in Tidal.";
    loading = false; update();
  });
  update();
  return {
    root,
    play: start,
    navigation(hasPrevious, hasNext) { previous.disabled = !hasPrevious; next.disabled = !hasNext; },
    select(item) {
      if (track === item.track_id) return;
      stop(); track = item.track_id; label.textContent = `Tidal · ${item.title}`;
    },
    clear() { stop(); track = null; root.remove(); },
  };
}
