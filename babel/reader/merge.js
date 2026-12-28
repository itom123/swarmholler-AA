import { fromFor, fromOf, leavesOf, pagesFor, relay } from '../js/leaves.js'
import { turnAround } from '../js/turned.js'
import { pageTags, tagOf } from './account.js'
import { editionOf } from './printed.js'

const PLACE = ['spread', 'side', 'near', 'placeAt']
const APART = new Set([...PLACE, 'bookmarks', 'flagNames', 'look', 'cut', 'from', 'pages', 'openedAt'])
const OF_TYPE = ['pages', 'from', 'text', 'rtl', 'pageW', 'pageH', 'aspect', 'size', 'nums', 'own']

const sorted = (value) => {
  if (Array.isArray(value)) return value.map(sorted)
  if (!value || typeof value !== 'object') return value
  return Object.fromEntries(Object.keys(value).sort().filter((key) => value[key] !== null && value[key] !== undefined).map((key) => [key, sorted(value[key])]))
}
const textOf = (value) => JSON.stringify(sorted(value ?? null))

export const same = (a, b) => textOf(a) === textOf(b)
export const plain = (book) => JSON.parse(JSON.stringify({ ...book, id: undefined, outline: undefined }))

export const isWhole = (book) => book?.pages > 0 && !!book.look

const settingOf = ({ text }) => (text ? [text.style, text.choice ?? {}, ...(text.prints ? ['prints'] : []), ...(text.edition ? [text.edition] : [])] : null)

export const isSetLike = ({ text }, book) => !text || same(text.choice ?? {}, book.text?.choice ?? {}) && editionOf(text) === editionOf(book.text)
export const sameFile = (a, b) => (a.turned || a.pages) === (b.turned || b.pages) && same(settingOf(a), settingOf(b))
export const alike = (a, b) => sameFile(a, b) && !a.turned === !b.turned

const placeOf = (book) => PLACE.map((key) => book[key] ?? null)
export const hasStayed = (base, book, near = 0) => !!base && (near ? Math.abs((book.spread ?? 0) - (base.spread ?? 0)) <= near : same(placeOf(base), placeOf(book)))

const leaves = (book) => leavesOf(book.pages, fromOf(book))
const moved = (spread, book, next) => Math.round((spread / leaves(book)) * leaves(next))
export const sameShare = (book, next) => moved(book.spread ?? 0, book, next)

export function setLike(book, next) {
  const set = structuredClone(book)
  if (!book.turned !== !next.turned) {
    turnAround(set)
    return set
  }
  for (const key of OF_TYPE) {
    delete set[key]
    if (key in next) set[key] = next[key]
  }
  for (const key of ['side', 'near']) delete set[key]
  set.spread = sameShare(book, next)
  if (book.bookmarks) set.bookmarks = [...new Set(book.bookmarks.map((flag) => moved(flag, book, next)))]
  if (book.flagNames) set.flagNames = Object.fromEntries(Object.entries(book.flagNames).map(([flag, name]) => [moved(+flag, book, next), name]))
  return set
}

export function baseFor(old, before, now, near) {
  if (!old) return null
  const base = setLike(old, now)
  if (hasStayed(old, before, near)) for (const key of PLACE) base[key] = now[key]
  if (!old.turned !== !now.turned) return base
  const isExact = alike(old, before) && before.bookmarks?.length === now.bookmarks?.length
  const had = isExact ? (before.bookmarks ?? []).map((flag, k) => [flag, now.bookmarks[k]]).filter(([flag]) => old.bookmarks?.includes(flag)) : []
  base.bookmarks = had.map(([, flag]) => flag)
  base.flagNames = Object.fromEntries(had.map(([flag, to]) => [to, old.flagNames?.[flag]]))
  return base
}

const latest = (ours, theirs, timeOf) => (timeOf(theirs) > timeOf(ours) ? theirs : ours)
const openedAt = (book) => book.openedAt ?? 0
export const readAt = (book) => book.placeAt ?? 0

function choose(base, ours, theirs, later) {
  if (same(ours, theirs)) return ours
  if (same(ours, base)) return theirs
  return same(theirs, base) ? ours : later
}

function chooseEach(base, ours, theirs, pick) {
  const joined = {}
  for (const key of new Set([...Object.keys(ours), ...Object.keys(theirs)])) {
    const value = choose(base[key], ours[key], theirs[key], pick(ours, theirs)[key])
    if (value !== undefined) joined[key] = value
  }
  return joined
}

const laidFor = (book, from) => {
  const copy = structuredClone(book)
  relay(copy, from)
  return copy
}

export function mergeBook(before, here, there, near = 0) {
  const later = latest(here, there, openedAt)
  const pick = (a, b) => (later === here ? a : b)
  const known = before ?? {}
  const rest = ({ ...book }) => { for (const key of APART) delete book[key]; return book }
  const book = chooseEach(rest(known), rest(here), rest(there), pick)
  if (here.look || there.look) book.look = chooseEach(known.look ?? {}, here.look ?? {}, there.look ?? {}, pick)
  book.pages = here.pages
  book.openedAt = later.openedAt
  const cut = choose(known.cut, here.cut, there.cut, later.cut)
  if (cut !== undefined) book.cut = cut
  const from = fromFor(book)
  book.pages = pagesFor(book)
  if (from !== 1) book.from = from

  const [ours, theirs] = [here, there].map((side) => laidFor(side, from))
  const base = before && laidFor(before, from)
  const read = hasStayed(base, ours, near) || !hasStayed(base, theirs) && latest(ours, theirs, readAt) === theirs ? theirs : ours
  for (const key of PLACE) if (read[key] !== undefined) book[key] = read[key]

  const flags = [ours, theirs].map((side) => new Set(side.bookmarks))
  const had = new Set(base?.bookmarks)
  if (ours.bookmarks || theirs.bookmarks) book.bookmarks = [...new Set([...flags[0], ...flags[1]])].filter((flag) => !had.has(flag) || flags.every((side) => side.has(flag))).sort((a, b) => a - b)
  const names = chooseEach(base?.flagNames ?? {}, ours.flagNames ?? {}, theirs.flagNames ?? {}, pick)
  if (Object.keys(names).length) book.flagNames = names
  return book
}

export function mergeMarks(before, ours, theirs) {
  const [here, there] = [pageTags(ours), pageTags(theirs)]
  const joined = new Map()
  for (const page of new Set([...ours.keys(), ...theirs.keys()])) {
    const [mine, others] = [ours.get(page) ?? [], theirs.get(page) ?? []]
    let strokes = mine
    if (here[page] === before?.[page]) strokes = others
    else if (there[page] !== before?.[page]) {
      const known = new Set(others.map((stroke) => tagOf(JSON.stringify(stroke))))
      strokes = [...others, ...mine.filter((stroke) => !known.has(tagOf(JSON.stringify(stroke))))]
    }
    if (strokes.length) joined.set(page, strokes)
  }
  return joined
}
