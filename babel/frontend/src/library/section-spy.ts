export type SectionId = 'sec-library' | 'sec-notes' | 'sec-github' | 'sec-zlib' | 'sec-copies' | 'sec-proquest' | 'sec-index'

export type RailState = { picked: SectionId | null; seen: SectionId }

export const railStart = (seen: SectionId): RailState => ({ picked: null, seen })

export const lensAt = (state: RailState): SectionId => state.picked ?? state.seen
export const pickSection = (state: RailState, picked: SectionId): RailState => ({ ...state, picked })
export const seeSection = (state: RailState, seen: SectionId): RailState => (seen === state.seen ? state : { ...state, seen })
export const releasePick = (state: RailState): RailState => (state.picked ? { picked: null, seen: state.seen } : state)

export function currentSection(tops: readonly { id: SectionId; top: number }[], line: number, atEnd = false): SectionId | null {
  if (!tops.length) return null
  if (atEnd) return tops[tops.length - 1].id
  let current = tops[0].id
  for (const entry of tops) if (entry.top <= line) current = entry.id
  return current
}
