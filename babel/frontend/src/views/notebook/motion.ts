export const isStill = () => matchMedia('(prefers-reduced-motion: reduce)').matches

const origins = new Map<string, DOMRect>()

export const leaveFrom = (id: string, place: DOMRect) => { origins.set(id, place) }

export function cameFrom(id: string): DOMRect | null {
  const place = origins.get(id) ?? null
  origins.clear()
  return place
}

export type Gaps = { left: number; right: number; top: number }
export const NO_GAPS: Gaps = { left: 0, right: 0, top: 78 }
