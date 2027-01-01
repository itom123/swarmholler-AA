import { ICON, nameIt } from '../js/icons.js'
import { call } from './account.js'
import { isLine, openingsOf, partsOf, plainLine } from './excerpt.js'
import { itemOf } from './forms.js'
import { host } from './realm.js'
import { twoPresses } from './signs.js'
import { translation } from './translate.js'

const PAUSE_MS = 900
const SEEK_MS = 160
const KEPT = 24
const RELEASE = ['pointerup', 'pointercancel', 'mouseup', 'click']
const RELEASE_MS = 60
const TOLD = 'folio.beyond.told'
const TELL_TIMES = 3
const SCRY = 'https://scry.io'
const LIGHTS = [[4.5, 5, 12, '#7c5cff'], [20.5, 6, 10.5, '#ffb52e'], [19.5, 19, 11.5, '#ff3fa4'], [4.5, 18.5, 11.5, '#12c8ff']]

const ORB = `<svg class="orb" viewBox="0 0 24 24" fill="none" aria-hidden="true">
  ${LIGHTS.map(([x, y, reach, hue], k) => `<radialGradient id="orb-${k}" gradientUnits="userSpaceOnUse" cx="${x}" cy="${y}" r="${reach}"><stop stop-color="${hue}"/><stop offset="0.45" stop-color="${hue}" stop-opacity="0.62"/><stop offset="1" stop-color="${hue}" stop-opacity="0"/></radialGradient>`).join('')}
  <radialGradient id="orb-core" gradientUnits="userSpaceOnUse" cx="12" cy="11.5" r="9.5"><stop stop-color="#fff"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.9"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
  <linearGradient id="orb-shine"><stop stop-color="#fff" stop-opacity="0"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.95"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
  <clipPath id="orb-ball"><circle cx="12" cy="12" r="12"/></clipPath>
  <circle cx="12" cy="12" r="12" fill="#f3eeff"/>
  ${LIGHTS.map((_, k) => `<circle cx="12" cy="12" r="12" fill="url(#orb-${k})"/>`).join('')}
  <circle cx="12" cy="12" r="12" fill="url(#orb-core)"/>
  <g clip-path="url(#orb-ball)"><rect class="shine" x="-16" y="-6" width="10" height="36" fill="url(#orb-shine)"/></g>
  <circle cx="12" cy="12" r="11.4" stroke="#fff" stroke-opacity="0.85" stroke-width="1.2"/>
</svg>`

const RING = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle class="way" cx="12" cy="12" r="9"/><circle class="gone" cx="12" cy="12" r="9" pathLength="1"/></svg>'

export function seek({ reader, ui }, line) {
  const { visit, text } = reader
  if (!text) return
  const openings = openingsOf(line)
  let stop = () => {}
  if (ui.panelMode) ui.closePanel()
  const look = () => {
    if (!reader.isOpen || reader.visit !== visit) return stop()
    if (reader.phase !== 'reading') return void setTimeout(look, SEEK_MS)
    const at = openings.findIndex((words) => text.find(words, 1).length)
    if (at < 0 || at && !text.ready) return text.ready && stop()
    stop()
    reader.lookFor(openings[at])
    reader.goToFind(0)
    ui.syncFinder()
  }
  text.hurry()
  stop = text.onRead(look)
  look()
}

function swallowRelease() {
  const end = () => { for (const name of RELEASE) removeEventListener(name, swallow, true) }
  const swallow = (event) => {
    event.stopImmediatePropagation()
    event.preventDefault()
    if (event.type.startsWith('pointer')) setTimeout(end, RELEASE_MS)
  }
  for (const name of RELEASE) addEventListener(name, swallow, true)
}

const element = (tag, name, words) => Object.assign(document.createElement(tag), name ? { className: name } : {}, words === undefined ? {} : { textContent: words })

const DEEDS = {
  here: ['Read', ICON.open],
  coming: ['On its way', RING],
  failed: ['Try again', ICON.reset],
  nowhere: ['Add to vault', ICON.plus],
}

