const FINAL_STATES = ["done", "failed", "cancelled"];

export const isActive = (download) => !FINAL_STATES.includes(download.state);

/** Adds or updates a download, newest first. */
export function upsert(downloads, download) {
  const known = downloads.some((d) => d.id === download.id);
  return known
    ? downloads.map((d) => (d.id === download.id ? download : d))
    : [download, ...downloads];
}

/** What the next popup shows: the downloads that are running, and the errors nobody has seen. */
export const forNextPopup = (downloads) => downloads.filter((d) => isActive(d) || d.state === "failed");

/** The helper is gone, so nothing it was running can finish. */
export const failActive = (downloads, error) =>
  downloads.map((d) => (isActive(d) ? { ...d, state: "failed", error } : d));
