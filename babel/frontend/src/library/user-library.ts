import { KIND_LABEL, type Item, type ItemMeta, type MetaField } from '@/proto/store'

export type UploadQuery = { q: string; title?: string; author?: string }
export type UploadMatch = { item: Item; meta: ItemMeta; score: number }
export type Haystack = { text: string; words: string[]; compact: string }
export type Indexed = { item: Item; meta: ItemMeta; name: string; all: Haystack; title: Haystack; author: Haystack; subject: Haystack }

type Token = { text: string; compact: string }

const EMPTY = (value: unknown) => value === '' || value === null || value === undefined || (Array.isArray(value) && value.length === 0)
const WORD = /[\p{L}\p{N}]+/gu

export const normalizeUploadText = (value: unknown): string =>
  String(value ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()

const compactForm = (value: string) => value.replace(/[^\p{L}\p{N}]+/gu, '')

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
  const found = [extra.collection, extra.relative_path, extra.original_filename, extra.asset_role]
  const entry: Indexed = {
    item,
    meta,
    name: meta.title || item.file.name,
    title: haystack(meta.title, meta.subtitle),
    author: haystack(...meta.authors),
    subject: haystack(...meta.subjects, ...meta.keywords, ...found),
    all: haystack(
      meta.title, meta.subtitle, ...meta.authors, ...meta.subjects, ...meta.keywords,
      meta.publisher, meta.isbn, meta.issn, meta.doi, meta.journalName, meta.volume, meta.issue, meta.pages,
      meta.language, meta.year ?? '', meta.description, meta.abstract,
      item.file.name, item.file.ext, item.file.sha256, KIND_LABEL[item.kind] ?? item.kind, ...found,
    ),
  }
  known.set(item, entry)
  return entry
}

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
    if (item.deletedAt !== null || (item.ownerId !== viewerId && item.visibility !== 'public')) continue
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
