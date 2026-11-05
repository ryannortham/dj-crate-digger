import { useState } from "react";
import { Download, Check } from "lucide-react";
import type { Track } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { showErrorToast } from "@/components/error-toast";
import {
  useDownloads,
  submitDownloads,
  activeDownload,
} from "@/features/downloads-state";

export function DownloadShortcut({ track }: { track: Track }) {
  const { jobs, enabled } = useDownloads();
  const [pending, setPending] = useState(false);
  const job = jobs.find(
    (item) =>
      item.track_id === track.track_id &&
      (activeDownload(item) ||
        item.status === "succeeded" ||
        item.status === "blocked"),
  );
  if (!enabled || track.owned || (track.review ?? track.verdict) !== "up")
    return null;
  async function download() {
    setPending(true);
    try {
      await submitDownloads([track.track_id]);
    } catch (error) {
      showErrorToast(error as Error, { title: "Couldn’t queue download" });
    } finally {
      setPending(false);
    }
  }
  return (
    <Button
      variant="ghost"
      size="icon"
      className="size-9"
      aria-label={
        job?.status === "succeeded"
          ? `Downloaded ${track.title}`
          : `Download ${track.title}`
      }
      tooltip={
        job
          ? job.status === "succeeded"
            ? "Downloaded"
            : "Already queued — see Downloads"
          : "Download"
      }
      disabled={pending || !!job}
      onClick={() => void download()}
    >
      {job?.status === "succeeded" ? (
        <Check className="size-4" />
      ) : (
        <Download className="size-4" />
      )}
    </Button>
  );
}