export function connect(app) {
  const { reader, ui } = app
  const lent = host.beyond
  if (!lent) return
  let book = null
  let query = ''
  let isOn = false
  let timer = null
  let glow = null
  let box = null
  let drawn = []

  const isHere = (mine) => book === mine && reader.isOpen && reader.visit === mine.visit
  const isFor = () => !!book && lent.isFor(book.item)
  const answerNow = () => book?.answers.get(query) ?? null
  const isBusy = (answer) => !!answer && !(answer.quotes && answer.editions)

  function dress() {
    const field = document.getElementById('f-q')?.parentElement
    glow = box = null
    drawn = []
    if (!field || ui.panelMode !== 'book' || ui.searched !== reader || !isFor()) return
    glow = element('button', 'glow')
    glow.type = 'button'
    glow.dataset.ours = ''
    glow.innerHTML = `${ORB}${ICON.loupe}`
    glow.addEventListener('click', press)
    field.querySelector(':scope > svg')?.replaceWith(glow)
    box = element('div')
    box.id = 'f-beyond'
    box.hidden = true
    box.setAttribute('aria-live', 'polite')
    document.getElementById('f-finds').after(box)
  }

  function shineOnce() {
    if (!glow || isOn || !isLine(query) || glow.dataset.hint !== undefined) return
    try {
      const times = Number(localStorage.getItem(TOLD) ?? 0)
      if (times >= TELL_TIMES) return
      localStorage.setItem(TOLD, String(times + 1))
    } catch { return }
    glow.dataset.hint = ''
  }

  function follow() {
    if (!glow?.isConnected) return
    const now = plainLine(reader.search?.q ?? '')
    if (now !== query) {
      query = now
      clearTimeout(timer)
      const known = answerNow()
      if (known && !known.isLost) isOn = true
      else if (isOn && isLine(query)) timer = setTimeout(() => ask(query), PAUSE_MS)
      shineOnce()
    }
    draw()
  }

  function dim() {
    clearTimeout(timer)
    isOn = false
    query = ''
  }

  function press(event) {
    isOn = !isOn
    if (isOn && event?.detail && !isLine(query)) document.getElementById('f-q').focus({ preventScroll: true })
    clearTimeout(timer)
    glow.removeAttribute('data-hint')
    try { localStorage.setItem(TOLD, String(TELL_TIMES)) } catch { }
    if (isOn && isLine(query) && (answerNow()?.isLost ?? true)) ask(query)
    else draw()
  }

  function ask(text) {
    const mine = book
    const answer = { quotes: null, editions: null, why: '', isLost: false }
    mine.answers.delete(text)
    mine.answers.set(text, answer)
    while (mine.answers.size > KEPT) mine.answers.delete(mine.answers.keys().next().value)
    const to = translation.isEnabled() ? translation.bookChoice().to ?? translation.suggested() ?? null : null
    const asked = { book: mine.item, text, to, from: translation.tongue() ?? '' }
    for (const part of ['quotes', 'editions']) {
      void call('POST', '/beyond', { part, ...asked }).then(({ finds }) => { answer[part] = finds }, (failure) => {
        console.warn('beyond', failure.message)
        answer[part] = []
        if (part === 'quotes') Object.assign(answer, { why: failure.message, isLost: true })
      }).then(() => { if (isHere(mine)) draw() })
    }
    draw()
  }

  function dressDeed(figure, card) {
    const { button, sign } = figure
    const { at, share, can } = card
    const said = at === 'nowhere' && !can ? null : DEEDS[at]
    const state = `${said?.[0]} ${share}`
    if (figure.state === state) return
    figure.state = state
    button.disabled = !said || at === 'coming'
    button.dataset.at = said ? at : 'none'
    if (said) button.setAttribute('aria-label', `${said[0]}: ${card.title}`)
    if (sign.dataset.at !== button.dataset.at) {
      sign.dataset.at = button.dataset.at
      sign.innerHTML = said?.[1] ?? ''
    }
    if (at === 'coming') {
      sign.toggleAttribute('data-lost', share === null)
      sign.querySelector('.gone').style.strokeDashoffset = String(1 - (share ?? 0.25))
    }
  }

  function figureOf(find, card, isVersion) {
    const at = element('figure', isVersion ? 'version' : '')
    const words = element('blockquote')
    words.lang = find.language || find.lang || ''
    const [before, hit, after] = partsOf(find.line, isVersion)
    words.append(element('span', '', before), element('b', '', hit), element('span', '', after))
    const button = element('button', 'source')
    button.type = 'button'
    button.dataset.ours = ''
    const name = element('span', 'w')
    name.append(element('cite', '', card.title), element('small', '', [card.by, card.year].filter(Boolean).join(' · ')))
    const sign = element('i', 'deed')
    button.append(name, sign)
    button.addEventListener('click', () => lent.take(find))
    at.append(words, button)
    const figure = { at, find, button, sign, state: '' }
    dressDeed(figure, card)
    return figure
  }

  const waiting = (isVersion) => { const at = element('div', isVersion ? 'waits version' : 'waits'); at.append(element('i'), element('i'), element('i')); return { at } }

  function partOf(finds, isVersion) {
    if (!finds) return isVersion ? [waiting(true)] : [waiting(false), waiting(false), waiting(false)]
    const cards = lent.cards(finds)
    return finds.map((find, k) => figureOf(find, cards[k], isVersion))
  }

  const quiet = (words) => ({ at: element('p', 'quiet', words) })

  function creditLine() {
    const at = element('a', 'credit', 'Data via Scry')
    Object.assign(at, { href: SCRY, rel: 'noopener' })
    at.dataset.ours = ''
    at.addEventListener('click', (event) => { event.preventDefault(); host.outside(SCRY, app.canvas) })
    return { at }
  }

  function contents() {
    if (!isOn || !query) return []
    if (!isLine(query)) return [quiet('A whole line can lead beyond this book.')]
    const answer = answerNow()
    if (!answer) return partOf(null, false)
    const found = [...partOf(answer.editions, true), ...partOf(answer.quotes, false)]
    if (!found.length) return [quiet(answer.why || 'Nobody else has this line.')]
    return isBusy(answer) ? found : [...found, ...(answer.why ? [quiet(answer.why)] : []), creditLine()]
  }

  const signNow = () => { const answer = answerNow(); return [isOn, query, !!answer, answer?.quotes?.length, answer?.editions?.length, answer?.why].join('|') }

  function draw() {
    if (!glow?.isConnected) return
    const answer = answerNow()
    glow.setAttribute('aria-pressed', String(isOn))
    nameIt(glow, isOn ? 'Stay in this book' : 'Look beyond this book')
    glow.toggleAttribute('data-busy', isOn && isLine(query) && (!answer || isBusy(answer)))
    glow.parentElement.toggleAttribute('data-glows', isOn)
    const sign = signNow()
    if (box.dataset.sign === sign) return refresh()
    box.dataset.sign = sign
    const known = new Map(drawn.filter(({ find }) => find).map((figure) => [figure.find, figure]))
    drawn = contents().map((part) => known.get(part.find) ?? part)
    box.replaceChildren(...drawn.map(({ at }) => at))
    box.hidden = !drawn.length
  }

  function refresh() {
    const figures = drawn.filter(({ find }) => find)
    if (!figures.length) return
    const cards = lent.cards(figures.map(({ find }) => find))
    figures.forEach((figure, k) => dressDeed(figure, cards[k]))
  }

  const [openBook, showFinds, closePanel, readText] = [ui.openBook.bind(ui), ui.showFinds.bind(ui), ui.closePanel.bind(ui), reader.readText.bind(reader)]
  reader.readText = (doc) => {
    readText(doc)
    dim()
    book = { visit: reader.visit, item: itemOf(reader.meta.id), answers: new Map() }
  }
  ui.openBook = (...how) => {
    openBook(...how)
    query = ''
    dress()
    follow()
  }
  ui.showFinds = (...how) => {
    showFinds(...how)
    follow()
  }
  ui.closePanel = (...how) => {
    closePanel(...how)
    dim()
    glow = box = null
  }
  lent.watch(refresh)

  const find = document.querySelector('#picked [data-act="find"]')
  let isDown = false
  find.addEventListener('pointerdown', () => { isDown = true })
  for (const name of ['pointerup', 'pointercancel', 'pointerleave']) find.addEventListener(name, () => { isDown = false })
  twoPresses(find, {
    press() {},
    open() {
      const text = ui.pickedIn === reader && reader.picked ? reader.pickedText() : ''
      if (!text || !isFor()) return
      if (isDown) swallowRelease()
      isDown = false
      reader.dropPicked()
      ui.openSearch(text)
      if (!isOn) press()
    },
  })
}
