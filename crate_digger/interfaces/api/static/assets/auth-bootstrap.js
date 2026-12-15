window.crateDiggerOwnerState = fetch("/api/auth/state", {
  credentials: "same-origin",
  cache: "no-store",
}).catch(() => null);
