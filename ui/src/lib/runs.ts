const CONNECTION_RUN_KINDS = new Set([
  "integrations-login",
  "integrations-check",
]);

const BACKGROUND_RUN_KINDS = new Set([
  "digs-prepare",
  "downloads-add",
  "artwork-enrich",
  "genres-enrich",
]);

const DIG_RUN_KINDS = new Set(["sync", "digs-start"]);

export function isConnectionRun(kind: string): boolean {
  return CONNECTION_RUN_KINDS.has(kind);
}

export function isBackgroundRun(kind: string): boolean {
  return BACKGROUND_RUN_KINDS.has(kind);
}

export function isForegroundRun(kind: string): boolean {
  return !isConnectionRun(kind) && !isBackgroundRun(kind);
}

export function isDigRun(kind: string): boolean {
  return DIG_RUN_KINDS.has(kind);
}
