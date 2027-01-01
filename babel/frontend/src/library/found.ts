import type { ReactElement } from 'react'
import { foundAs, type FoundDetails, type FoundResult } from './found-name.ts'
import type { LiveAllowance, LiveRow } from './live-types'
import { languageCode } from './names.ts'
import type { Action, Job, LibraryRecord } from './types'

export type Deed = 'read' | 'add' | 'download'
export type Kind = FoundDetails['kind']
export type Names = { own: readonly string[]; also?: readonly string[] }

export type Place =
  | { at: 'nowhere'; jobId: string | null }
  | { at: 'coming'; share: number | null; stop?: () => void }
  | { at: 'failed'; why: string; found: string | null; kept: boolean; again: 'read' | 'add' }
  | { at: 'here'; file: string; link: ReactElement | null; open: (line?: string) => void }

export type Here = 'file' | 'title' | null

export type Vault = {
  reads: (format: string) => boolean
  takes: (format: string, kind: Kind) => boolean
  place: (names: Names) => Place
  placeOfJob: (jobId: string) => Place
  here: (names: Names, details: FoundDetails) => Here
  waiting: (jobs: readonly Job[]) => number
  read: (result: FoundResult, details: FoundDetails) => Promise<void>
  add: (result: FoundResult, details: FoundDetails) => Promise<void>
  addJob: (jobId: string) => Promise<string | null>
  look: () => void
  warm: () => void
}

type Own = { id: string; deletedAt: number | null; found?: readonly string[]; keptAt?: number; ownerId?: number; file?: { md5?: string | null }; meta?: { title: string; authors: readonly string[]; year: number | null } }
type Arriving = { found: string; state: 'offered' | 'coming' | 'ready' | 'failed'; jobId: string | null; itemId: string | null }
type Refused = { error: string | null; jobId: string | null; createdAt: number }

export type Stock<I, A> = { items: ReadonlyMap<string, I>; named: ReadonlyMap<string, I>; arrivals: ReadonlyMap<string, A>; jobs: ReadonlyMap<string, A>; sums: ReadonlySet<string>; titles: ReadonlySet<string> }
export type Spot<I, A> = { at: 'here'; item: I } | { at: 'coming' | 'failed' | 'offered'; arrival: A } | { at: 'nowhere' }

const BECOMES = new Map([...['lit', 'mobi', 'azw', 'azw3', 'fb2', 'fb2.zip'].map((format) => [format, 'epub'] as const), ['djvu', 'pdf'], ['djv', 'pdf']])
const ARTICLE = 'Journal article'
const ARTICLE_FORMATS = new Set(['pdf', 'epub'])
const REFUSED_WITH_ITS_FILE = new Set(['no_space', 'too_large', 'unreadable'])
const FILE_MS = 24 * 3_600_000
const NOWHERE = { at: 'nowhere' } as const

const extension = (format: string | null | undefined) => (format ?? '').trim().replace(/^\./, '').toLowerCase()
export const isConverted = (format: string | null | undefined) => BECOMES.has(extension(format))
export const arrivesAs = (format: string | null | undefined) => BECOMES.get(extension(format)) ?? extension(format)

export function deedsFor(format: string | null | undefined, kind: Kind, { reads, takes }: Pick<Vault, 'reads' | 'takes'>): Deed[] {
  const arrives = arrivesAs(format)
  if (arrives && !takes(arrives, kind)) return ['download']
  return reads(arrives) ? ['read', 'add', 'download'] : ['add', 'download']
}

const leftOf = ({ remaining, unlimited, pool_known, pool_remaining }: LiveAllowance) => (unlimited ? (pool_known && pool_remaining) || 0 : remaining)

export function asksFirst(free: boolean, allowance: LiveAllowance | null | undefined, waiting = 0): boolean {
  const left = allowance ? leftOf(allowance) : 0
  return !free && left > 0 && left - waiting <= 1
}

export function zlibWaiting(jobs: readonly Job[], arrivals: readonly (Arriving & { share: number | null })[]): number {
  const listed = new Set<string | null>(jobs.map(({ id }) => id))
  return jobs.filter(({ mode, status }) => mode === 'Source Z live' && (status === 'queued' || status === 'preparing')).length
    + arrivals.filter(({ found, state, share, jobId }) => found.startsWith('zlive:') && state === 'coming' && share === null && !listed.has(jobId)).length
}

export const isSaved = (row: LiveRow) => row.local.state === 'verified'

export function resultOfRow(row: LiveRow): FoundResult {
  const { md5, source_id } = row.local
  return isSaved(row) && md5 && source_id ? { mode: 'file', md5, id: source_id } : { mode: 'zlive', id: row.id }
}

export function namesOfRow(row: LiveRow): Required<Names> {
  const { state, md5 } = row.local
  const own = foundAs(resultOfRow(row))
  const all = [foundAs({ mode: 'zlive', id: row.id }), ...(md5 && (state === 'verified' || state === 'catalogue') ? [foundAs({ mode: 'file', md5, id: '' })] : [])]
  return { own: [own], also: all.filter((name) => name !== own) }
}

export function detailsOfRow({ title, authors, year, publisher, isbns, language, size_bytes }: LiveRow): FoundDetails {
  return { title, authors, year, publisher: publisher ?? '', isbn: isbns.join(' '), language: languageCode(language ?? ''), size: size_bytes, kind: 'book' }
}

export const formatOf = (record: LibraryRecord, { result }: Action) => (result?.mode === 'file' ? record.format : 'pdf')

