import type { Item } from '@/proto/store'
import { indexed, itemNamed, textTest } from './user-library.ts'

export type Mark = { page: number; label: string; name: string; at: number }
export type Card = {
  id: string
  page: string
  last: string
  share: number
  status: 'unread' | 'reading' | 'finished'
  openedAt: number
  addedAt: number
  aspect: number | null
  chosenCloth?: string | null
  shelf: string | null
  marks: Mark[]
}
export type ShelfName = { id: string; name: string }
export type Stock = { books: Card[]; shelves: ShelfName[] }
export type Shelved = Card & { item: Item }

export type Group = 'all' | 'reading' | 'finished' | 'bookmarked'
export type Order = 'recent' | 'added' | 'title' | 'author'
export type ShelfFilter = { q: string; group: Group; shelf: string; order: Order }

export const ANY_SHELF = 'all'
export const NO_SHELF = 'none'
export const NO_FILTER: ShelfFilter = { q: '', group: 'all', shelf: ANY_SHELF, order: 'recent' }

const FITS: Record<Group, (card: Card) => boolean> = {
  all: () => true,
  reading: ({ status }) => status === 'reading',
  finished: ({ status }) => status === 'finished',
  bookmarked: ({ marks }) => marks.length > 0,
}

const nameOf = ({ item }: Shelved) => indexed(item).name
const surname = ({ item }: Shelved) => indexed(item).meta.authors[0]?.trim().split(/\s+/).at(-1) ?? '\uffff'

const ORDERS: Record<Order, (a: Shelved, b: Shelved) => number> = {
  recent: (a, b) => b.openedAt - a.openedAt,
  added: (a, b) => b.addedAt - a.addedAt,
  title: (a, b) => nameOf(a).localeCompare(nameOf(b)),
  author: (a, b) => surname(a).localeCompare(surname(b)) || nameOf(a).localeCompare(nameOf(b)),
}

type Library = { items: readonly Item[]; viewerId: number | null }

export function shelvedIn(stock: Stock | null, library: Library, leaving: ReadonlySet<string>): Shelved[] {
  const found = (stock?.books ?? []).filter(({ id }) => !leaving.has(id)).map((card) => ({ ...card, item: itemNamed(card.id, library) }))
  return found.filter((book): book is Shelved => book.item !== null).sort(ORDERS.recent)
}

export function filterBooks(books: readonly Shelved[], { q, group, shelf, order }: ShelfFilter) {
  const matches = textTest(q)
  const found = books.filter((book) => (shelf === ANY_SHELF || (book.shelf ?? NO_SHELF) === shelf) && (!q || matches(indexed(book.item).all)))
  const counts = Object.fromEntries(Object.entries(FITS).map(([name, fits]) => [name, found.filter(fits).length])) as Record<Group, number>
  return { counts, results: found.filter(FITS[group]).sort(ORDERS[order]) }
}

export const MOST_NAME = 40
export const tidyName = (name: string) => name.replace(/\s+/g, ' ').trim().slice(0, MOST_NAME)
