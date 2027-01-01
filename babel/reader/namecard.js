import { ICON } from '../js/icons.js'
import { doors } from './doors.js'
import { isEast } from './fit.js'
import { tied } from './lines.js'
import { countsOf } from './names.js'
import { creditLine } from './pearl.js'
import { endHint } from './signs.js'

const EDGE = 10
const APART = 12
const LEAST_ROOM = 210
const BINS = 44
const MOST_FACTS = 3
const MOST_TIES = 4
const TEXT_MS = 500

let app = null
let xray = null
let card = null
let shown = null
let trail = []
let swallowed = false
let waiting = null

export const isOpen = () => !!card && !card.hidden

export function close() {
  if (!isOpen()) return false
  card.hidden = true
  shown = null
  trail = []
  return true
}

const element = (tag, name, words) => Object.assign(document.createElement(tag), name ? { className: name } : {}, words === undefined ? {} : { textContent: words })

function button(name, label, inside, act) {
  const made = Object.assign(document.createElement('button'), { type: 'button', className: name })
  made.dataset.ours = ''
  if (label) made.setAttribute('aria-label', label)
  if (typeof inside === 'string') made.innerHTML = inside
  else made.append(...inside)
  made.addEventListener('click', act)
  return made
}

const pagesBefore = () => {
  const { reader } = app
  return xray.choice().ahead ? reader.meta.pages : Math.max(...xray.pagesHere())
}

function lettersUpTo(book, text) {
  if (book.letters?.length !== text.pages.length + 1) {
    book.letters = [0]
    for (const page of text.pages) book.letters.push(book.letters.at(-1) + (page?.length ?? 0))
  }
  return book.letters
}

function pageAt(share) {
  const { reader } = app
  const { text, meta } = reader
  if (!text?.ready) return Math.min(meta.pages, Math.max(1, Math.ceil(share * meta.pages)))
  const letters = lettersUpTo(xray.book(), text)
  const goal = share * letters.at(-1)
  let [low, high] = [0, letters.length - 1]
  while (low < high) { const middle = (low + high) >> 1; if (letters[middle] < goal) low = middle + 1; else high = middle }
  return Math.min(meta.pages, Math.max(1, low))
}

function pageOfFact({ at, quote }) {
  const { text } = app.reader
  const places = xray.places()
  if (places.has(quote)) return places.get(quote)
  const guess = pageAt(at)
  if (!text?.ready) return guess
  const found = text.find(quote, 40).map(({ n }) => n).sort((one, other) => Math.abs(one - guess) - Math.abs(other - guess))[0]
  places.set(quote, found ?? guess)
  return found ?? guess
}

function mentionsOf(item) {
  const { text } = app.reader
  if (!text?.ready) return null
  return (item.counts ??= countsOf(item, text.pages))
}

const nameOfPage = (n) => app.reader.pageName(n)

function leap(page) {
  close()
  app.reader.leap(page)
}

function trace(item) {
  const counts = mentionsOf(item)
  const { pages } = app.reader.meta
  const last = pagesBefore()
  const here = xray.pagesHere()
  if (pages < 6) return null
  const bins = Array.from({ length: Math.min(BINS, pages) }, () => 0)
  const binOf = (n) => Math.min(bins.length - 1, Math.floor(((n - 1) * bins.length) / pages))
  const known = []
  counts?.forEach((count, k) => {
    if (!count || k + 1 > last) return
    bins[binOf(k + 1)] += count
    known.push(k + 1)
  })
  const most = Math.max(1, ...bins)
  const row = element('div', 'trace')
  const step = (label, icon, page) => { const made = button('ib', label, ICON[icon], () => leap(page)); made.disabled = !page; return made }
  const bars = bins.map((count, k) => {
    const high = count ? 3 + 21 * Math.sqrt(count / most) : 1.4
    return `<rect x="${(k * 6 + 1).toFixed(1)}" y="${(25 - high).toFixed(1)}" width="4" height="${high.toFixed(1)}" rx="${Math.min(2, high / 2).toFixed(1)}"${here.some((n) => binOf(n) === k) ? ' class="here"' : count ? '' : ' class="none"'}/>`
  })
  const picture = button('bars', 'Where it stands in the book', `<svg viewBox="0 0 ${bins.length * 6} 26" preserveAspectRatio="none" aria-hidden="true">${bars.join('')}</svg>`, ({ clientX, currentTarget }) => {
    const { left, width } = currentTarget.getBoundingClientRect()
    const goal = 1 + ((clientX - left) / width) * pages
    const near = known.reduce((best, n) => (Math.abs(n - goal) < Math.abs(best - goal) ? n : best), known[0])
    if (near) leap(near)
  })
  row.append(step('The mention before', 'left', known.filter((n) => n < Math.min(...here)).at(-1)), picture, step('The next mention', 'right', known.find((n) => n > Math.max(...here))))
  return row
}

