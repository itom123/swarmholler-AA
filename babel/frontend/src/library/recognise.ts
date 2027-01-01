import { current, lookNow, send, type Item } from '@/proto/store'
import type { Edition, Recognised } from './edition-choice'

const ask = async <T,>(body: object): Promise<T> => {
  try {
    return (await send('/api/v2/recognise', 'POST', body, { 'X-Library-Account': String(current().viewerId) })) as T
  } finally {
    if ((body as { part: string }).part === 'words') void lookNow()
  }
}

export const mayAskFar = (item: Item) => current().deepIndex?.enabled === true && (item.kind === 'book' || item.visibility === 'public' || [item.meta.isbn, item.meta.doi, item.meta.publisher, item.meta.issn].some((value) => value.trim() !== ''))

export const askEditions = (item: Item, title: string, authors: readonly string[]) => ask<{ editions: Edition[] }>({ part: 'editions', item: item.id, title, authors }).then(({ editions }) => editions)

export const askWords = (item: Item) => ask<Recognised>({ part: 'words', item: item.id })
