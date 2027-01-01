import type { Item } from '@/proto/store'
import type { FoundLine } from './types'
import { entryOf, isMine } from './user-library.ts'

const API = '/api/v2/book-pages'
const LEAST_LETTERS = 3
const ON_FIRST_PAGE = 3
const WIDE = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]/

export type PageLine = FoundLine & { seek: string }
export type PageFind = { item: string; page?: number; chapter?: number; count: number; line: PageLine }
export type PageAnswer = { finds: PageFind[]; isLine: boolean }
export type Spot = { page?: number; line?: string; words?: string }
export type OwnFind = { item: Item; find: PageFind }

export const pagesAddress = (query: string, but = '') => `${API}?${new URLSearchParams({ q: query, ...(but && { but }) })}`

export function questionOf({ q, title, author }: { q: string; title: string; author: string }): string {
  const query = q.replace(/\s+/g, ' ').trim()
  const isEnough = query.length >= LEAST_LETTERS || WIDE.test(query)
  return isEnough && !title.trim() && !author.trim() ? query : ''
}

export function ownFinds(finds: readonly PageFind[], items: readonly Item[], viewerId: number | null, but: ReadonlySet<string> = new Set()): OwnFind[] {
  const taken = new Set(but)
  return finds.flatMap((find) => {
    const named = items.find(({ id }) => id === find.item)
    const item = named && entryOf(named, items)
    if (!item || taken.has(item.id) || !(item.visibility === 'public' || isMine(item, viewerId))) return []
    taken.add(item.id)
    return [{ item, find }]
  })
}

export function spotOf({ page, line: { hit, marks } }: PageFind, isLine: boolean): Spot {
  const isOnePiece = !isLine && marks?.length === 1 && marks[0][1] - marks[0][0] === hit.length
  return { page, words: isOnePiece ? hit : undefined }
}

export const firstPage = (matches: number, size: number, isLine: boolean) => (isLine ? size : Math.min(size, Math.max(1, matches + ON_FIRST_PAGE)))
