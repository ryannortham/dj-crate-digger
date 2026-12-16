import type { Recording, TimelineInput } from "./audio-timeline";
import { hlsSegments, type HlsMedia } from "./playback-preload";

const aac = 'audio/mp4; codecs="mp4a.40.2"';

export function fileInput(
  codec: string | undefined,
  source: string | Blob,
): TimelineInput | undefined {
  if (codec === "mp4a.40.2")
    return {
      mime: aac,
      async *parts(signal, recording) {
        yield* fragments(await readStream(source, signal), signal, recording);
      },
    };
  if (codec === "mp3")
    return {
      mime: "audio/mpeg",
      async *parts(signal) {
        const reader = (await readStream(source, signal)).getReader();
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
export function hlsInput(media?: HlsMedia): TimelineInput | undefined {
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
    parts(signal, recording, activate) {
      recording.duration = media.duration;
      return hlsSegments(media, signal, activate);
    },
  };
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
