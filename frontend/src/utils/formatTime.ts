export function formatTimestamp(seconds: number): string {
  const safeSeconds = Math.max(0, seconds);
  const hours = Math.floor(safeSeconds / 3600);
  const minutes = Math.floor((safeSeconds % 3600) / 60);
  const wholeSeconds = Math.floor(safeSeconds % 60);
  const fraction = Math.floor((safeSeconds % 1) * 10);

  const core = `${String(minutes).padStart(2, "0")}:${String(
    wholeSeconds,
  ).padStart(2, "0")}.${fraction}`;
  return hours > 0 ? `${String(hours).padStart(2, "0")}:${core}` : core;
}
