import { current, lookNow, send, type Item } from '@/proto/store'
import type { Edition, Recognised } from './edition-choice'
import { isThesis, mayLeave } from './user-library'

const ask = async <T,>(body: object): Promise<T> => {
  try {
    return (await send('/api/v2/recognise', 'POST', body, { 'X-Library-Account': String(current().viewerId) })) as T
  } finally {
    if ((body as { part: string }).part === 'words') void lookNow()
  }
}

export const mayAskFar = (item: Item) => current().deepIndex?.enabled === true && (mayLeave(item) || item.kind === 'book' && !isThesis(item))

export const askEditions = (item: Item, title: string, authors: readonly string[]) => ask<{ editions: Edition[] }>({ part: 'editions', item: item.id, title, authors }).then(({ editions }) => editions)

export const askWords = (item: Item) => ask<Recognised>({ part: 'words', item: item.id })
