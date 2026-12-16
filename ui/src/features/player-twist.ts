// The approved MeshGradient preset uses only the midrange, at 10% intensity.
const baseSwirl = 0.1;
const intensity = 0.1;

export function midrangeTwist(sampleRate: number, fftSize: number) {
  const start = Math.ceil((165 * fftSize) / sampleRate);
  const end = Math.ceil((2400 * fftSize) / sampleRate);
  let peak = 0.05;
  let level = 0;
  let body = 0;
  let phase = 0;
  return (spectrum: Float32Array, dt: number) => {
    let power = 0;
    for (let i = start; i < end; i++) power += 10 ** (spectrum[i] / 10);
    const energy = Math.sqrt(power);
    peak = Math.max(0.012, peak * Math.exp(-dt * 0.22), energy);
    const target = Math.max(0, (energy - 0.012 * 0.23) / peak);
    const smoothing = target > level ? 0.085 : 0.29;
    level += (target - level) * (1 - Math.exp(-dt / smoothing));
    body += (Math.min(1, 2.65 * level) - body) * (1 - Math.exp(-dt / 0.36));
    phase += dt;
    const twist = 0.92 * Math.sin(phase * 0.64) - 0.5 * Math.sin(phase * 1.19);
    return (
      baseSwirl +
      intensity * (0.235 * 1.04 * level ** 0.69 + 0.086 * body * twist)
    );
  };
}

function stopAddedTrack(event: MediaStreamTrackEvent) {
  event.track.stop();
}

type CapturableAudio = HTMLAudioElement & { captureStream?: () => MediaStream };

// Analyse a disposable copy. The native player stays connected to its output,
// even if Web Audio is unavailable, suspended or torn down on sheet dismissal.
export function followMidrange(
  audio: CapturableAudio,
  update: (swirl: number) => void,
) {
  const capture = audio.captureStream?.bind(audio);
  if (!capture || !window.AudioContext) return;
  let context: AudioContext | undefined;
  let stream: MediaStream | undefined;
  let frame = 0;
  function stop() {
    cancelAnimationFrame(frame);
    if (stream) {
      // A media element can add a new track to old captures on source changes.
      stream.onaddtrack = stopAddedTrack;
      stream.getTracks().forEach((track) => track.stop());
    }
    stream = undefined;
    void context?.close().catch(() => {});
    context = undefined;
  }
  const start = () => {
    if (document.hidden || audio.paused || audio.readyState < 2) return stop();
    if (stream?.active) return;
    stop();
    try {
      stream = capture();
      context = new AudioContext();
      const analyser = context.createAnalyser();
      analyser.fftSize = 2048;
      analyser.smoothingTimeConstant = 0.18;
      context.createMediaStreamSource(stream).connect(analyser);
      const spectrum = new Float32Array(analyser.frequencyBinCount);
      const twist = midrangeTwist(context.sampleRate, analyser.fftSize);
      let last = performance.now();
      function sample(now: number) {
        if (now - last >= 31) {
          analyser.getFloatFrequencyData(spectrum);
          update(twist(spectrum, Math.min(0.09, (now - last) / 1000)));
          last = now;
        }
        frame = requestAnimationFrame(sample);
      }
      frame = requestAnimationFrame(sample);
    } catch {
      stop();
    }
  };
  start();
  audio.addEventListener("playing", start);
  document.addEventListener("visibilitychange", start);
  return () => {
    audio.removeEventListener("playing", start);
    document.removeEventListener("visibilitychange", start);
    stop();
  };
}
