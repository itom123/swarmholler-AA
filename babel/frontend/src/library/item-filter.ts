import type { Arrival, Item, Kind, Visibility, WorkerState } from '@/proto/store'
import { reasonsOf, type Reason } from './backlog.ts'
import { haystack, indexed, textTest, type Haystack } from './user-library.ts'

export type ItemSort = 'newest' | 'oldest' | 'title' | 'largest'

export type ItemFilter = {
  q: string
  kind: 'all' | Kind
  format: string
  visibility: 'all' | Visibility
  state: 'all' | WorkerState
  reason: 'all' | Reason
  sort: ItemSort
}

export const NO_FILTER: ItemFilter = { q: '', kind: 'all', format: 'all', visibility: 'all', state: 'all', reason: 'all', sort: 'newest' }

const ORDER: Record<ItemSort, (a: Item, b: Item) => number> = {
  newest: (a, b) => b.createdAt - a.createdAt,
  oldest: (a, b) => a.createdAt - b.createdAt,
  title: (a, b) => indexed(a).name.localeCompare(indexed(b).name),
  largest: (a, b) => b.file.size - a.file.size,
}

export function filterItems(items: readonly Item[], filter: ItemFilter, ownerName?: (item: Item) => string): Item[] {
  const matches = textTest(filter.q)
  const owners = new Map<string, Haystack>()
  const ownerOf = (item: Item) => {
    const name = ownerName?.(item) ?? ''
    if (!owners.has(name)) owners.set(name, haystack(name))
    return owners.get(name)!
  }
  return items
    .filter((item) =>
      (filter.kind === 'all' || item.kind === filter.kind)
      && (filter.format === 'all' || item.file.ext.toLowerCase() === filter.format)
      && (filter.visibility === 'all' || item.visibility === filter.visibility)
      && (filter.state === 'all' || item.job.state === filter.state)
      && (filter.reason === 'all' || reasonsOf(item).includes(filter.reason))
      && (!filter.q || matches(indexed(item).all, ownerOf(item))))
    .sort(ORDER[filter.sort])
}

export function filterArrivals(arrivals: readonly Arrival[], { q, kind, format }: ItemFilter): Arrival[] {
  const matches = textTest(q)
  return arrivals.filter((arrival) => (kind === 'all' || arrival.kind === kind) && format === 'all' && matches(haystack(arrival.title, ...arrival.authors)))
}

export const formatsOf = (items: readonly Item[]): string[] =>
  [...new Set(items.map((item) => item.file.ext.toLowerCase()).filter(Boolean))].sort()

export function kindCounts(items: readonly Item[]): Record<'all' | Kind, number> {
  const counts = { all: items.length, book: 0, journal: 0, document: 0, media: 0, image: 0 }
  for (const item of items) if (item.kind in counts) counts[item.kind] += 1
  return counts
}
