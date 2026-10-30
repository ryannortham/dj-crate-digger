import { useEffect, useRef } from "react";
import { toast } from "@/components/ui/toast";
import { conciseErrorMessage } from "@/lib/format";

export function showErrorToast(
  error: Error | string,
  {
    title = "Something went wrong",
    retry,
    retryLabel = "Retry",
    retryAriaLabel,
  }: {
    title?: string;
    retry?: () => void;
    retryLabel?: string;
    retryAriaLabel?: string;
  } = {},
) {
  const description = conciseErrorMessage(
    typeof error === "string" ? error : error.message,
    title,
  );
  return toast.add({
    id: `error:${title}:${description}`,
    description,
    type: "error",
    priority: "high",
    timeout: 0,
    actionProps: {
      children: retry ? retryLabel : "Reload",
      onClick: retry ?? (() => location.reload()),
      "aria-label": retryAriaLabel,
    },
  });
}

// Callbacks may change on every render; only a new error should announce a toast.
export function useErrorToast(
  error: Error | string | null | undefined,
  options: Parameters<typeof showErrorToast>[1] = {},
) {
  const { title, retry, retryLabel, retryAriaLabel } = options;
  const action = useRef(retry);
  useEffect(() => {
    action.current = retry;
  }, [retry]);
  const hasRetry = !!retry;
  const message = typeof error === "string" ? error : error?.message;
  useEffect(() => {
    if (!message) return;
    const id = showErrorToast(message, {
      title,
      retry: hasRetry ? () => action.current?.() : undefined,
      retryLabel,
      retryAriaLabel,
    });
    return () => toast.close(id);
  }, [message, title, retryLabel, retryAriaLabel, hasRetry]);
}
