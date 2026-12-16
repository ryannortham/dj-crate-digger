// A source swap destroys Chromium's native player, even on the same <audio>.
// Append the next AAC recording before the current one ends. The queue still
// owns selection; this object only maps its recordings to buffered media time.
const mime = 'audio/mp4; codecs="mp4a.40.2"';

export function supportsTimeline(codec?: string) {
  return (
    codec === "mp4a.40.2" &&
    typeof MediaSource !== "undefined" &&
    MediaSource.isTypeSupported(mime)
  );
}

// Convert progressive MP4 to fragments without decoding or re-encoding AAC.
// Deliver the first seconds while the rest of the recording downloads.
async function* fragments(
  stream: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  recording: Recording,
) {
  const { createFile, MP4BoxBuffer } = await import("mp4box");
  const file = createFile(true);
  const output: ArrayBuffer[] = [];
  let samples = 0,
    expected = 0,
    offset = 0;
  file.onError = () => {
    throw new Error("Invalid audio container.");
  };
  file.onReady = (info) => {
    const [track] = info.audioTracks;
    if (!track || track.codec !== "mp4a.40.2" || info.tracks.length !== 1)
      throw new Error("Unsupported audio track.");
    recording.duration = track.movie_duration / track.movie_timescale;
    expected = track.nb_samples;
    file.setSegmentOptions(track.id, null, { nbSamples: 128 });
    output.push(file.initializeSegmentation().buffer);
    file.start();
  };
  file.onSegment = (id, _, buffer, count) => {
    samples = count;
    output.push(buffer);
    file.releaseUsedSamples(id, count);
  };
  const reader = stream.getReader();
  try {
    for (;;) {
      signal.throwIfAborted();
      const { done, value } = await reader.read();
      if (done) file.flush();
      else {
        file.appendBuffer(
          MP4BoxBuffer.fromArrayBuffer(value.slice().buffer, offset),
        );
        offset += value.byteLength;
      }
      yield* output;
      output.length = 0;
      if (done) break;
    }
    if (!samples || samples !== expected)
      throw new Error("Incomplete audio track.");
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
}

async function readStream(input: string | Blob, signal: AbortSignal) {
  if (input instanceof Blob) return input.stream();
  const response = await fetch(input, {
    signal,
    headers: { "X-Crate-Digger-Web": "1" },
  });
  if (!response.ok || !response.body)
    throw new Error("Audio stream unavailable.");
  return response.body;
}

function update(buffer: SourceBuffer, change: () => void, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal.throwIfAborted();
    const cleanup = () => {
      signal.removeEventListener("abort", fail);
      buffer.removeEventListener("error", fail);
      buffer.removeEventListener("updateend", finish);
    };
    function finish() {
      cleanup();
      resolve();
    }
    function fail() {
      cleanup();
      reject(new Error("Audio buffer interrupted."));
    }
    change();
    signal.addEventListener("abort", fail);
    buffer.addEventListener("error", fail);
    buffer.addEventListener("updateend", finish);
  });
}

interface Recording {
  start: number;
  duration: number;
}

export class AudioTimeline<T> {
  private media = new MediaSource();
  private url = URL.createObjectURL(this.media);
  private controller = new AbortController();
  private buffer!: SourceBuffer;
  private operations: Promise<void>;
  private current: Recording = { start: 0, duration: 0 };
  private upcoming?: { recording: Recording; entry: T };
  private requested?: T;
  private resumeAppend?: () => void;

  constructor(
    private element: HTMLAudioElement,
    input: string | Blob,
    private fallback: () => void,
  ) {
    const { signal } = this.controller;
    this.operations = new Promise<void>((resolve) => {
      this.media.addEventListener("sourceopen", () => resolve(), {
        once: true,
        signal,
      });
    })
      .then(async () => {
        signal.throwIfAborted();
        this.buffer = this.media.addSourceBuffer(mime);
        const stream = await readStream(input, signal);
        await this.append(stream, this.current);
      })
      .catch(() => {
        if (!signal.aborted) this.fallback();
      });
    element.preload = "auto";
    element.src = this.url;
  }

