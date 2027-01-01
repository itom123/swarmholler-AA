import type { SectionId } from './section-spy'

const KEY = 'swarmholler.sections'
const DEEP_KEY = 'swarmholler.deep'
const COPIES_KEY = 'swarmholler.copiesMode'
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

export const readDeep = (store: Store | undefined): boolean => { try { return store?.getItem(DEEP_KEY) === 'on' } catch { return false } }
export function saveDeep(store: Store | undefined, deep: boolean): void {
  try { store?.setItem(DEEP_KEY, deep ? 'on' : 'off') } catch { }
}

export type IndexMode = 'off' | 'on' | 'deep'
export type CopiesMode = 'off' | 'on' | 'deep'

export function nextIndex(mode: IndexMode, canDeepen: boolean, isLast: boolean): IndexMode {
  if (mode === 'on' && canDeepen) return 'deep'
  return mode === 'off' || isLast ? 'on' : 'off'
}

export function nextCopies(mode: CopiesMode, canDeepen: boolean, isLast: boolean): CopiesMode {
  if (mode === 'on' && canDeepen) return 'deep'
  return mode === 'off' || isLast ? 'on' : 'off'
}

export function readCopiesMode(store: Store | undefined): CopiesMode {
  try {
    const value = store?.getItem(COPIES_KEY)
    return value === 'off' || value === 'deep' ? value : 'on'
  } catch { return 'on' }
}

export function saveCopiesMode(store: Store | undefined, mode: CopiesMode): void {
  try { store?.setItem(COPIES_KEY, mode) } catch { }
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
