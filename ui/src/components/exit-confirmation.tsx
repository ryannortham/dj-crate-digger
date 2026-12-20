import { useEffect, useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { YesNoQuestion } from "@/components/yes-no-question";
import { useMedia } from "@/hooks/use-media";
import {
  installedTouchQuery,
  popInstalledPage,
} from "@/hooks/use-phone-navigation";

type CloseWatcher = EventTarget & { destroy(): void };

export function ExitConfirmation() {
  const installed = useMedia(installedTouchQuery);
  const [status, setStatus] = useState<"idle" | "asking" | "confirmed">("idle");

  useEffect(() => {
    const { CloseWatcher, navigation } = window as Window & {
      CloseWatcher?: new () => CloseWatcher;
    };
    if (!installed || !CloseWatcher || !navigation) return;

    let watcher: CloseWatcher | undefined;
    const sync = () => {
      if (navigation.canGoBack || document.hidden) {
        watcher?.destroy();
        watcher = undefined;
        setStatus("idle");
      } else if (!watcher && status !== "confirmed") {
        watcher = new CloseWatcher();
        watcher.addEventListener("close", () => {
          watcher = undefined;
          if (status === "asking") setStatus("idle");
          else if (!popInstalledPage()) setStatus("asking");
        });
      }
    };

    // A restored window with pre-existing browser history may refuse close().
    // Let the next system Back finish the exit unless the user resumes work.
    const reset = () => setStatus("idle");
    if (status === "confirmed") {
      document.addEventListener("pointerdown", reset);
      document.addEventListener("keydown", reset);
    }
    sync();
    navigation.addEventListener("currententrychange", sync);
    document.addEventListener("visibilitychange", sync);
    return () => {
      document.removeEventListener("pointerdown", reset);
      document.removeEventListener("keydown", reset);
      navigation.removeEventListener("currententrychange", sync);
      document.removeEventListener("visibilitychange", sync);
      watcher?.destroy();
    };
  }, [installed, status]);

  return (
    <Dialog
      open={installed && status === "asking"}
      onOpenChange={() =>
        setStatus((current) => (current === "asking" ? "idle" : current))
      }
    >
      <YesNoQuestion
        title="Exit Crate Digger?"
        onYes={() => {
          setStatus("confirmed");
          window.close();
        }}
      />
    </Dialog>
  );
}
