import { ICON, nameIt } from '../js/icons.js'
import { call } from './account.js'
import { isLine, partsOf, plainLine } from './excerpt.js'
import { itemOf } from './forms.js'
import { creditLine, orb, RING } from './pearl.js'
import { host } from './realm.js'
import { twoPresses } from './signs.js'
import { translation } from './translate.js'

const PAUSE_MS = 900
const KEPT = 24
const RELEASE = ['pointerup', 'pointercancel', 'mouseup', 'click']
const RELEASE_MS = 60
const TOLD = 'folio.beyond.told'
const TELL_TIMES = 3
const LOW = 0.66
const RAISED = 0.3
const STILL = matchMedia('(prefers-reduced-motion: reduce)')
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
  const isFor = () => book?.visit === reader.visit && lent.isFor(book.item)
  const answerNow = () => book?.answers.get(query) ?? null
  const isBusy = (answer) => !!answer && !(answer.quotes && answer.editions)

  function dress() {
    const field = document.getElementById('f-q')?.parentElement
    document.getElementById('f-beyond')?.remove()
    glow = box = null
    drawn = []
    if (!field || ui.panelMode !== 'book' || ui.searched !== reader || !isFor()) return
    glow = element('button', 'glow')
    glow.type = 'button'
    glow.dataset.ours = ''
    glow.innerHTML = `${orb('glow')}${ICON.loupe}`
    glow.addEventListener('click', press)
    field.querySelector(':scope > :is(svg, .glow)')?.replaceWith(glow)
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
    if (isOn && !box.hidden) bringUp()
  }

  function bringUp() {
    const { panelBody } = ui
    const [top, around] = [box, panelBody].map((el) => el.getBoundingClientRect())
    if (top.top > around.top + around.height * LOW) panelBody.scrollBy({ top: top.top - around.top - around.height * RAISED, behavior: STILL.matches ? 'auto' : 'smooth' })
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
    return finds.map((find, k) => figureOf(find, cards[k], isVersion)).filter((_, k) => isVersion || !app.own?.has(cards[k].item))
  }

  const quiet = (words) => ({ at: element('p', 'quiet', words) })

  function contents() {
    if (!isOn || !query) return []
    if (!isLine(query)) return [quiet('A whole line can lead beyond this book.')]
    const answer = answerNow()
    if (!answer) return partOf(null, false)
    const found = [...partOf(answer.editions, true), ...partOf(answer.quotes, false)]
    if (!found.length) return [quiet(answer.why || 'Nobody else has this line.')]
    return isBusy(answer) ? found : [...found, ...(answer.why ? [quiet(answer.why)] : []), { at: creditLine(app) }]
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
    dress()
    follow()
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
