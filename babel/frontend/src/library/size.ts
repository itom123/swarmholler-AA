const KiB = 1024
const MiB = 1024 * KiB
const GiB = 1024 * MiB

export function formatSize(bytes: number): string {
  if (bytes >= 1000 * MiB) return `${(bytes / GiB).toFixed(1)}\u00a0GB`
  if (bytes >= 1000 * KiB) return `${(bytes / MiB).toFixed(1)}\u00a0MB`
  return `${Math.max(1, Math.round(bytes / KiB))}\u00a0KB`
}
