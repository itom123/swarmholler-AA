import type { SectionId } from './section-spy'

const KEY = 'swarmholler.sections'
const OFF_AT_FIRST: readonly SectionId[] = ['sec-github']

export type Choice = Partial<Record<SectionId, boolean>>
type Store = Pick<Storage, 'getItem' | 'setItem'>

export function readChoice(store: Store | undefined): Choice {
  try {
    const saved: unknown = JSON.parse(store?.getItem(KEY) ?? '{}')
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return {}
    return Object.fromEntries(Object.entries(saved).filter(([id, on]) => id.startsWith('sec-') && typeof on === 'boolean'))
  } catch { return {} }
}

export function saveChoice(store: Store | undefined, choice: Choice): void {
  try { store?.setItem(KEY, JSON.stringify(choice)) } catch { }
}

export function shownSections(choice: Choice, present: readonly SectionId[]): SectionId[] {
  const on = present.filter((id) => choice[id] ?? !OFF_AT_FIRST.includes(id))
  return on.length ? on : present.filter((id) => !OFF_AT_FIRST.includes(id))
}

export function turn(choice: Choice, present: readonly SectionId[], id: SectionId): Choice {
  const on = shownSections(choice, present)
  if (on.includes(id) && on.length === 1) return choice
  return { ...choice, [id]: !on.includes(id) }
}
