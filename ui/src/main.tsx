import { OwnerBoundary } from "@/components/owner-boundary";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@/lib/api";
import App from "./App";
import { ErrorBoundary } from "@/components/error-boundary";
import { Toaster } from "@/components/ui/toast";
import "./styles.css";
import "./features/compact-settings.css";
import "./features/compact-listening.css";

// Retire the former browser token storage; HTTP-only session cookies provide access.
try {
  localStorage.removeItem("crate-digger-token");
  localStorage.removeItem("crate-digger-return-path");
} catch {
  /* Storage is optional. */
}
if (new URLSearchParams(location.hash.slice(1)).has("token"))
  history.replaceState(null, "", location.pathname + location.search);
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={queryClient}>
    <Toaster />
    <ErrorBoundary>
      <OwnerBoundary>
        <App />
      </OwnerBoundary>
    </ErrorBoundary>
  </QueryClientProvider>,
);
