type Listed = { id: string; createdAt: number }

export type Answer<S> = Partial<{ cursor: string; state: S; changes: Partial<S>; items: readonly Listed[]; gone: readonly string[] }>

const newestFirst = (a: Listed, b: Listed) => b.createdAt - a.createdAt || (a.id < b.id ? -1 : 1)

export function mergeItems<T extends Listed>(items: readonly T[], changed: readonly T[], gone: readonly string[]): readonly T[] {
  if (!changed.length && !gone.length) return items
  const lost = new Set(gone)
  const fresh = new Map(changed.map((item) => [item.id, item]))
  const merged: T[] = []
  for (const item of items) {
    if (lost.has(item.id)) continue
    merged.push(fresh.get(item.id) ?? item)
    fresh.delete(item.id)
  }
  return fresh.size ? [...fresh.values(), ...merged].sort(newestFirst) : merged
}

export const putIn = <T extends { id: string }>(list: readonly T[], entry: T): T[] =>
  list.some(({ id }) => id === entry.id) ? list.map((known) => (known.id === entry.id ? entry : known)) : [entry, ...list]

export function applyAnswer<S extends { items: readonly Listed[] }>(known: S, { state, changes, items = [], gone = [] }: Answer<S>): S {
  if (state) return state
  return changes ? { ...known, ...changes, items: mergeItems(known.items, items, gone) } : known
}

export function singleFlight(work: () => Promise<void>): () => Promise<void> {
  let running: Promise<void> | null = null
  let next: Promise<void> | null = null
  return function start(): Promise<void> {
    if (!running) return (running = work().finally(() => { running = null }))
    return (next ??= running.then(() => { next = null; return start() }))
  }
}
