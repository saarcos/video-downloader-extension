const FINAL_STATES = ["done", "failed", "cancelled"];
const HISTORY_LIMIT = 15;

export const isActive = (download) => !FINAL_STATES.includes(download.state);

/** Adds or updates a download, newest first, and forgets the oldest finished ones. */
export function upsert(downloads, download) {
  const known = downloads.some((d) => d.id === download.id);
  const next = known
    ? downloads.map((d) => (d.id === download.id ? download : d))
    : [download, ...downloads];
  return next.filter((d, i) => i < HISTORY_LIMIT || isActive(d));
}

/** The helper is gone, so nothing it was running can finish. */
export const failActive = (downloads, error) =>
  downloads.map((d) => (isActive(d) ? { ...d, state: "failed", error } : d));
