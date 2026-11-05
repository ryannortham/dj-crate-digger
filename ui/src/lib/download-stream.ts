import { apiResponse } from "./api";
import type { DownloadJob } from "@/features/downloads-state";

export interface DownloadMessage {
  cursor: string;
  jobs?: DownloadJob[];
  job?: DownloadJob;
  enabled?: boolean;
}
function parseBlock(block: string): DownloadMessage | null {
  const data = block
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trimStart())
    .join("\n");
  return data ? (JSON.parse(data) as DownloadMessage) : null;
}
export async function streamDownloads(
  cursor: string,
  signal: AbortSignal,
  update: (message: DownloadMessage) => void,
): Promise<void> {
  const response = await apiResponse(
    `/api/downloads/events?after=${encodeURIComponent(cursor)}`,
    { signal, headers: { Accept: "text/event-stream" } },
  );
  if (
    !response.body ||
    !response.headers.get("content-type")?.includes("text/event-stream")
  )
    throw new Error("Progress unavailable");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw new Error("Progress disconnected");
      buffer += decoder.decode(value, { stream: true });
      if (buffer.length > 8_000_000) throw new Error("Progress too large");
      let boundary: RegExpExecArray | null;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const message = parseBlock(buffer.slice(0, boundary.index));
        buffer = buffer.slice(boundary.index + boundary[0].length);
        if (!message) continue;
        update(message);
        if (message.enabled === false) return;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
