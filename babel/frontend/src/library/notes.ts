export type NoteFormat = 'notebook' | 'pdf' | 'epub'
export type NoteKind = 'typed' | 'highlight' | 'ink'
export type InkOrigin = 'person' | 'machine'

export type NoteHit = {
  id: string
  revision: string
  kind: NoteKind
  origin?: InkOrigin | null
  title: string
  page: number
  sourcePage: number | null
  text: string
  snippet: string
  owner: boolean
  ownerName?: string | null
  shared: boolean
  format: NoteFormat
  itemId: string | null
  notebook?: string | null
}

export type InkPage = Pick<NoteHit, 'revision' | 'title' | 'page' | 'format' | 'notebook'>
export type NotesAnswer = { enabled: boolean; total: number; hits: NoteHit[]; possibleInk: InkPage[] }
export type WholePage = { hits: NoteHit[]; shared: boolean; owner: boolean; digest: string | null; unread: number }
export type NotePage = Omit<NoteHit, 'id' | 'kind' | 'origin' | 'text' | 'snippet'> & { passages: NoteHit[] }

export type SheetLook = 'notebook' | 'pdf' | 'epub' | 'added' | 'tablet'
export type Sheet = { look: SheetLook; number: number; tablet: number | null }

export const NOTES_ON_A_PAGE = 25
export const LONGEST_QUERY = 160
const FURTHEST = 10_000
export const LANES: readonly NoteFormat[] = ['notebook', 'pdf', 'epub']

const PLAIN_LETTER = /^[\x20-\x7e]$/

export function queryOf(typed: string): string {
  const words = typed.replace(/\s+/g, ' ').trim()
  return PLAIN_LETTER.test(words) ? '' : words
}

export const wordsIn = (query: string): string[] =>
  [...new Set(query.toLowerCase().split(/[\s"“”]+/).map((word) => word.replace(/\*$/, '')).filter(Boolean))]

export const isUnconfirmed = ({ kind, origin }: Pick<NoteHit, 'kind' | 'origin'>): boolean => kind === 'ink' && origin !== 'person'

export function pagesOf(hits: readonly NoteHit[]): NotePage[] {
  const pages = new Map<string, NotePage>()
  for (const hit of hits) {
    const known = pages.get(hit.revision)
    if (known) {
      known.passages.push(hit)
      known.shared ||= hit.shared
      continue
    }
    const { id: _id, kind: _kind, origin: _origin, text: _text, snippet: _snippet, ...page } = hit
    pages.set(hit.revision, { ...page, passages: [hit] })
  }
  return [...pages.values()]
}

const laneOf = (format: NoteFormat): NoteFormat => (LANES.includes(format) ? format : 'notebook')

export function lanesOf(hits: readonly NoteHit[]): { format: NoteFormat; pages: NotePage[] }[] {
  const pages = pagesOf(hits)
  return LANES.map((format) => ({ format, pages: pages.filter((page) => laneOf(page.format) === format) })).filter((lane) => lane.pages.length > 0)
}

export function sheetOf({ format, page, sourcePage }: Pick<NoteHit, 'format' | 'page'> & { sourcePage?: number | null }): Sheet {
  if (format === 'epub') return { look: 'epub', number: page, tablet: null }
  if (format !== 'pdf') return { look: 'notebook', number: page, tablet: null }
  if (!sourcePage) return { look: sourcePage === undefined ? 'tablet' : 'added', number: page, tablet: null }
  return { look: 'pdf', number: sourcePage, tablet: page === sourcePage ? null : page }
}

export const answersOf = (total: number): number => Math.min(Math.ceil(total / NOTES_ON_A_PAGE), Math.floor(FURTHEST / NOTES_ON_A_PAGE) + 1)

export const pageToRead = ({ format, sourcePage }: Pick<NoteHit, 'format' | 'sourcePage'>): number | null => (format === 'pdf' && sourcePage ? sourcePage : null)

export const textOf = (passages: readonly NoteHit[]): string => passages.map(({ text }) => text.trim()).filter(Boolean).join('\n\n')

export function withShare(answer: NotesAnswer, revision: string, shared: boolean): NotesAnswer {
  const changes = (hit: NoteHit) => hit.revision === revision && !isUnconfirmed(hit) && hit.shared !== shared
  return answer.hits.some(changes) ? { ...answer, hits: answer.hits.map((hit) => (changes(hit) ? { ...hit, shared } : hit)) } : answer
}
