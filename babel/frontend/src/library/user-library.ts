import type { Arrival, Item, ItemMeta, MetaField } from '@/proto/store'

export type UploadQuery = { q: string; title?: string; author?: string }
export type UploadMatch = { item: Item; meta: ItemMeta; score: number }
export type Haystack = { text: string; words: string[]; compact: string }
export type Indexed = { item: Item; meta: ItemMeta; name: string; all: Haystack; title: Haystack; author: Haystack; subject: Haystack }

type Token = { text: string; compact: string }

export type Book = Item | Arrival
type Stock = { items: readonly Item[]; arrivals: readonly Arrival[]; viewerId: number | null }

const EMPTY = (value: unknown) => value === '' || value === null || value === undefined || (Array.isArray(value) && value.length === 0)
const WORD = /[\p{L}\p{N}]+/gu

export const normalizeUploadText = (value: unknown): string =>
  String(value ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()

const compactForm = (value: string) => value.replace(/[^\p{L}\p{N}]+/gu, '')
const fileStem = (value: unknown) => String(value ?? '').replace(/\.[A-Za-z0-9]{1,8}$/, '')

export function haystack(...parts: unknown[]): Haystack {
  const text = normalizeUploadText(parts.join(' '))
  return { text, words: text.match(WORD) ?? [], compact: compactForm(text) }
}

function tokenize(value: string | undefined): Token[] {
  const tokens: Token[] = []
  for (const raw of normalizeUploadText(value).split(' ')) {
    const bare = raw.replace(/^\*+|\*+$/g, '')
    if (!bare) continue
    if (/^[\d-]+$/.test(bare) && bare.replace(/-/g, '').length >= 6) {
      const digits = bare.replace(/-/g, '')
      tokens.push({ text: digits, compact: digits })
      continue
    }
    for (const piece of bare.split(/[^\p{L}\p{N}]+/u)) if (piece) tokens.push({ text: piece, compact: compactForm(piece) })
  }
  return tokens
}

const startsWord = (hay: Haystack, token: Token) => hay.words.some((word) => word.startsWith(token.text))
const insideText = (hay: Haystack, token: Token) => token.compact.length >= 4 && hay.compact.includes(token.compact)
const has = (hay: Haystack, token: Token) => startsWord(hay, token) || insideText(hay, token)

export function textTest(query: string): (...hays: Haystack[]) => boolean {
  const tokens = tokenize(query)
  return (...hays) => tokens.every((token) => hays.some((hay) => has(hay, token)))
}

function asList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((entry) => String(entry)).filter(Boolean)
  if (typeof value === 'string' && value.trim()) return [value]
  return []
}

