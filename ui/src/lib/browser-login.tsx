import { toast } from "@/components/ui/toast";
import { connectionToastMessage, safeUrl } from "@/lib/format";
import { api, queryClient } from "@/lib/api";
import type { Check, Integration, Run } from "@/lib/types";

export interface BrowserLoginOptions {
  label: string;
  name?: string;
  kind?: string;
  popup?: Window | null;
  onPhase?: (phase: ConnectionPhase) => void;
}
export type ConnectionPhase = "signing-in" | "cancelling" | "checking";

export function browserLogin({
  label,
  popup,
  name,
  kind,
  onPhase,
}: BrowserLoginOptions) {
  let openedUrl: string | null = null;
  let notice: string | undefined;
  let cancelling = false;
  const clearNotice = () => {
    if (notice) toast.close(notice);
    notice = undefined;
  };
  const cancelSignIn = async (run: Run) => {
    if (cancelling) return;
    cancelling = true;
    onPhase?.("cancelling");
    if (notice)
      toast.update(notice, {
        description: `Cancelling ${label} sign-in…`,
        type: "loading",
        actionProps: undefined,
      });
    try {
      const result = await api<Run>(`/api/runs/${run.id}/cancel`, {
        method: "POST",
      });
      if (result.result?.cancel_requested || result.result?.cancelled) {
        popup?.close();
      } else if (notice) {
        toast.update(notice, { description: `Completing ${label} sign-in…` });
      }
    } catch {
      cancelling = false;
      onPhase?.("signing-in");
      if (notice)
        toast.update(notice, {
          description: `Signing in to ${label}…`,
          type: "info",
          actionProps: {
            children: "Cancel",
            "aria-label": `Cancel ${label} sign-in`,
            onClick: () => {
              void cancelSignIn(run);
            },
          },
        });
      toast.add({
        description: `Couldn’t cancel ${label} sign-in. Try again.`,
        type: "error",
        timeout: 0,
      });
    }
  };
  return {
    update(run: Run) {
      if (run.status !== "running" || cancelling) return;
      if (run.result?.cancel_requested) {
        cancelling = true;
        onPhase?.("cancelling");
        if (notice)
          toast.update(notice, {
            description: `Cancelling ${label} sign-in…`,
            actionProps: undefined,
          });
        else
          notice = toast.add({
            description: `Cancelling ${label} sign-in…`,
            type: "loading",
            timeout: 0,
          });
        return;
      }
      if (!notice)
        notice = toast.add({
          description: `Signing in to ${label}…`,
          type: "info",
          timeout: 0,
          actionProps: {
            children: "Cancel",
            "aria-label": `Cancel ${label} sign-in`,
            onClick: () => {
              void cancelSignIn(run);
            },
          },
        });
      const event = [...(run.events || [])]
        .reverse()
        .find((event) => event.event === "login");
      const message = event?.message || event?.line || "";
      const url = safeUrl(message.match(/https:\/\/[^\s)]+/)?.[0]);
      if (!url || url === openedUrl) return;
      openedUrl = url;
      let opened = false;
      if (popup && !popup.closed) {
        try {
          popup.location.replace(url);
          opened = true;
        } catch {
          // A closed or unavailable tab can be reopened from the toast.
        }
      }
      toast.update(notice, {
        description: opened ? (
          `Signing in to ${label}…`
        ) : (
          <span>
            Signing in to {label}…{" "}
            <a
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              className="underline underline-offset-4"
            >
              Open sign-in
            </a>
          </span>
        ),
      });
    },
    async finish(run: Run) {
      clearNotice();
      popup?.close();
      if (run.result?.cancelled) {
        toast.add({
          description: `${label} sign-in cancelled.`,
          type: "info",
          timeout: 3000,
        });
        return;
      }
      if (run.status !== "done" || run.result?.logged_in === false) {
        toast.add({
          description: `${label} sign-in wasn’t completed. Try again.`,
          type: "error",
          timeout: 0,
        });
        return;
      }
      notice = toast.add({
        description: `Checking ${label}…`,
        type: "loading",
        timeout: 0,
      });
      onPhase?.("checking");
      try {
        const integrationName = name ?? run.params?.name;
        let integrationKind = kind;
        if (!integrationKind) {
          const integrations = await api<Integration[]>("/api/integrations");
          const integration = integrations.find(
            (item) => item.name === integrationName,
          );
          integrationKind = integration?.kind;
          label = integration?.label ?? label;
        }
        if (typeof integrationName !== "string" || !integrationKind)
          throw new Error("Connection settings are unavailable.");
        const result = await api<Check>(
          `/api/integrations/${encodeURIComponent(integrationKind)}/${encodeURIComponent(integrationName)}/check`,
          { method: "POST" },
        );
        clearNotice();
        const success = result.status === "done";
        toast.add({
          id: `connection-check:${integrationKind}/${integrationName}`,
          description: connectionToastMessage(
            label,
            result.status,
            result.message,
            true,
          ),
          type: success ? "success" : "error",
          timeout: success ? 5000 : 0,
        });
      } catch {
        clearNotice();
        toast.add({
          description: `Couldn’t check ${label}. Try Test connection.`,
          type: "error",
          timeout: 0,
        });
      } finally {
        await queryClient.invalidateQueries({ queryKey: ["integrations"] });
        await queryClient.invalidateQueries({ queryKey: ["runs"] });
      }
    },
    cancel() {
      clearNotice();
      // Leave an approval page open when progress is temporarily unavailable.
      if (!openedUrl) popup?.close();
    },
  };
}
