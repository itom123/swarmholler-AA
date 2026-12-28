import { EDITION } from './manuscript.js'
import { valueOf } from './prints.js'

const VERSION = 1
const labels = new WeakMap()

export const open = { prints: null }

export const isPrinted = (book) => book?.text?.prints === 1
export const editionOf = (text) => text?.edition ?? (text?.prints === undefined ? 0 : 1)
export const isLatest = ({ text }) => editionOf(text) === EDITION
export { EDITION }

export function number(book, made) {
  if (made?.map?.prints) book.nums = { v: VERSION, labels: made.map.prints.labels }
}

const partsOf = (label) => {
  const [from, to = from] = label.split('–')
  return { from: valueOf(from), to: valueOf(to) }
}

export function pageWith(list, name, rtl = false) {
  const wanted = valueOf(String(name).trim())
  if (!wanted) return null
  if (!labels.has(list)) labels.set(list, list.map(partsOf))
  const pages = labels.get(list).map((parts, k) => ({ ...parts, n: k + 1 }))
  if (rtl) pages.reverse()
  const has = ({ from, to }) => from && to && from.roman === wanted.roman && to.roman === wanted.roman && from.value <= wanted.value && wanted.value <= to.value
  const enters = ({ from, to }) => from && to && from.roman && !to.roman && (wanted.roman ? wanted.value === from.value : wanted.value <= to.value)
  const found = pages.find((page) => has(page) || enters(page))
  if (found) return found.n
  const before = pages.findLast(({ to }) => to && to.roman === wanted.roman && to.value < wanted.value)
  return before?.n ?? null
}
