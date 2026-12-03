export function formatPercent(ratio: number): string {
  return `${(ratio * 100).toFixed(1)}%`;
}

export function formatAltitudeKm(meters: number): string {
  return `${(meters / 1000).toFixed(1)} km`;
}

export function formatQuaternion(q: [number, number, number, number]): string {
  return `[${q.map((v) => v.toFixed(4)).join(", ")}]`;
}

export function formatSimTime(seconds: number): string {
  return `T+${seconds.toFixed(1)}s`;
}

export function formatUtcShort(iso: string): string {
  if (!iso) return "--";
  return iso.replace("T", " ").replace("Z", " UTC").slice(0, 23);
}