const THESIS = /^(?:an? )?(?:\w+ (?:university|college) )?(?:doctoral|ph\.?\s?d\.?|d\.?phil\.?|m\.?phil\.?|master['’]?s) (?:thesis|dissertation)\b/i

export function webAddress({ extra }: Item): string | null {
  const address = (extra?.web_page as { address?: unknown } | undefined)?.address
  return typeof address === 'string' && address.startsWith('https://') ? address : null
}

export const isThesis = ({ extra, meta }: Item): boolean => !!extra?.thesis_file || [meta.subtitle, meta.description].some((said) => THESIS.test(said ?? ''))

export function mayLeave(item: Item): boolean {
  const { isbn, doi, publisher, issn } = uploadMeta(item)
  return item.visibility === 'public' || !isThesis(item) && [isbn, doi, publisher, issn].some((value) => !!value?.trim())
}

export function uploadMeta(item: Item): ItemMeta {
  const meta = { ...item.meta } as Record<MetaField, unknown>
  const suggested = item.suggestion?.fields as Record<string, unknown> | undefined
  if (suggested) {
    for (const key of Object.keys(meta) as MetaField[]) {
      if (EMPTY(meta[key]) && !EMPTY(suggested[key])) meta[key] = suggested[key]
    }
  }
  meta.title = typeof meta.title === 'string' ? meta.title : ''
  meta.subtitle = typeof meta.subtitle === 'string' ? meta.subtitle : ''
  meta.authors = asList(meta.authors)
  meta.subjects = asList(meta.subjects)
  meta.keywords = asList(meta.keywords)
  return meta as unknown as ItemMeta
}

const known = new WeakMap<Item, Indexed>()

export function indexed(item: Item): Indexed {
  const ready = known.get(item)
  if (ready) return ready
  const meta = uploadMeta(item)
  const extra = item.extra ?? {}
  const filenames = haystack(fileStem(item.file.name), fileStem(extra.original_filename))
  const entry: Indexed = {
    item,
    meta,
    name: meta.title || item.file.name,
    title: haystack(meta.title, meta.subtitle),
    author: haystack(...meta.authors),
    subject: haystack(...meta.subjects, ...meta.keywords),
    all: haystack(
      meta.title, meta.subtitle, ...meta.authors, ...meta.subjects, ...meta.keywords,
      meta.publisher, meta.isbn, meta.issn, meta.doi, meta.journalName, meta.volume, meta.issue, meta.pages,
      meta.language, meta.year ?? '', meta.description, meta.abstract,
      filenames.text,
    ),
  }
  known.set(item, entry)
  return entry
}

const isHere = (item: Item) => item.deletedAt === null
const sameFile = (a: Item, b: Item) => a.file.sha256 === b.file.sha256

export const isEntry = (item: Item): boolean => !item.shownAs
export const isKept = (item: Item): boolean => item.keptAt !== undefined
export const isMine = (item: Item, viewerId: number | null): boolean => item.ownerId === viewerId || isKept(item)
export const readingName = ({ id, readsAs }: Item): string => readsAs ?? id
export const isArrival = (book: Book): book is Arrival => 'itemId' in book

export const labelOf = (book: Book): { title: string; authors: readonly string[] } =>
  isArrival(book) ? book : { title: indexed(book).name, authors: indexed(book).meta.authors }

export function entryOf(item: Item, items: readonly Item[]): Item | null {
  if (isHere(item)) return items.find((other) => other.id === item.shownAs && isHere(other)) ?? item
  return items.find((other) => isHere(other) && isEntry(other) && sameFile(other, item) && (other.visibility === 'public' || other.ownerId === item.ownerId)) ?? null
}

export function itemNamed(name: string, { items, viewerId }: Omit<Stock, 'arrivals'>): Item | null {
  const named = items.filter((item) => isHere(item) && isEntry(item) && readingName(item) === name)
  const own = named.filter((item) => isMine(item, viewerId))
  const shared = named.filter(({ visibility }) => visibility === 'public')
  const first = [own, shared].find((list) => list.length) ?? named
  return first.find(({ id }) => id === name) ?? first[0] ?? null
}

export function bookAt(id: string, { items, arrivals, viewerId }: Stock): Book | null {
  const item = items.find((entry) => entry.id === id)
  if (item) return entryOf(item, items)
  const arrival = arrivals.find((entry) => entry.id === id && entry.state !== 'offered')
  if (!arrival) return itemNamed(id, { items, viewerId })
  if (arrival.state !== 'ready') return arrival
  const made = items.find((entry) => entry.id === arrival.itemId)
  return made ? entryOf(made, items) : null
}

export const canAdd = (item: Item, items: readonly Item[], viewerId: number | null): boolean =>
  viewerId !== null && isHere(item) && item.visibility === 'public' && !items.some((own) => isMine(own, viewerId) && isHere(own) && sameFile(own, item))

export const onTheWay = (arrivals: readonly Arrival[]): Arrival[] => arrivals.filter(({ state }) => state === 'coming' || state === 'failed')

export function searchUploads(items: readonly Item[], viewerId: number | null | undefined, query: UploadQuery): UploadMatch[] {
  if (viewerId == null) return []
  const q = tokenize(query.q)
  const title = tokenize(query.title)
  const author = tokenize(query.author)
  if (!q.length && !title.length && !author.length) return []
  const phrase = normalizeUploadText(query.q)
  const inTitle = [...q, ...title]
  const byAuthor = [...q, ...author]
  const matches: UploadMatch[] = []

  for (const item of items) {
    if (!isHere(item) || !isEntry(item) || (item.ownerId !== viewerId && item.visibility !== 'public')) continue
    const entry = indexed(item)
    if (!q.every((token) => has(entry.all, token)) || !title.every((token) => has(entry.title, token)) || !author.every((token) => has(entry.author, token))) continue
    let score = 0
    if (phrase) {
      if (entry.title.text === phrase) score += 1000
      else if (entry.title.text.startsWith(phrase)) score += 500
      else if (entry.title.text.includes(phrase)) score += 250
    }
    for (const token of inTitle) {
      score += startsWord(entry.title, token) ? 40 : insideText(entry.title, token) ? 36 : 0
      if (startsWord(entry.subject, token)) score += 8
    }
    for (const token of byAuthor) score += startsWord(entry.author, token) ? 25 : insideText(entry.author, token) ? 20 : 0
    matches.push({ item, meta: entry.meta, score })
  }
  return matches.sort((a, b) => b.score - a.score || b.item.updatedAt - a.item.updatedAt || a.meta.title.localeCompare(b.meta.title))
}