function fill() {
  const { item } = shown
  const isSaid = xray.isSaid() && !!item.said
  const language = isSaid ? xray.direction() : xray.tongue() ?? ''
  const last = pagesBefore()
  const parts = []
  const head = element('header')
  if (trail.length) head.append(button('ib', 'Back', ICON.left, () => { const before = trail.pop(); turnTo(before, true) }))
  const names = element('div')
  const name = element('h2', '', isSaid ? item.said.name : item.name)
  name.lang = language
  names.append(name)
  if (isSaid && item.said.name !== item.name) {
    const first = element('p', 'first', item.name)
    first.lang = xray.tongue() ?? ''
    names.append(first)
  }
  const door = doors.headOf(item)
  head.append(names, ...(door ? [door] : []))
  parts.push(head)
  const is = element('p', 'is', tied(isSaid ? item.said.is || item.is : item.is, language))
  is.lang = language
  if (is.textContent) door ? names.append(is) : parts.push(is)
  const books = doors.rowOf(item)
  if (books) parts.push(books)
  const more = isSaid ? item.more : null
  const isWaiting = isSaid && !more && !item.isAlone
  const facts = item.facts.map((fact, k) => ({ page: pageOfFact(fact), text: isSaid ? more?.facts[k] : fact.text })).filter(({ page }) => page <= last)
  const near = facts.slice(-MOST_FACTS)
  if (near.length && (!isSaid || more || isWaiting)) {
    const list = element('ul', 'rows facts')
    for (const { page, text } of near) {
      const row = element('li')
      const words = element('span', isWaiting ? 'waits' : '', isWaiting ? '\u00a0' : tied(text, language))
      words.lang = language
      row.append(button('', '', [words, element('span', 'n', nameOfPage(page))], () => leap(page)))
      list.append(row)
    }
    parts.push(list)
  }
  const row = trace(item)
  if (row) parts.push(row)
  const ties = item.with.map(([id, how, at], k) => ({ other: xray.item(id), how: isSaid ? more?.with[k] : how, page: pageAt(at) })).filter(({ other, page }) => other && page <= last + 1).slice(0, MOST_TIES)
  if (ties.length) {
    const list = element('ul', 'ties')
    for (const { other, how } of ties) {
      const entry = element('li')
      const word = element('b', '', isSaid && other.said ? other.said.name : other.name)
      word.lang = language
      const inside = [word]
      if (how) { const said = element('span', '', tied(how, language)); said.lang = language; inside.push(said) }
      entry.append(button('', '', inside, () => { trail.push(shown.item); turnTo(other) }))
      list.append(entry)
    }
    parts.push(list)
  }
  if (doors.isFar(item.id)) parts.push(creditLine(app))
  card.setAttribute('aria-label', name.textContent)
  card.dataset.script = isEast(language) ? 'east' : 'west'
  askAgain()
  card.replaceChildren(...parts, ...[...card.children].filter((child) => child instanceof HTMLCanvasElement))
}

function askAgain() {
  clearTimeout(waiting)
  if (!app.reader.text?.ready) waiting = setTimeout(refresh, TEXT_MS)
}

function lay() {
  const [x, y, high = 0] = shown.spot
  const wide = card.offsetWidth
  const [above, below] = [y - high - APART - EDGE, innerHeight - y - APART - EDGE]
  const isBelow = below >= Math.min(card.scrollHeight, LEAST_ROOM) || below >= above
  card.style.maxHeight = `${Math.max(LEAST_ROOM, isBelow ? below : above)}px`
  const tall = card.offsetHeight
  const left = Math.min(innerWidth - wide - EDGE, Math.max(EDGE, x - wide / 2))
  const top = Math.min(innerHeight - tall - EDGE, Math.max(EDGE, isBelow ? y + APART : y - high - APART - tall))
  Object.assign(card.style, { left: `${left}px`, top: `${top}px` })
  card.style.setProperty('--from-x', `${Math.round(x - left)}px`)
  card.style.setProperty('--from-y', isBelow ? '0px' : `${tall}px`)
}

function turnTo(item, isBack = false) {
  shown.item = item
  void doors.look(item.id)
  if (xray.isSaid()) void xray.warm(item.id)
  fill()
  lay()
  card.scrollTop = 0
  if (isBack && app.tabbing) card.focus({ preventScroll: true })
}

export function open(item, spot) {
  endHint()
  trail = []
  shown = { item, spot }
  Object.assign(card.style, { left: '0', top: '0', maxHeight: '' })
  card.hidden = false
  void doors.look(item.id)
  fill()
  lay()
  if (app.tabbing) card.focus({ preventScroll: true })
}

export function refresh() {
  if (!isOpen()) return
  const item = xray.item(shown.item.id)
  if (!item) return void close()
  shown.item = item
  if (xray.isSaid()) void xray.warm(item.id)
  fill()
  lay()
}

export function connect(folio, from) {
  app = folio
  xray = from
  const { reader } = app
  card = Object.assign(document.createElement('div'), { id: 'name-card', className: 'pop', hidden: true, tabIndex: -1 })
  card.setAttribute('role', 'dialog')
  document.body.append(card)
  const [pointerDown, tap, setTool] = ['pointerDown', 'tap', 'setTool'].map((name) => reader[name].bind(reader))
  reader.pointerDown = (event) => {
    swallowed = close()
    pointerDown(event)
  }
  reader.tap = (...how) => {
    if (!swallowed) return tap(...how)
    swallowed = false
  }
  reader.setTool = (tool) => {
    close()
    setTool(tool)
  }
  window.addEventListener('keydown', (event) => { if (event.key === 'Escape' && close()) event.stopImmediatePropagation() }, true)
  window.addEventListener('resize', close)
  app.canvas.addEventListener('wheel', close, { passive: true })
}
