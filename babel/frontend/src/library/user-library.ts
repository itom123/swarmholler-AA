/**
 * Search over the signed-in member's own uploaded items.
 *
 * Uploads live in the user-library database, not in the legacy D1–D5 indexes or Source Z. Because the
 * server already sends a member's own items with client state, the search page can check this shelf
 * synchronously on every search and rank its hits ahead of the network catalogues: a book the member
 * already uploaded is immediately readable, with no live download and no allowance spent.
 */
import type { Item, ItemMeta, MetaField } from '@/proto/store'

export type UploadQuery = { q: string; title?: string; author?: string }
export type UploadMatch = { item: Item; meta: ItemMeta; score: number }

type Token = { text: string; compact: string }

const EMPTY = (value: unknown) => value === '' || value === null || value === undefined || (Array.isArray(value) && value.length === 0)
const WORD = /[\p{L}\p{N}]+/gu

/** Case- and diacritic-insensitive form used for matching and ordering. */
export const normalizeUploadText = (value: unknown): string =>
  String(value ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()

const compactForm = (value: string) => value.replace(/[^\p{L}\p{N}]+/gu, '')
const wordsOf = (value: string) => normalizeUploadText(value).match(WORD) ?? []

function tokenize(value: string | undefined): Token[] {
  const tokens: Token[] = []
  for (const raw of normalizeUploadText(value).split(' ')) {
    const bare = raw.replace(/^\*+|\*+$/g, '')
    if (!bare) continue
    // ISBNs and similar identifiers are often typed with hyphens; keep the digits together.
    if (/^[\d-]+$/.test(bare) && bare.replace(/-/g, '').length >= 6) {
      const digits = bare.replace(/-/g, '')
      tokens.push({ text: digits, compact: digits })
      continue
    }
    for (const piece of bare.split(/[^\p{L}\p{N}]+/u)) if (piece) tokens.push({ text: piece, compact: compactForm(piece) })
  }
  return tokens
}

function matches(words: string[], compactHaystack: string, token: Token): boolean {
  if (words.some((word) => word.startsWith(token.text))) return true
  return token.compact.length >= 4 && compactHaystack.includes(token.compact)
}

function asList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((entry) => String(entry)).filter(Boolean)
  if (typeof value === 'string' && value.trim()) return [value]
  return []
}

/**
 * Item metadata with enrichment suggestions standing in only for fields the member has not filled yet.
 * Once a member edits or accepts a field, `item.meta` wins.
 */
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

/**
 * Every query token must match, AND-style. `q` searches the whole record (title, authors, subjects,
 * identifiers, description, filename); the optional `title` and `author` fields narrow to those parts.
 * Hits are ranked with title matches first, then author, then subject/description matches.
 */
export function searchUploads(items: Item[], ownerId: number | null | undefined, query: UploadQuery): UploadMatch[] {
  if (ownerId == null) return []
  const qTokens = tokenize(query.q)
  const titleTokens = tokenize(query.title)
  const authorTokens = tokenize(query.author)
  if (!qTokens.length && !titleTokens.length && !authorTokens.length) return []
  const qText = normalizeUploadText(query.q)
  const out: UploadMatch[] = []

  for (const item of items) {
    if (item.ownerId !== ownerId || item.deletedAt !== null) continue
    const meta = uploadMeta(item)
    const titleHay = normalizeUploadText([meta.title, meta.subtitle].join(' '))
    const authorHay = normalizeUploadText(meta.authors.join(' '))
    const subjectHay = normalizeUploadText([...meta.subjects, ...meta.keywords].join(' '))
    const allHay = normalizeUploadText([
      meta.title, meta.subtitle, ...meta.authors, ...meta.subjects, ...meta.keywords,
      meta.publisher, meta.isbn, meta.issn, meta.doi, meta.journalName, meta.volume, meta.issue, meta.pages,
      meta.language, meta.year ?? '', meta.description, meta.abstract,
      item.file?.name, item.file?.ext, item.kind === 'journal' ? 'journal article' : 'book',
    ].join(' '))

    const titleWords = wordsOf(titleHay)
    const authorWords = wordsOf(authorHay)
    const allWords = wordsOf(allHay)
    const titleCompact = compactForm(titleHay)
    const authorCompact = compactForm(authorHay)
    const allCompact = compactForm(allHay)

    if (!qTokens.every((token) => matches(allWords, allCompact, token))) continue
    if (!titleTokens.every((token) => matches(titleWords, titleCompact, token))) continue
    if (!authorTokens.every((token) => matches(authorWords, authorCompact, token))) continue

    let score = 0
    if (qText) {
      if (titleHay === qText) score += 1000
      else if (titleHay.startsWith(qText)) score += 500
      else if (titleHay.includes(qText)) score += 250
    }
    for (const token of [...qTokens, ...titleTokens]) {
      if (titleWords.some((word) => word.startsWith(token.text))) score += 40
      else if (token.compact.length >= 4 && titleCompact.includes(token.compact)) score += 36
    }
    for (const token of [...qTokens, ...authorTokens]) {
      if (authorWords.some((word) => word.startsWith(token.text))) score += 25
      else if (token.compact.length >= 4 && authorCompact.includes(token.compact)) score += 20
    }
    for (const token of [...qTokens, ...titleTokens]) {
      for (const word of wordsOf(subjectHay)) if (word.startsWith(token.text)) { score += 8; break }
    }
    out.push({ item, meta, score })
  }

  out.sort((a, b) => b.score - a.score || b.item.updatedAt - a.item.updatedAt || a.meta.title.localeCompare(b.meta.title))
  return out
}