  get start() {
    return this.current.start;
  }
  get duration() {
    return this.current.duration;
  }

  private get bufferedEnd() {
    const ranges = this.buffer.buffered;
    return ranges.length ? ranges.end(ranges.length - 1) : 0;
  }

  private async remove(start: number, end: number) {
    await update(
      this.buffer,
      () => this.buffer.remove(start, end),
      this.controller.signal,
    );
  }

  private stale(recording: Recording) {
    return (
      recording !== this.current && this.upcoming?.entry !== this.requested
    );
  }

  // A phone's audio buffer may hold less than two songs. Apply backpressure
  // until playback frees space, retaining the unconsumed fragment in memory.
  private wakeWriter() {
    this.resumeAppend?.();
    this.resumeAppend = undefined;
  }

  private async appendPart(part: ArrayBuffer, recording: Recording) {
    const { signal } = this.controller;
    const write = () =>
      update(this.buffer, () => this.buffer.appendBuffer(part), signal);
    try {
      await write();
    } catch (error) {
      if (!(
        error instanceof DOMException && error.name === "QuotaExceededError"
      ))
        throw error;
      const until = Math.min(
        this.element.currentTime + 30,
        this.bufferedEnd - 5,
      );
      while (
        !signal.aborted &&
        !this.stale(recording) &&
        this.element.currentTime < until
      )
        await new Promise<void>((resolve) => {
          this.resumeAppend = resolve;
        });
      signal.throwIfAborted();
      if (this.stale(recording)) return;
      const before = this.element.currentTime - 2;
      if (before > 0) await this.remove(0, before);
      await write();
    }
  }

  private async append(
    stream: ReadableStream<Uint8Array>,
    recording: Recording,
  ) {
    const { signal } = this.controller;
    this.buffer.timestampOffset = recording.start;
    for await (const part of fragments(stream, signal, recording)) {
      if (this.stale(recording)) return;
      await this.appendPart(part, recording);
    }
    if (this.bufferedEnd <= recording.start)
      throw new Error("No audio appended.");
    // The actual decoded boundary accounts for AAC priming and padding.
    recording.duration = this.bufferedEnd - recording.start;
    this.media.endOfStream();
  }

  private async discardNext() {
    this.upcoming = undefined;
    const boundary = this.start + this.duration;
    if (this.bufferedEnd > boundary) await this.remove(boundary, Infinity);
    if (this.media.readyState === "open") this.media.endOfStream();
  }

  // All SourceBuffer mutations are serial, including a change of queue order
  // while a speculative append is in flight.
  queue(entry?: T, blob?: Blob) {
    if (entry === this.requested) return;
    this.requested = entry;
    this.wakeWriter();
    this.operations = this.operations
      .then(async () => {
        const { signal } = this.controller;
        if (signal.aborted || this.requested !== entry) return;
        if (this.upcoming) await this.discardNext();
        if (!entry || !blob || this.requested !== entry) return;
        const recording = {
          start: this.start + this.duration,
          duration: 0,
        };
        this.upcoming = { entry, recording };
        try {
          await this.append(blob.stream(), recording);
        } catch (error) {
          if (this.current === recording) throw error;
          if (!signal.aborted) await this.discardNext();
        }
      })
      .catch(() => {
        if (!this.controller.signal.aborted) this.fallback();
      });
  }

  advance(time: number, entry: T | null) {
    this.wakeWriter();
    const next = this.upcoming;
    if (
      !next ||
      next.entry !== entry ||
      this.requested !== entry ||
      time < next.recording.start ||
      this.bufferedEnd <= next.recording.start
    )
      return false;
    this.requested = undefined;
    this.upcoming = undefined;
    this.current = next.recording;
    // Keep the current track seekable, but release previous recordings.
    const until = this.start - 0.05;
    this.operations = this.operations
      .then(async () => {
        if (until <= 0 || this.controller.signal.aborted) return;
        await this.remove(0, until);
        this.media.endOfStream();
      })
      .catch(() => {
        /* The browser may already have evicted the old frames. */
      });
    return true;
  }

  destroy() {
    this.controller.abort();
    this.wakeWriter();
    URL.revokeObjectURL(this.url);
  }
}
