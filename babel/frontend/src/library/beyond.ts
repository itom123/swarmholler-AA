import { toast } from '@/app/toast'
import { current, type Item } from '@/proto/store'
import { deedsFor, detailsOfRecord, formatOf, isTaken, itemLike, kindOf, namesOfRecord, type Names, type Vault } from './found'
import type { FoundDetails } from './found-name'
import { recordOfDeep, recordOfLocal } from './live-adapter'
import type { FoundLine } from './types'
import { indexed } from './user-library'

export type Row = Record<string, unknown> & { line?: FoundLine }
export type Find = Row & { line: FoundLine }
export type FindCard = { title: string; by: string; year: string; at: 'here' | 'coming' | 'failed' | 'nowhere'; share: number | null; can: boolean; item: string | null }

const SHOWN_AUTHORS = 2
const EDITORIAL = /\s*(?:[[(（【〔][^\])）】〕]{0,24}[\])）】〕])\s*/g

let vault: Vault | null = null
const listeners = new Set<() => void>()
const tell = () => listeners.forEach((listener) => listener())
const asked = new Map<string, Names>()

export function lendVault(next: Vault | null) {
  vault = next
  for (const [name, names] of asked) {
    const place = vault?.place(names)
    if (place?.at === 'coming') continue
    asked.delete(name)
    if (place?.at === 'failed') toast.error(place.why)
  }
  tell()
}

export function watchFinds(listener: () => void) {
  listeners.add(listener)
}

export function mayLookBeyond(item: Item): boolean {
  const { isbn, doi, publisher } = indexed(item).meta
  return current().deepIndex?.enabled === true && item.deletedAt === null && (item.visibility === 'public' || [isbn, doi, publisher].some((value) => value.trim() !== ''))
}

const isJournal = (find: Row) => find.family === 'journals'

export function writersOf(authors: readonly string[]): string {
  const names = authors.flatMap((line) => line.split(/[;；]/)).map((name) => name.replace(EDITORIAL, ' ').trim()).filter(Boolean)
  const turned = names.map((name) => (/^[^,]+,\s*[^,\d]+$/.test(name) ? name.split(',').reverse().map((part) => part.trim()).join(' ') : name))
  return turned.length > SHOWN_AUTHORS ? `${turned[0]} et al.` : turned.join(' and ')
}

function lookedAt(find: Row, isNear = false) {
  const record = isNear ? recordOfLocal(find) : recordOfDeep(find)
  const [action] = record.actions
  const names = namesOfRecord(record)
  const details: FoundDetails = action ? detailsOfRecord(record, action) : { title: record.title, authors: record.authors, year: record.year ? Number(record.year) : null, kind: 'book' }
  const place = action ? vault?.place(names) : undefined
  const isHere = place?.at === 'here' || !!vault?.here(names, details)
  return { record, action, names, details, place, isHere }
}

export function cardsOf(finds: readonly Row[], isNear = false): FindCard[] {
  return finds.map((find) => {
    const { record, action, names, details, place, isHere } = lookedAt(find, isNear)
    const venue = isJournal(find) && typeof find.journal === 'string' ? find.journal : ''
    return {
      title: record.title,
      by: [writersOf(record.authors), venue].filter(Boolean).join(' · '),
      year: record.year ?? '',
      at: isHere ? 'here' : place?.at ?? 'nowhere',
      share: place?.at === 'coming' ? place.share : null,
      item: isHere ? itemLike(names, details, current().items)?.id ?? null : null,
      can: !!action && !!vault && deedsFor(formatOf(record, action), kindOf(record, action), vault).includes('add'),
    }
  })
}

export function take(find: Row, open: (item: Item, line: string) => void, isNear = false) {
  if (!vault) return
  const { record, action, names, details, place, isHere } = lookedAt(find, isNear)
  const line = find.line?.hit
  if (isHere) {
    const item = itemLike(names, details, current().items)
    if (item) return open(item, line ?? '')
    if (place?.at === 'here') return place.open(line)
  }
  if (!action?.result || place && isTaken(place)) return
  void vault.add(action.result, detailsOfRecord(record, action))
  asked.set(names.own.join(), names)
}
