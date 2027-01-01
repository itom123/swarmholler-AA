type Standing = { at: 'here' | 'coming' | 'failed' | 'nowhere'; can: boolean }

const TAIL = /\s*(?:[([{【〔（［][^)\]}】〕）］]*[)\]}】〕）］]\s*)+$/u
const ORDER = ['here', 'coming', 'nowhere', 'failed'] as const

export function bestDoor<T extends Standing>(cards: readonly T[]): T | null {
  const open = cards.filter(({ at, can }) => at !== 'nowhere' || can)
  return ORDER.map((at) => open.find((card) => card.at === at)).find(Boolean) ?? null
}

export const shortTitle = (title: string) => title.replace(TAIL, '').trim() || title.trim()
