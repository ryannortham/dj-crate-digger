import type { Recording, TimelineInput } from "./audio-timeline";
import type { DeviceCache } from "./playback-cache";
import {
  MAX_AUDIO_BYTES,
  readAudioFile,
  hlsSegments,
  type HlsMedia,
} from "./playback-preload";

const aac = 'audio/mp4; codecs="mp4a.40.2"';

type FileSource =
  Blob | { url: string; response?: Response; device?: DeviceCache };

export function fileInput(
  codec: string | undefined,
  source: FileSource,
): TimelineInput | undefined {
  if (codec === "mp4a.40.2")
    return {
      mime: aac,
      async *parts(signal, recording) {
        yield* fragments(source, signal, recording);
      },
    };
  if (codec === "mp3")
    return {
      mime: "audio/mpeg",
      async *parts(signal) {
        const { stream } = await readStream(source, signal);
        const reader = stream.getReader();
        try {
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            yield value.slice().buffer;
          }
        } finally {
          await reader.cancel();
          reader.releaseLock();
        }
      },
    };
}

// Use only audio-only AAC. Unknown containers (including MPEG-TS) retain
// normal HLS playback without feeding unrecognised bytes to the live buffer.
export function hlsInput(
  media?: HlsMedia,
  device?: DeviceCache,
): TimelineInput | undefined {
  if (!media) return;
  const first = new Uint8Array(media.parts[0]);
  if (media.init) {
    const boxes = new TextDecoder("latin1").decode(first);
    if (
      !boxes.includes("moov") ||
      !boxes.includes("mp4a") ||
      boxes.includes("vide")
    )
      return;
  } else if (first[0] !== 0xff || (first[1] & 0xf6) !== 0xf0) return;
  return {
    mime: media.init ? aac : "audio/aac",
    async *parts(signal, recording, activate) {
      recording.duration = media.duration;
      yield* hlsSegments(media, signal, activate);
      if (
        media.segments.length &&
        media.parts.length === media.segments.length + Number(media.init)
      )
        device?.write({ hls: media });
    },
  };
}

// Convert progressive MP4 to fragments without decoding or re-encoding AAC.
// Deliver the first seconds while the rest of the recording downloads.
async function* fragments(
  source: FileSource,
  signal: AbortSignal,
  recording: Recording,
) {
  const [{ createFile, MP4BoxBuffer }, { stream, size }] = await Promise.all([
    import("mp4box"),
    readStream(source, signal),
  ]);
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
  let attempted = false;
  let end = Infinity;
  const reader = stream.getReader();
  try {
    while (offset < end) {
      signal.throwIfAborted();
      const { done, value } = await reader.read();
      if (done) break;
      const data = value.slice(0, end - offset);
      const next = file.appendBuffer(
        MP4BoxBuffer.fromArrayBuffer(data.buffer, offset),
      );
      offset += data.byteLength;
      // Before moov, MP4Box skips the media box and requests its exact end.
      // Keep the original download running while fetching the index out of order.
      if (
        !attempted &&
        !file.moovStartFound &&
        next > offset &&
        !(source instanceof Blob)
      ) {
        attempted = true;
        const tail = await readIndex(source.url, next, size, signal);
        if (tail) {
          file.appendBuffer(MP4BoxBuffer.fromArrayBuffer(tail, next));
          end = next;
        }
      }
      yield* output;
      output.length = 0;
    }
    file.flush();
    yield* output;
    if (!samples || samples !== expected)
      throw new Error("Incomplete audio track.");
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
}

async function readStream(input: FileSource, signal: AbortSignal) {
  if (input instanceof Blob)
    return { stream: input.stream(), size: input.size };
  const response =
    input.response ??
    (await fetch(input.url, {
      signal,
      headers: { "X-Crate-Digger-Web": "1" },
    }));
  if (!response.ok || !response.body)
    throw new Error("Audio stream unavailable.");
  const size = Number(response.headers.get("Content-Length"));
  const device = input.device;
  if (
    device &&
    response.status === 200 &&
    size > 0 &&
    size <= MAX_AUDIO_BYTES
  ) {
    // Save only complete files. Decoding starts immediately on the original
    // branch, including when MP4Box fetches the index out of order.
    void readAudioFile(response.clone(), signal)
      .then((blob) => {
        if (blob) device.write({ blob });
      })
      .catch(() => undefined);
  }
  return { stream: response.body, size };
}

// Ignore unsupported or inconsistent ranges and let the sequential parser finish.
// Limit the body even when the server omits or misreports Content-Length.
const maxIndexBytes = 2 * 1024 * 1024;

async function readIndex(
  url: string,
  start: number,
  size: number,
  signal: AbortSignal,
) {
  // A chunked response may omit the total. In that case ask for a bounded
  // range and require the reply to end at the actual end of the file.
  const limit = size || start + maxIndexBytes;
  if (
    !Number.isSafeInteger(limit) ||
    limit - start < 8 ||
    limit - start > maxIndexBytes
  )
    return;
  const controller = new AbortController();
  const abort = () => controller.abort();
  const timeout = setTimeout(abort, 3000);
  signal.addEventListener("abort", abort, { once: true });
  try {
    const response = await fetch(url, {
      signal: controller.signal,
      redirect: "error",
      headers: {
        "X-Crate-Digger-Web": "1",
        Range: `bytes=${start}-${limit - 1}`,
      },
    });
    if (response.status !== 206 || !response.body) return;
    const range = response.headers.get("Content-Range");
    const total = size || Number(range?.split("/")[1]);
    const length = total - start;
    if (
      !Number.isSafeInteger(total) ||
      length < 8 ||
      total > limit ||
      range !== `bytes ${start}-${total - 1}/${total}`
    )
      return;
    return await readMovieBox(response.body, length);
  } catch {
    signal.throwIfAborted();
  } finally {
    abort();
    clearTimeout(timeout);
    signal.removeEventListener("abort", abort);
  }
}

async function readMovieBox(body: ReadableStream<Uint8Array>, length: number) {
  const reader = body.getReader();
  const bytes = new Uint8Array(length);
  let offset = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (offset + value.length > length) return;
      bytes.set(value, offset);
      offset += value.length;
    }
  } finally {
    reader.releaseLock();
  }
  if (offset !== length) return;
  const boxSize = new DataView(bytes.buffer).getUint32(0);
  if (
    boxSize >= 8 &&
    boxSize <= length &&
    new TextDecoder().decode(bytes.subarray(4, 8)) === "moov"
  )
    return bytes.buffer;
}
