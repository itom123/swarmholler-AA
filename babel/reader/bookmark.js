import { status } from '../js/arrange.js'
import { ICON } from '../js/icons.js'
import { flagsOf } from '../js/markers.js'
import * as place from './place.js'
import * as store from './store.js'

const LOST_MS = 5000
const STEPS = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }
const GROUPS = [
  { key: 'all', name: 'All', fits: () => true },
  { key: 'reading', name: 'Reading', fits: (book) => status(book) === 'reading' },
  { key: 'bookmarked', name: 'Bookmarked', fits: (book) => flagsOf(book).length > 0 },
  { key: 'finished', name: 'Finished', fits: (book) => status(book) === 'finished' },
]

let app = null
let group = 'all'
const waiting = new Map()

const flagsIn = ({ bookmarks = [], flagNames }) => ({ bookmarks, flagNames: flagNames && { ...flagNames } })

function putBack(meta, { bookmarks, flagNames }) {
  const { reader } = app
  meta.bookmarks = bookmarks
  if (flagNames) meta.flagNames = flagNames
  else delete meta.flagNames
  store.putBook(meta).catch(() => {})
  if (!reader.isOpen || reader.meta !== meta) return
  reader.syncFlags()
  reader.updateBar()
}

async function save(meta) {
  if (!place.bookOf(meta.id)) throw new Error('This book is not on the shelf.')
  await store.putBook(meta)
}

async function mark(toggle) {
  const { reader, ui } = app
  const { meta } = reader
  if (!reader.isOpen || !meta) return
  const { id } = meta
  const line = waiting.get(id) ?? { safe: flagsIn(meta), count: 0, left: 0 }
  waiting.set(id, line)
  const mine = (line.count += 1)
  line.left += 1
  const before = flagsIn(meta).bookmarks.length
  toggle()
  const now = flagsIn(meta)
  const isAdded = now.bookmarks.length > before
  const isLast = () => line.count === mine
  try {
    await save(meta)
    line.safe = now
    if (!isLast()) return
    ui.toast(isAdded ? 'Bookmark added' : 'Bookmark removed')
    void place.flush()
  } catch (failure) {
    console.warn('book', failure.message)
    if (!isLast()) return
    putBack(meta, line.safe)
    ui.toast(`The bookmark could not be ${isAdded ? 'saved' : 'removed'}. Try again.`, LOST_MS)
  } finally {
    line.left -= 1
    if (!line.left) waiting.delete(id)
  }
}

function after(name, job) {
  const { ui } = app
  const run = ui[name].bind(ui)
  ui[name] = (...how) => {
    const done = run(...how)
    if (done instanceof Promise) return done.then(() => job(...how))
    job(...how)
    return done
  }
}

function make(tag, className, more = {}) {
  const el = Object.assign(document.createElement(tag), { className })
  for (const [name, value] of Object.entries(more)) el.setAttribute(name, value)
  return el
}

function showPages({ button, row, book }) {
  const flags = flagsOf(book)
  if (!flags.length) return
  const count = make('span', 'n bookmarked', { role: 'img', 'aria-label': `${flags.length} ${flags.length === 1 ? 'bookmark' : 'bookmarks'}` })
  count.innerHTML = `${ICON.flag}${flags.length}`
  button.insertBefore(count, button.querySelector('.ring'))
  const pages = make('div', 'chips')
  for (const { page, label, name } of flags) {
    const strip = make('button', 'strip', { type: 'button', 'data-page': page, 'aria-label': `Bookmark, page ${label}${name && `, ${name}`}` })
    strip.textContent = name || label
    pages.append(strip)
  }
  pages.addEventListener('click', (event) => {
    event.stopPropagation()
    const strip = event.target.closest('[data-page]')
    if (!strip) return
    app.ui.closePanel()
    app.openBookById(book.id, Number(strip.dataset.page))
  })
  row.append(pages)
}

function offerGroups() {
  const list = document.querySelector('#panel-body .books')
  const find = document.getElementById('f-books')
  if (!list || !find) return
  const books = new Map(app.metas.map((book) => [book.id, book]))
  const rows = [...list.querySelectorAll('[data-id]')].map((button) => ({ button, row: button.parentElement, book: books.get(button.dataset.id) })).filter(({ book }) => book)
  rows.forEach(showPages)

  const bar = make('div', 'seg sift', { role: 'radiogroup', 'aria-label': 'Show' })
  const options = GROUPS.map(({ key, name, fits }) => {
    const option = make('button', '', { type: 'button', role: 'radio', 'data-ours': '', 'data-sift': key })
    option.textContent = name
    option.disabled = key !== 'all' && !rows.some(({ book }) => fits(book))
    return option
  })
  bar.append(...options)
  const none = make('p', 'quiet', { role: 'status' })
  list.before(bar)
  list.after(none)

  const sift = () => {
    const { fits } = GROUPS.find(({ key }) => key === group)
    for (const { row, book } of rows) row.hidden ||= !fits(book)
    const left = rows.filter(({ row }) => !row.hidden).length
    none.textContent = left ? '' : 'No books found'
    if (find.value.trim()) find.parentElement.querySelector('.n').textContent = left
  }
  const choose = (key) => {
    group = key
    list.dataset.sift = key
    for (const option of options) {
      const isChosen = option.dataset.sift === key
      option.setAttribute('aria-checked', String(isChosen))
      option.tabIndex = isChosen ? 0 : -1
    }
    find.dispatchEvent(new Event('input'))
  }
  find.addEventListener('input', sift)
  bar.addEventListener('click', ({ target }) => {
    const option = target.closest('[data-sift]')
    if (option && !option.disabled) choose(option.dataset.sift)
  })
  bar.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') return
    event.stopPropagation()
    const step = STEPS[event.key]
    if (!step) return
    event.preventDefault()
    const open = options.filter(({ disabled }) => !disabled)
    const next = open[(open.indexOf(event.target) + step + open.length) % open.length]
    choose(next.dataset.sift)
    next.focus()
  })
  choose(options.find(({ dataset }) => dataset.sift === group).disabled ? 'all' : group)
}

export function connect(folio) {
  app = folio
  const { reader } = app
  const toggle = reader.toggleBookmark.bind(reader)
  reader.toggleBookmark = () => mark(toggle)
  after('openIndex', offerGroups)
}
