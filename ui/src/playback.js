// One audio element stays mounted while its controls move between layouts.
export function createPlayback(api) {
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
  play.textContent = "Play";
  const seek = document.createElement("input");
  seek.type = "range"; seek.min = "0"; seek.max = "0"; seek.step = "0.1"; seek.value = "0";
  seek.setAttribute("aria-label", "Playback position"); seek.disabled = true;
  const time = document.createElement("span");
  const volumeLabel = document.createElement("label");
  volumeLabel.textContent = "Volume";
  const volume = document.createElement("input");
  volume.type = "range"; volume.min = "0"; volume.max = "1"; volume.step = "0.05";
  volume.value = "0.7"; audio.volume = 0.7;
  volumeLabel.append(volume);
  const status = document.createElement("p");
  status.className = "muted"; status.setAttribute("role", "status");
  root.append(label, play, seek, time, volumeLabel, status);
  let track = null, generation = 0, loading = false;
  const stamp = value => `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, "0")}`;
  function update() {
    const duration = Number.isFinite(audio.duration) ? audio.duration : 0;
    seek.max = String(duration); seek.value = String(audio.currentTime || 0); seek.disabled = !duration;
    time.textContent = `${stamp(audio.currentTime || 0)} / ${stamp(duration)}`;
    play.textContent = loading ? "Loading…" : audio.paused ? "Play" : "Pause";
    play.disabled = loading;
  }
  function stop() {
    generation++; loading = false; audio.pause(); audio.removeAttribute("src"); audio.load();
    status.textContent = ""; update();
  }
  play.onclick = async () => {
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
  seek.oninput = () => { audio.currentTime = Number(seek.value); };
  volume.oninput = () => { audio.volume = Number(volume.value); };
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
    select(item) {
      if (track === item.track_id) return;
      stop(); track = item.track_id; label.textContent = `Tidal · ${item.title}`;
    },
    clear() { stop(); track = null; root.remove(); },
  };
}
