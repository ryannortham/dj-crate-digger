import { apiResponse } from "./api";
import type { Run } from "./types";

export function mergeRun(previous: Run, incoming: Run, reset: boolean): Run {
  const events = reset ? [] : previous.events || [];
  const bySequence = new Map(events.map((event) => [event.sequence, event]));
  for (const event of incoming.events || [])
    bySequence.set(event.sequence, event);
  return { ...incoming, events: [...bySequence.values()].slice(-200) };
}

export async function streamRun(
  initial: Run,
  signal: AbortSignal,
  update: (run: Run) => void,
): Promise<Run> {
  const after = initial.progress?.sequence || 0;
  const response = await apiResponse(
    `/api/runs/${initial.id}/events?after=${after}`,
    {
      signal,
      headers: { Accept: "text/event-stream" },
    },
  );
  if (
    !response.headers.get("content-type")?.includes("text/event-stream") ||
    !response.body
  )
    throw new Error("Progress streaming is unavailable");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "",
    current = initial;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw new Error("Progress stream disconnected");
      buffer += decoder.decode(value, { stream: true });
      // Normalise complete lines only; CRLF pairs may straddle network chunks.
      let boundary: RegExpExecArray | null;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const block = buffer.slice(0, boundary.index);
        buffer = buffer.slice(boundary.index + boundary[0].length);
        const data = block
          .split(/\r?\n/)
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).replace(/^ /, ""))
          .join("\n");
        if (!data) continue;
        const message = JSON.parse(data) as { run: Run; reset: boolean };
        if (message.run.id !== initial.id)
          throw new Error("Unexpected progress run");
        current = mergeRun(current, message.run, message.reset);
        update(current);
        if (current.status !== "running") return current;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
