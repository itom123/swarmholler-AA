import { ICON } from '../js/icons.js'
import { call } from './account.js'
import { button, element, figure } from './doors.js'
import { creditLine } from './pearl.js'
import { host } from './realm.js'
import { translation } from './translate.js'
import { xray } from './xray.js'

const LOOK_MS = 3000
const SHOWN = 3
const NOTHING = { at: 'none' }
const MARKS = /[《》〈〉『』「」“”«»"]/g

let app = null
let mine = null
let timer = null

const isHere = (some) => mine === some && app.reader.isOpen && app.reader.visit === some.visit
const ask = (some, more) => call('POST', '/translation/precedent', { book: some.item, to: some.to, ...more })
const loose = (form) => form.replaceAll('·', '·\u200b')
const volume = ({ item, year }) => { const [found] = host.doors.books([item]); return found && { ...found, year } }

function standing() {
  const { said, isAsked } = mine ?? {}
  if (said?.state === 'open') return host.beyond?.isFor(mine.item) ? { at: 'far', isAsked } : NOTHING
  if (said?.state !== 'known') return NOTHING
  const { card, isFar } = said
  const found = isFar ? host.doors.of([card], true) : volume(card)
  if (!found) return { at: 'shown', said: { title: card.title, by: card.author ?? '', year: card.year ?? '', row: { lang: mine.to } } }
  return isFar ? { at: found.at, item: found.item, said: found, share: found.share, isFar } : { at: 'here', item: found.id, said: found }
}

function press({ at, item, said, isFar }) {
  if (at === 'far') return void lookFar()
  if (at === 'here' && item) host.doors.enter(item)
  else host.doors.take(said.row, isFar)
}

async function look(some) {
  clearTimeout(timer)
  try {
    some.said = await ask(some, {})
  } catch (failure) {
    console.warn('published', failure.message)
    return
  }
  if (!isHere(some)) return
  dress()
  if (some.said.state === 'reading' && some.section?.isConnected) timer = setTimeout(look, LOOK_MS, some)
}

async function lookFar() {
  const some = mine
  if (some.isAsked) return
  some.isAsked = true
  try {
    const said = await ask(some, { far: true })
    some.said = said
    if (!isHere(some)) return
    if (said.state !== 'known') app.ui.toast('No translation was found.', 4000)
    else if (said.changes.length) {
      translation.renew({ isNow: true })
      xray.again()
    }
  } catch (failure) {
    console.warn('published', failure.message)
    if (isHere(some)) app.ui.toast(failure.message, 5000)
  } finally {
    some.isAsked = false
    if (isHere(some)) dress()
  }
}

function pairsOf({ changes }) {
  const known = new Map([...changes].sort(([, , , one], [, , , other]) => other - one).map(([, ...pair]) => pair.slice(0, 2).map((form) => form.replace(MARKS, '').trim())))
  const isTold = (old, now) => [...known].some(([part, next]) => part !== old && old.includes(part) && old.replaceAll(part, next) === now)
  return [...known].filter(([old, now]) => !isTold(old, now))
}

function listOf(some) {
  const pairs = pairsOf(some.said)
  if (!pairs.length) return []
  const isWhole = some.isWhole || pairs.length <= SHOWN + 1
  const list = element('ul', 'swaps')
  list.lang = some.to
  for (const [old, now] of isWhole ? pairs : pairs.slice(0, SHOWN)) {
    const row = element('li')
    row.innerHTML = ICON.right
    row.prepend(element('span', '', loose(old)))
    row.append(element('b', '', loose(now)))
    list.append(row)
  }
  if (isWhole) return [list]
  const more = button('swaps-rest', () => { some.isWhole = true; dress() })
  more.textContent = `+${pairs.length - SHOWN}`
  more.setAttribute('aria-label', `${pairs.length - SHOWN} more`)
  return [list, more]
}

function dress() {
  const { section, said } = mine
  if (!section) return
  const now = standing()
  section.hidden = !mine.isSet || now.at === 'none'
  if (section.hidden) return
  mine.figure.dress()
  const words = element('div')
  if (now.at === 'far') words.append(element('p', 't', 'Published translation'))
  else {
    const title = element('p', 't told', now.said.title)
    title.lang = mine.to
    words.append(title, element('p', 'by', [now.said.by, now.said.year].filter(Boolean).join(' · ')), element('p', 'by', `${said.agree} names agree`))
  }
  const head = element('div', 'edition')
  head.append(mine.figure.at, words)
  head.addEventListener('click', ({ target }) => { if (!target.closest('.door')) mine.figure.at.click() })
  section.replaceChildren(head, ...(now.at === 'far' ? [] : listOf(mine)), ...(said.isFar ? [creditLine(app)] : []))
}

export function show(section, isSet) {
  const book = translation.book()
  const to = translation.target()
  if (!host.doors || !book || !to) return void (section.hidden = true)
  if (mine?.visit !== book.visit || mine.to !== to) {
    clearTimeout(timer)
    mine = { visit: book.visit, item: book.item, to, said: null, isAsked: false, isWhole: false, section: null, figure: figure(host.doors, { standing, press, name: 'published' }) }
  }
  const isNew = mine.section !== section
  Object.assign(mine, { section, isSet })
  if (isNew && isSet && mine.said?.state !== 'known') void look(mine)
  dress()
}

export function connect(own) {
  app = own
  host.beyond?.watch(() => { if (mine?.section?.isConnected) dress() })
}
