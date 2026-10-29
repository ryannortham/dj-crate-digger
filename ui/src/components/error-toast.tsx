import { useEffect, useRef } from "react";
import { toast } from "@/components/ui/toast";
import { readableMessage } from "@/lib/format";

export function showErrorToast(
  error: Error | string,
  {
    title = "Something went wrong",
    retry,
    retryLabel = "Try again",
  }: {
    title?: string;
    retry?: () => void;
    retryLabel?: string;
  } = {},
) {
  const description = readableMessage(
    typeof error === "string" ? error : error.message,
  );
  return toast.add({
    id: `error:${title}:${description}`,
    title,
    description,
    type: "error",
    priority: "high",
    timeout: 0,
    ...(retry ? { actionProps: { children: retryLabel, onClick: retry } } : {}),
  });
}

// Callbacks may change on every render; only a new error should announce a toast.
export function useErrorToast(
  error: Error | string | null | undefined,
  options: Parameters<typeof showErrorToast>[1] = {},
) {
  const { title, retry, retryLabel } = options;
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
    });
    return () => toast.close(id);
  }, [error, message, title, retryLabel, hasRetry]);
}
