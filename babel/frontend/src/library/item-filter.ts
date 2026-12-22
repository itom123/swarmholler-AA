import type { Item, Kind, Visibility, WorkerState } from '@/proto/store'
import { haystack, textTest, uploadMeta, type Haystack } from './user-library'

export type ItemSort = 'newest' | 'oldest' | 'title' | 'largest'

export type ItemFilter = {
  q: string
  title: string
  author: string
  kind: 'all' | Kind
  format: string
  visibility: 'all' | Visibility
  state: 'all' | WorkerState
  sort: ItemSort
}

export const NO_FILTER: ItemFilter = { q: '', title: '', author: '', kind: 'all', format: 'all', visibility: 'all', state: 'all', sort: 'newest' }

export type IndexedItem = { item: Item; all: Haystack; title: Haystack; author: Haystack; name: string }

export function indexItems(items: readonly Item[], ownerName: (item: Item) => string = () => ''): IndexedItem[] {
  return items.map((item) => {
    const meta = uploadMeta(item)
    return {
      item,
      name: meta.title || item.file.name,
      title: haystack([meta.title, meta.subtitle].join(' ')),
      author: haystack(meta.authors.join(' ')),
      all: haystack([
        meta.title, meta.subtitle, ...meta.authors, ...meta.subjects, ...meta.keywords,
        meta.publisher, meta.isbn, meta.issn, meta.doi, meta.journalName, meta.language, meta.year ?? '',
        item.file.name, item.file.ext, item.file.sha256, ownerName(item),
      ].join(' ')),
    }
  })
}

const ORDER: Record<ItemSort, (a: IndexedItem, b: IndexedItem) => number> = {
  newest: (a, b) => b.item.createdAt - a.item.createdAt,
  oldest: (a, b) => a.item.createdAt - b.item.createdAt,
  title: (a, b) => a.name.localeCompare(b.name),
  largest: (a, b) => b.item.file.size - a.item.file.size,
}

export function filterItems(index: readonly IndexedItem[], filter: ItemFilter): Item[] {
  const any = textTest(filter.q)
  const title = textTest(filter.title)
  const author = textTest(filter.author)
  return index
    .filter(({ item, all, title: titleHay, author: authorHay }) =>
      (filter.kind === 'all' || item.kind === filter.kind)
      && (filter.format === 'all' || item.file.ext.toLowerCase() === filter.format)
      && (filter.visibility === 'all' || item.visibility === filter.visibility)
      && (filter.state === 'all' || item.job.state === filter.state)
      && any(all) && title(titleHay) && author(authorHay))
    .sort(ORDER[filter.sort])
    .map(({ item }) => item)
}

export const formatsOf = (items: readonly Item[]): string[] =>
  [...new Set(items.map((item) => item.file.ext.toLowerCase()).filter(Boolean))].sort()

export function kindCounts(items: readonly Item[]): Record<'all' | Kind, number> {
  const counts = { all: items.length, book: 0, journal: 0, document: 0, media: 0, image: 0 }
  for (const item of items) if (item.kind in counts) counts[item.kind] += 1
  return counts
}
