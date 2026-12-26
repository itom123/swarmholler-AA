import { call } from './account.js'
import { pagesOf } from './forms.js'
import { wait } from './realm.js'

const EACH_MS = 1000

export const isLooked = ({ state }) => state !== 'unknown'
export const isOver = ({ state }) => state !== 'unknown' && state !== 'coming'
export const want = (id, ask = false) => call('POST', `/items/${id}/pages`, { ask })

export async function follow(id, now, isEnough, { say = () => {}, signal } = {}) {
  while (!isEnough(now)) {
    if (now.state === 'coming') say(now.share)
    await wait(EACH_MS)
    signal?.throwIfAborted()
    now = await call('GET', `/items/${id}/pages`).catch((failure) => {
      if (failure.status < 500) throw failure
      return now
    })
  }
  return now
}

export const asPages = (item, { size, rightToLeft }) => ({ ...item, id: pagesOf(item.id), ext: 'pdf', name: item.name.replace(/\.epub$/i, ''), size, rtl: rightToLeft, ahead: undefined })
