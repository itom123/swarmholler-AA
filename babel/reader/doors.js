import { ICON, nameIt } from '../js/icons.js'
import { call } from './account.js'
import * as card from './namecard.js'
import { orb, RING } from './pearl.js'
import { host } from './realm.js'
import { xray } from './xray.js'

const AGAIN_MS = 1500
const IN_A_ROW = 5
const SPINES = 3
const NOTHING = { at: 'none' }
const DEEDS = { here: 'Read', nowhere: 'Add to vault', coming: 'On its way', failed: 'Try again' }
const BADGES = { nowhere: ICON.plus, coming: RING, failed: ICON.reset }
const STEADY = new Set(['none', 'waits', 'coming'])

export const doors = { version: 0, headOf: () => null, rowOf: () => null, spinesOf: () => null, isFar: () => false, look() {} }

const element = (tag, name, words) => Object.assign(document.createElement(tag), name ? { className: name } : {}, words === undefined ? {} : { textContent: words })
const named = ({ title, by, year }) => [title, by, year].filter(Boolean).join(', ')

function button(name, press) {
  const at = element('button', name)
  at.type = 'button'
  at.dataset.ours = ''
  at.addEventListener('click', press)
  return at
}

function sleeve(...inside) {
  const at = element('span', 'sleeve')
  at.append(...inside)
  return at
}

