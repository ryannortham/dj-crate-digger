// All recordings share one MediaSource. Format adapters provide media bytes,
// while the queue remains the sole owner of selection and history.
export interface TimelineInput {
  mime: string;
  parts(
    signal: AbortSignal,
    recording: Recording,
    activate: () => Promise<void>,
  ): AsyncIterable<ArrayBuffer>;
}

export function supportsTimeline(
  input?: TimelineInput,
): input is TimelineInput {
  return (
    !!input &&
    typeof MediaSource !== "undefined" &&
    MediaSource.isTypeSupported(input.mime)
  );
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

export interface Recording {
  start: number;
  duration: number;
}

export class AudioTimeline<T> {
  private media = new MediaSource();
  private url = URL.createObjectURL(this.media);
  private controller = new AbortController();
  private buffer!: SourceBuffer;
  private mime = "";
  private operations: Promise<void>;
  private current: Recording = { start: 0, duration: 0 };
  private upcoming?: { recording: Recording; entry: T };
  private requested?: T;
  private appending?: Recording;
  private resumeStream?: () => void;
  private resumeAppend?: () => void;

  constructor(
    private element: HTMLAudioElement,
    input: TimelineInput,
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
        this.buffer = this.media.addSourceBuffer(input.mime);
        this.mime = input.mime;
        await this.append(input, this.current);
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

  // A forward seek can outrun the decoder even for a fully downloaded
  // track. Let the existing writer catch up instead of reopening the URL.
  seek(time: number) {
    const target =
      this.start + (this.duration ? Math.min(time, this.duration) : time);
    const ranges = this.element.buffered;
    let buffered = false;
    for (let i = 0; i < ranges.length; i++) {
      if (ranges.start(i) <= target && target <= ranges.end(i)) buffered = true;
    }
    if (
      !buffered &&
      ranges.length &&
      (this.appending !== this.current ||
        target < ranges.end(ranges.length - 1))
    )
      return false;
    this.element.currentTime = target;
    this.wakeWriter();
    return true;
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

  private async append(input: TimelineInput, recording: Recording) {
    const { signal } = this.controller;
    this.appending = recording;
    if (input.mime !== this.mime) {
      this.buffer.changeType(input.mime);
      this.mime = input.mime;
    }
    // MP3/ADTS generate timestamps. Sequence mode also rebases fMP4 init
    // segments whose decode timestamps need not begin at zero.
    this.buffer.mode = "sequence";
    this.buffer.timestampOffset = recording.start;
    const activate = async () => {
      if (
        this.current !== recording &&
        !this.stale(recording) &&
        !signal.aborted
      )
        await new Promise<void>((resolve) => {
          this.resumeStream = resolve;
        });
      signal.throwIfAborted();
      if (this.stale(recording))
        throw new DOMException("Cancelled", "AbortError");
    };
    let published = false;
    for await (const part of input.parts(signal, recording, activate)) {
      if (this.stale(recording)) return;
      // Publish the track length on initial load and after an HLS handoff.
      // Otherwise a seek is clamped to the last appended segment.
      if (
        !published &&
        recording === this.current &&
        Number.isFinite(recording.duration) &&
        recording.duration > 0
      ) {
        this.media.duration = recording.start + recording.duration;
        published = true;
      }
      await this.appendPart(part, recording);
    }
    if (this.bufferedEnd <= recording.start)
      throw new Error("No audio appended.");
    // The actual decoded boundary accounts for AAC priming and padding.
    recording.duration = this.bufferedEnd - recording.start;
    this.appending = undefined;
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
  queue(entry?: T, input?: TimelineInput) {
    if (entry === this.requested) return;
    this.requested = entry;
    this.resumeStream?.();
    this.wakeWriter();
    this.operations = this.operations
      .then(async () => {
        const { signal } = this.controller;
        if (signal.aborted || this.requested !== entry) return;
        if (this.upcoming) await this.discardNext();
        if (!entry || !supportsTimeline(input) || this.requested !== entry)
          return;
        const recording = {
          start: this.start + this.duration,
          duration: 0,
        };
        this.upcoming = { entry, recording };
        try {
          await this.append(input, recording);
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
    this.resumeStream?.();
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
    this.resumeStream?.();
    this.wakeWriter();
    URL.revokeObjectURL(this.url);
  }
}
