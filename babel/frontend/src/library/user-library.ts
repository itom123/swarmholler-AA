import { KIND_LABEL, type Item, type ItemMeta, type MetaField } from '@/proto/store'

export type UploadQuery = { q: string; title?: string; author?: string }
export type UploadMatch = { item: Item; meta: ItemMeta; score: number }

type Token = { text: string; compact: string }

const EMPTY = (value: unknown) => value === '' || value === null || value === undefined || (Array.isArray(value) && value.length === 0)
const WORD = /[\p{L}\p{N}]+/gu

export const normalizeUploadText = (value: unknown): string =>
  String(value ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()

const compactForm = (value: string) => value.replace(/[^\p{L}\p{N}]+/gu, '')
const wordsOf = (value: string) => normalizeUploadText(value).match(WORD) ?? []

export type Haystack = { words: string[]; compact: string }

export function haystack(value: string): Haystack {
  const text = normalizeUploadText(value)
  return { words: wordsOf(text), compact: compactForm(text) }
}

export function textTest(query: string): (hay: Haystack) => boolean {
  const tokens = tokenize(query)
  return (hay) => tokens.every((token) => matches(hay.words, hay.compact, token))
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

function matches(words: string[], compactHaystack: string, token: Token): boolean {
  if (words.some((word) => word.startsWith(token.text))) return true
  return token.compact.length >= 4 && compactHaystack.includes(token.compact)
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

export function searchUploads(items: Item[], ownerId: number | null | undefined, query: UploadQuery, limit = Number.POSITIVE_INFINITY): UploadMatch[] {
  if (ownerId == null) return []
  const qTokens = tokenize(query.q)
  const titleTokens = tokenize(query.title)
  const authorTokens = tokenize(query.author)
  if (!qTokens.length && !titleTokens.length && !authorTokens.length) return []
  const qText = normalizeUploadText(query.q)
  const out: UploadMatch[] = []

  for (const item of items) {
    if (item.deletedAt !== null) continue
    if (item.ownerId !== ownerId && item.visibility !== 'public') continue
    const meta = uploadMeta(item)
    const extra = item.extra ?? {}
    const extraText = [extra.collection, extra.relative_path, extra.original_filename, extra.asset_role].map((value) => String(value ?? '')).join(' ')
    const titleHay = normalizeUploadText([meta.title, meta.subtitle].join(' '))
    const authorHay = normalizeUploadText(meta.authors.join(' '))
    const subjectHay = normalizeUploadText([...meta.subjects, ...meta.keywords, extraText].join(' '))
    const allHay = normalizeUploadText([
      meta.title, meta.subtitle, ...meta.authors, ...meta.subjects, ...meta.keywords,
      meta.publisher, meta.isbn, meta.issn, meta.doi, meta.journalName, meta.volume, meta.issue, meta.pages,
      meta.language, meta.year ?? '', meta.description, meta.abstract,
      item.file?.name, item.file?.ext, KIND_LABEL[item.kind] ?? item.kind, extraText,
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
  return out.slice(0, Math.max(0, limit))
}