export function connect(app) {
  const { reader, ui } = app
  const lent = host.doors
  if (!lent) return
  let mine = null
  let timer = null

  const isHere = (some) => mine === some && reader.isOpen && reader.visit === some.visit

  function follow() {
    const book = xray.book()
    if (!book?.items.length || !xray.isOn()) return
    if (mine?.visit !== book.visit || mine.to !== book.to) {
      clearTimeout(timer)
      timer = null
      mine = { visit: book.visit, item: book.item, to: book.to, asked: '', known: new Map(), figures: new Map(), volumes: new Map(), whole: new Set() }
    }
    if (mine.asked === book.version || timer) return
    timer = setTimeout(fetchAll, mine.asked ? AGAIN_MS : 0, mine)
  }

  async function fetchAll(some) {
    timer = null
    if (!isHere(some)) return
    some.asked = xray.book().version
    const found = await ask(some, {})
    if (!isHere(some)) return
    if (!found) return void (some.asked = '')
    for (const [id, door] of Object.entries(found)) {
      const known = some.known.get(id)
      if (!known?.isFar && !(known?.rows && door.rows === null)) some.known.set(id, door)
    }
    changed()
  }

  const ask = ({ item, to }, more) => call('POST', '/doors', { book: item, to, ...more }).then(({ doors }) => doors, (failure) => {
    console.warn('doors', failure.message)
    if (more.far) ui.toast(failure.message, 5000)
    return null
  })

  function changed() {
    doors.version += 1
    card.refresh()
    for (const listener of xray.listeners) listener()
  }

  async function look(id) {
    const some = mine
    const door = some?.known.get(id)
    if (door?.rows !== null || door.isAsked) return
    door.isAsked = true
    const found = await ask(some, { id })
    if (!isHere(some)) return
    some.known.set(id, found ? found[id] ?? { rows: [] } : { rows: null, isLost: true })
    card.refresh()
  }

  async function lookFar(id) {
    const some = mine
    const door = some.known.get(id)
    door.isAsked = true
    dress(some.figures.get(id))
    const found = await ask(some, { id, far: true })
    if (!isHere(some)) return
    const rows = found?.[id].rows
    some.known.set(id, rows ? { rows, isFar: true } : { rows: [] })
    if (rows && !lent.of(rows, true)) ui.toast('No edition was found.', 4000)
    card.refresh()
  }

  const booksOf = (id) => {
    const items = mine?.known.get(id)?.items
    return items ? lent.books(items) : []
  }

  function standing(id) {
    const door = mine?.known.get(id)
    if (!door) return NOTHING
    if (door.items) {
      const books = lent.books(door.items)
      return books.length === 1 ? { at: 'here', item: books[0].id, said: books[0] } : NOTHING
    }
    if (door.rows === null) return door.isLost ? NOTHING : { at: 'waits' }
    const found = lent.of(door.rows, !!door.isFar)
    if (found) return { at: found.at, item: found.item, said: found, share: found.share, isFar: !!door.isFar }
    return !door.isFar && host.beyond?.isFor(mine.item) ? { at: 'far', isAsked: !!door.isAsked } : NOTHING
  }

  function press(id) {
    const { at, item, said, isFar } = standing(id)
    if (STEADY.has(at)) return
    if (at === 'far') return void lookFar(id)
    if (at === 'here') card.close()
    if (at === 'here' && item) lent.enter(item)
    else lent.take(said.row, isFar)
    dress(mine.figures.get(id))
  }

  function dress(figure) {
    if (!figure) return
    const { at: button, id } = figure
    const now = standing(id)
    const { at, item, said, share } = now
    const face = at === 'here' && item ? item : said ? `${said.title}|${said.by}` : ''
    if (figure.face !== face) {
      const isArrival = at === 'here' && !!figure.face
      figure.face = face
      figure.sleeve.replaceChildren(...(!said ? [] : at === 'here' && item ? [lent.picture(item)] : [lent.jacket(said)]))
      if (isArrival) button.dataset.came = ''
    }
    if (button.dataset.at !== at) {
      button.dataset.at = at
      figure.badge.innerHTML = at === 'far' ? `${orb('far')}${ICON.loupe}` : BADGES[at] ?? ''
      button.disabled = at === 'waits' || at === 'coming'
    }
    button.toggleAttribute('data-busy', at === 'far' && now.isAsked)
    button.toggleAttribute('data-lost', at === 'coming' && share === null)
    button.style.setProperty('--done', at === 'coming' ? share ?? 0 : at === 'here' ? 1 : 0)
    const words = at === 'far' ? 'Look beyond your indexes' : at === 'waits' ? 'Looking for an edition' : `${DEEDS[at]}: ${named(said)}`
    if (at !== 'none' && button.getAttribute('aria-label') !== words) nameIt(button, words)
  }

  function headOf({ id, kind }) {
    if (kind !== 'work' || standing(id).at === 'none') return null
    if (!mine.figures.has(id)) {
      const figure = { id, at: button('door', () => press(id)), sleeve: sleeve(), badge: element('i', 'badge'), face: '' }
      figure.at.append(figure.sleeve, figure.badge)
      mine.figures.set(id, figure)
    }
    const figure = mine.figures.get(id)
    dress(figure)
    return figure.at
  }

  function volumeOf(book) {
    if (!mine.volumes.has(book.id)) {
      const at = button('door', () => { card.close(); lent.enter(book.id) })
      at.append(sleeve(lent.picture(book.id)))
      at.dataset.at = 'here'
      nameIt(at, `${DEEDS.here}: ${named(book)}`)
      mine.volumes.set(book.id, at)
    }
    return mine.volumes.get(book.id)
  }

  function rowOf({ id, kind }) {
    const books = booksOf(id)
    if (books.length < (kind === 'work' ? 2 : 1)) return null
    const isWhole = books.length <= IN_A_ROW || mine.whole.has(id)
    const row = element('div', 'volumes')
    row.append(...(isWhole ? books : books.slice(0, IN_A_ROW - 1)).map(volumeOf))
    if (isWhole) return row
    const rest = books.length - IN_A_ROW + 1
    const more = button('door', () => {
      mine.whole.add(id)
      card.refresh()
    })
    more.dataset.at = 'more'
    more.append(sleeve(element('b', '', `+${rest}`)))
    nameIt(more, `${rest} more`)
    row.append(more)
    return row
  }

  function spinesOf({ id }) {
    const books = booksOf(id)
    if (!books.length) return null
    const at = element('span', 'sleeves')
    at.append(...books.slice(0, SPINES).map((book) => sleeve(lent.spine(book.id))))
    return at
  }

  xray.listeners.add(follow)
  host.beyond?.watch(() => { for (const figure of mine?.figures.values() ?? []) if (figure.at.isConnected) dress(figure) })
  Object.assign(doors, { headOf, rowOf, spinesOf, look, isFar: (id) => { const { at, isFar } = standing(id); return !!isFar && at !== 'none' } })
}
