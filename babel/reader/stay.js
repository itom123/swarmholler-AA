import { fromOf } from '../js/leaves.js'
import { carry } from './relay.js'
import * as store from './store.js'

const NEAR_ENOUGH = 0.02
const PARTS = ['u', 'v', 'cm']

let reader = null
let left = null

const leafNow = () => (reader.fan ? reader.fan.s1 : reader.ahead)
const isNear = (one, other) => one.page === other.page && PARTS.every((part) => Math.abs(one[part] - other[part]) < NEAR_ENOUGH)

function spotOn(leaf) {
  if (!reader.zoomed || leaf !== reader.s) return undefined
  const spot = reader.spot()
  const page = spot && reader.spreadPages(leaf)[spot.side ? 'right' : 'left']
  if (!page) return undefined
  const made = { page, ...Object.fromEntries(PARTS.map((part) => [part, Number(spot[part].toFixed(4))])) }
  const { near } = reader.meta
  return near && isNear(near, made) ? near : made
}

function placeNow() {
  const { meta, side, solo } = reader
  const spread = leafNow()
  return { spread, side: solo ? side : spread === (meta.spread ?? 0) ? meta.side : undefined, near: spotOn(spread) }
}

const isReading = () => reader.isOpen && !!reader.meta && !reader.held && reader.phase === 'reading'

function keep() {
  reader._saveT = 0
  if (!isReading()) return
  const { meta } = reader
  for (const [key, value] of Object.entries(placeNow())) {
    if (value === undefined) delete meta[key]
    else meta[key] = value
  }
  meta.openedAt = Date.now()
  left = structuredClone({ id: meta.id, from: fromOf(meta), spread: meta.spread, side: meta.side, bookmarks: meta.bookmarks, flagNames: meta.flagNames, at: meta.text?.at })
  store.putBook(meta).catch(() => {})
}

function keepIfMoved() {
  if (!isReading()) return
  const { spread, side } = placeNow()
  if (spread === (reader.meta.spread ?? 0) && side === reader.meta.side) return
  clearTimeout(reader._saveT)
  keep()
}

function dropFinger() {
  const { finger, fan, jumpLanded, s } = reader
  if (!finger || fan || jumpLanded == null || Math.abs(s - jumpLanded) < 3) return
  reader.finger = reader.jumpLanded = null
  reader.syncFinger()
}

function relay(book, was, now) {
  if (left?.id !== book.id || left.from !== 1 || book.rtl || !was || !now) return
  const { spread, side, bookmarks, flagNames } = carry(left, was, now)
  book.spread = spread
  if (side !== undefined) book.side = side
  if (left.bookmarks) book.bookmarks = bookmarks
  if (Object.keys(flagNames).length) book.flagNames = flagNames
}

export function connect(app) {
  ({ reader } = app)
  const changed = reader.onSpreadChanged.bind(reader)
  reader.saveSpread = keep
  store.relayWith(relay)
  reader.onSpreadChanged = () => {
    dropFinger()
    changed()
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) keepIfMoved() })
  window.addEventListener('pagehide', keepIfMoved)
}
