export type Proof = 'isbn' | 'publisher' | 'year'
export type Edition = { title: string; subtitle: string | null; authors: string[]; year: number | null; publisher: string | null; isbn: string | null; language: string | null; pages: number | null; proof: Proof[] }
export type Article = { journal_name?: string | null; year?: number | null; volume?: string | null; issue?: string | null; pages?: string | null; doi?: string | null; issn?: string | null; title?: string | null; authors?: string[] }
export type Work = { title: string; subtitle?: string; authors: string[]; kind: 'book' | 'journal'; item: string | null; isNear: boolean; article?: Article | null }
export type Line = { page?: number; chapter?: number; text: string }
export type Recognised = { state: 'known'; work: Work; lines: Line[] } | { state: 'unread' | 'silent' | 'unknown' }
export type Patch = Record<string, string | number | string[] | null>

const isSaid = (value: unknown) => (Array.isArray(value) ? value.length > 0 : value !== null && value !== undefined && value !== '')
const said = (values: Record<string, unknown>) => Object.fromEntries(Object.entries(values).filter(([, value]) => isSaid(value))) as Patch
const plain = (text: string) => text.toLocaleLowerCase().replace(/[\p{P}\p{S}\s]+/gu, ' ').trim()

export const keyOf = (title: string, authors: readonly string[]) => [title, ...authors].map(plain).filter(Boolean).join('|')

export function workPatch(work: Work, isBook: boolean): Patch {
  const { article } = work
  if (isBook) return said({ title: work.title, subtitle: work.subtitle, authors: work.authors })
  if (work.kind === 'book') return said({ journalName: work.title })
  return said({
    title: article?.title || work.title, authors: article?.authors?.length ? article.authors : work.authors, journalName: article?.journal_name, year: article?.year,
    volume: article?.volume, issue: article?.issue, pages: article?.pages, doi: article?.doi, issn: article?.issn,
  })
}

const familyOf = (name: string) => plain(name).split(' ').at(-1) ?? ''

function withoutOthers(authors: string[], named: readonly string[]): string[] {
  const words = new Set(plain(named.join(' ')).split(' '))
  const kept = authors.filter((name) => words.has(familyOf(name)))
  return kept.length ? kept : authors
}

export function editionPatch(edition: Edition, work: Work | null, isBook: boolean): Patch {
  const named = work ? workPatch(work, isBook) : {}
  if (!isBook) return { ...named, ...said({ year: edition.year }) }
  return { ...named, ...(work && { authors: withoutOthers(work.authors, edition.authors) }), ...said({ year: edition.year, publisher: edition.publisher, isbn: edition.isbn }) }
}

const same = (one: unknown, other: unknown) => JSON.stringify(one ?? null) === JSON.stringify(other ?? null)

export const isTaken = (meta: Record<string, unknown>, patch: Patch) => Object.entries(patch).every(([field, value]) => same(meta[field], value))

export function chosen(meta: Record<string, unknown>, before: Patch, last: Patch, next: Patch | null): { patch: Patch; before: Patch } {
  const back = Object.fromEntries(Object.entries(before).filter(([field]) => same(meta[field], last[field])))
  if (!next) return { patch: back, before: {} }
  const was = { ...meta, ...back } as Patch
  return { patch: { ...back, ...next }, before: Object.fromEntries(Object.keys(next).map((field) => [field, was[field] ?? null])) }
}

export const grouped = (isbn: string) => (/^97[89]\d{10}$/.test(isbn) ? `${isbn.slice(0, 3)} ${isbn.slice(3)}` : isbn)