export function kindOf(record: LibraryRecord, action: Action): Kind {
  const article = record.type === ARTICLE || action.result?.mode !== 'file'
  const arrives = arrivesAs(formatOf(record, action))
  return article && (!arrives || ARTICLE_FORMATS.has(arrives)) ? 'journal' : 'book'
}

export function namesOfRecord({ actions }: LibraryRecord): Names {
  return { own: [...new Set(actions.flatMap(({ result }) => (result ? [foundAs(result)] : [])))] }
}

export function detailsOfRecord(record: LibraryRecord, action: Action): FoundDetails {
  const { title, authors, year, language = '', doi = '', isbn = '', size = null } = record
  return {
    title,
    authors: authors.flatMap((line) => line.split(';')).map((name) => name.trim()).filter(Boolean),
    year: year && /^\d{4}$/.test(year) ? Number(year) : null,
    language: languageCode(language),
    doi,
    isbn,
    size: action.result?.mode === 'file' ? size : null,
    kind: kindOf(record, action),
  }
}

const plain = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim()
const lastName = (name: string) => plain(name.includes(',') ? name.split(',')[0] : name).split(' ').pop() ?? ''
const titlesOf = ({ title, authors, year }: { title: string; authors: readonly string[]; year?: number | null }) => (title && year ? authors.map((name) => `${plain(title)}|${lastName(name)}|${year}`) : [])
const sumOf = ({ file }: Own) => (file?.md5 ? [foundAs({ mode: 'file', md5: file.md5, id: '' })] : [])

export function stockOf<I extends Own, A extends Arriving>(items: readonly I[], arrivals: readonly A[], viewerId: number | null = null): Stock<I, A> {
  const here = items.filter((item) => item.deletedAt === null)
  const isOurs = (item: I) => item.keptAt !== undefined || viewerId !== null && item.ownerId === viewerId
  return {
    items: new Map(here.map((item) => [item.id, item])),
    named: new Map(here.flatMap((item) => [...(isOurs(item) ? sumOf(item) : []), ...(item.found ?? [])].map((name): [string, I] => [name, item]))),
    arrivals: new Map(arrivals.map((arrival) => [arrival.found, arrival])),
    jobs: new Map(arrivals.flatMap((arrival): [string, A][] => (arrival.jobId ? [[arrival.jobId, arrival]] : []))),
    sums: new Set(here.flatMap(sumOf)),
    titles: new Set(here.flatMap(({ meta }) => (meta ? titlesOf(meta) : []))),
  }
}

export function isHere<I, A>({ own, also = [] }: Names, details: Pick<FoundDetails, 'title' | 'authors' | 'year'>, { sums, titles }: Stock<I, A>): Here {
  if ([...own, ...also].some((name) => sums.has(name))) return 'file'
  return titlesOf(details).some((name) => titles.has(name)) ? 'title' : null
}

export function itemLike<I extends Own>({ own, also = [] }: Names, details: Pick<FoundDetails, 'title' | 'authors' | 'year'>, items: readonly I[]): I | null {
  const names = [...own, ...also]
  const titles = titlesOf(details)
  const here = items.filter((item) => item.deletedAt === null)
  return here.find((item) => [...sumOf(item), ...(item.found ?? [])].some((name) => names.includes(name)))
    ?? here.find(({ meta }) => !!meta && titlesOf(meta).some((title) => titles.includes(title)))
    ?? null
}

function spotOf<I, A extends Arriving>(arrival: A | undefined, { items, named }: Stock<I, A>): Spot<I, A> {
  if (!arrival) return NOWHERE
  const item = named.get(arrival.found) ?? items.get(arrival.itemId ?? '')
  if (item) return { at: 'here', item }
  return arrival.state === 'ready' ? NOWHERE : { at: arrival.state, arrival }
}

export function spotOfNames<I, A extends Arriving>({ own, also = [] }: Names, stock: Stock<I, A>): Spot<I, A> {
  const all = [...own, ...also]
  const item = all.map((name) => stock.named.get(name)).find((known) => known !== undefined)
  if (item) return { at: 'here', item }
  const spots = all.map((name) => spotOf(stock.arrivals.get(name), stock))
  const mine = spots.slice(0, own.length)
  return spots.find(({ at }) => at === 'here')
    ?? spots.find(({ at }) => at === 'coming')
    ?? mine.find(({ at }) => at === 'failed')
    ?? mine.find(({ at }) => at === 'offered')
    ?? NOWHERE
}

export const spotOfJob = <I, A extends Arriving>(jobId: string, stock: Stock<I, A>): Spot<I, A> => spotOf(stock.jobs.get(jobId), stock)

export const keepsFile = ({ error, jobId, createdAt }: Refused, now = Date.now()) => REFUSED_WITH_ITS_FILE.has(error ?? '') && jobId !== null && now - createdAt < FILE_MS

export const isTaken = ({ at }: Place) => at === 'here' || at === 'coming'

const isOver = ({ status }: Job) => status === 'failed' || status === 'expired'
export const hasFile = (job: Job) => !isOver(job) && (job.status !== 'ready' || !!job.file_url)

export function offersVault(job: Job, place: Place, { takes }: Pick<Vault, 'takes'>): boolean {
  if (place.at === 'here') return place.link !== null
  if ((place.at === 'nowhere' && !place.jobId) || !hasFile(job)) return false
  const format = arrivesAs(/\.([a-z0-9]+)$/i.exec(job.filename ?? '')?.[1])
  return !format || takes(format, 'book')
}

export function noticeAtEnd(job: Job, place: Place, vault: Pick<Vault, 'takes'>): 'quiet' | 'offer' | 'plain' {
  if (isTaken(place)) return 'quiet'
  return place.at === 'nowhere' && offersVault(job, place, vault) ? 'offer' : 'plain'
}
