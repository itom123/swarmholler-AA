import { call } from './account.js'
import * as card from './namecard.js'
import { placedMarks, placedText, printedMarks, printedText, touchBoxes } from './marking.js'
import { chosen, finderOf } from './names.js'
import { sign, tellOnce } from './signs.js'
import { translation } from './translate.js'

export const ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.8 8.2V6a2.2 2.2 0 0 1 2.2-2.2h2.2M15.8 3.8H18A2.2 2.2 0 0 1 20.2 6v2.2M20.2 15.8V18a2.2 2.2 0 0 1-2.2 2.2h-2.2M8.2 20.2H6A2.2 2.2 0 0 1 3.8 18v-2.2"/><path d="M12 12.2a2.7 2.7 0 1 0 0-5.4 2.7 2.7 0 0 0 0 5.4ZM7.4 17c.5-1.7 2.3-2.6 4.6-2.6s4.1.9 4.6 2.6"/></svg>'

export const KINDS = [['person', 'People'], ['place', 'Places'], ['group', 'Groups'], ['work', 'Works'], ['term', 'Terms']]
const START = { kinds: KINDS.map(([kind]) => kind), mentions: 'first', ink: 'print', ahead: false }
const LOOK_MS = [900, 1800, 2600, 4000, 6000]
const AGAIN_MS = 20_000
const STOPPED = new Set(['no_text', 'limit'])
const HOVER_MS = 160
const AHEAD = [1, 2]

export const xray = { app: null, listeners: new Set() }

export function connect(app) {
  const { reader, ui } = app
  xray.app = app
  app.xray = xray
  let book = null
  let timer = null
  let told = 0
  let hovered = null
  const own = sign({ id: 'rb-xray', icon: ICON, before: document.getElementById('rb-bookmark'), press, settings: () => xray.open?.() })

  const choice = () => ({ ...START, ...translation.choice.xray })
  const isOn = () => !!book && translation.isEnabled() && !!translation.bookChoice().xray
  const isHere = (mine) => book === mine && reader.isOpen && reader.visit === mine.visit
  const direction = () => { const { to } = translation.bookChoice(); return to ?? null }
  const isSaid = () => translation.isShown() && !!direction()

  const hasNames = () => (isSaid() ? book.items.some(({ said }) => said) : !!book.items.length)

  function wear() {
    own.show({ isHidden: !book || !translation.isEnabled(), isOn: isOn(), isBusy: isOn() && !book.isOver && !hasNames(), name: isOn() ? 'Hide the X-ray' : 'X-ray' })
    for (const listener of xray.listeners) listener()
  }

  function start() {
    reader.text?.hurry()
    void bring()
  }

  async function bring(tries = 0) {
    clearTimeout(timer)
    const mine = book
    if (!mine || !isOn()) return
    const to = direction()
    try {
      const [here = 1] = translation.visible()
      const said = await call('POST', '/translation/xray', { book: mine.item, to, stage: 'whole', at: translation.shareOf(here), have: mine.to === to ? mine.version : '' })
      if (!isHere(mine) || direction() !== to) return
      Object.assign(mine, { share: said.share, isWhole: said.whole, about: said.about, isOver: said.state === 'ready' || STOPPED.has(said.trouble) })
      if (said.items) take(mine, said, to)
      const isFull = said.state === 'ready' && said.whole
      if (isFull && mine.isReading) translation.renew()
      mine.isReading = !isFull
      if (said.message && Date.now() - told > 20_000) {
        told = Date.now()
        ui.toast(said.message, 5000)
      }
      wear()
      if (!isFull && !STOPPED.has(said.trouble)) timer = setTimeout(bring, said.trouble ? AGAIN_MS : LOOK_MS[Math.min(tries, LOOK_MS.length - 1)], tries + 1)
    } catch (failure) {
      if (!isHere(mine)) return
      console.warn('x-ray', failure.message)
      if (!failure.status || failure.status >= 500) timer = setTimeout(bring, AGAIN_MS, tries)
      mine.isOver = true
      wear()
    }
  }

  function take(mine, { items, version }, to) {
    Object.assign(mine, { items, version, to, finders: {}, places: new Map() })
    mine.byId = new Map(items.map((item) => [item.id, item]))
    for (const page of mine.pages.values()) page.print = null
    const changed = [...reader.pages.keys()].filter((n) => signOf(n) !== (mine.pages.get(n)?.sign ?? ''))
    if (changed.length) translation.repaint(changed)
    card.refresh()
    void look()
  }

  function finder(side) {
    return (book.finders[side] ??= finderOf(book.items, side === 'said' ? { isSaid: true, language: book.to } : { language: translation.tongue() ?? '' }))
  }

  const pick = (found) => { const { kinds, mentions } = choice(); return chosen(found, { kinds: new Set(kinds), mentions, isNew: (id) => (book.byId.get(id)?.first ?? 0) > translation.shareOf(translation.visible()[0] ?? 1) - 0.002 }) }

  function pageOf(n) {
    if (!book.pages.has(n)) book.pages.set(n, { print: null, touch: [], sign: '' })
    return book.pages.get(n)
  }

  function inPrint(n) {
    const leaf = translation.leaf(n)
    if (!leaf?.read || !book.items.length) return null
    const page = pageOf(n)
    if (page.print?.read !== leaf.read.blocks) {
      const text = printedText(leaf.read)
      page.print = { read: leaf.read.blocks, text, found: finder('own').find(text.text) }
    }
    return page.print
  }

  const signFor = (found) => found.map(({ id, a }) => `${id}${a}`).join(' ')

  function signOf(n) {
    if (!translation.isPlaced(n)) { const print = inPrint(n); return print ? signFor(pick(print.found)) : '' }
    const { placed } = translation.leaf(n)
    return placed ? signFor(pick(finder('said').find(placedText(placed).text))) : book.pages.get(n)?.sign ?? ''
  }

  function isMarked(n) {
    if (!isOn() || !book?.items.length) return false
    return translation.isPlaced(n) || !!signOf(n)
  }

  function marks(n, { leaf, sheet, dots, faceRuler, W, H }) {
    const page = pageOf(n)
    let made = []
    if (sheet) {
      const text = placedText(sheet)
      const found = pick(finder('said').find(text.text))
      made = placedMarks({ faceRuler }, text, found)
      page.sign = signFor(found)
    } else {
      if (dots && !leaf.read.isTyped && !leaf.isLevel) dots()
      const print = inPrint(n)
      const found = pick(print.found)
      made = printedMarks(leaf.read, print.text, found, { W, H })
      const sharp = signFor(found)
      if (dots && made.length && page.sharp?.of !== sharp) page.sharp = { of: sharp, words: translation.refine(leaf, [...new Set(made.map(({ line }) => line))], dots()) }
      if (page.sharp?.of === sharp) made = printedMarks({ words: page.sharp.words }, print.text, found, { W, H })
      page.sign = sharp
    }
    const boxes = touchBoxes(made, { W, H, tilt: (sheet ? sheet.tilt : leaf.read.tilt) ?? 0 })
    const byId = new Map()
    made.forEach(({ id }, k) => byId.set(id, [...(byId.get(id) ?? []), boxes[k]]))
    page.touch = [...byId].map(([id, own]) => ({ boxes: own, open: (spot) => show(id, spot), near: () => warm(id) }))
    return made
  }

  async function look() {
    const mine = book
    if (!mine || !isOn()) return
    const here = translation.visible()
    if (!here.length) return
    const pages = [...here, ...AHEAD.flatMap((step) => here.map((n) => n + step * here.length)), ...here.map((n) => n - here.length)].filter((n) => n > 0 && n <= reader.meta.pages)
    for (const n of pages) {
      const isKnown = !!translation.leaf(n)?.read
      await translation.read(n).catch(() => null)
      if (!isHere(mine) || !isOn()) return
      if (!isKnown && !translation.isPlaced(n) && reader.pages.has(n) && signOf(n)) translation.repaint([n])
    }
  }

  function press() {
    if (!book) return
    const isNow = !isOn()
    const shown = [...reader.pages.keys()].filter(isMarked)
    translation.keepName({ on: isNow })
    card.close()
    if (isNow) {
      start()
      tellOnce(ui)
    } else clearTimeout(timer)
    translation.repaint(isNow ? [...reader.pages.keys()].filter(isMarked) : shown)
    void look()
    wear()
  }

  function change(patch) {
    if ('on' in patch) return patch.on === isOn() ? null : press()
    const before = [...reader.pages.keys()].filter(isMarked)
    translation.keepName(patch)
    if (!('ahead' in patch)) translation.repaint([...new Set([...before, ...[...reader.pages.keys()].filter(isMarked)])])
    card.refresh()
    wear()
  }

  async function warm(id) {
    const mine = book
    const item = mine?.byId.get(id)
    if (!item?.said || item.more || item.asked === mine.to || !item.facts.length && !item.with.length) return
    const { to } = mine
    item.asked = to
    let said = null
    try {
      said = (await call('POST', '/translation/xray/more', { book: mine.item, to, ids: [id] })).more[id]
    } catch (failure) { console.warn('x-ray', failure.message) }
    const now = mine.byId.get(id)
    if (!now || mine.to !== to) return
    if (said?.mark === now.mark) now.more = said
    else if (now === item) now.isAlone = true
    if (isHere(mine)) card.refresh()
  }

  function show(id, spot) {
    const item = book?.byId.get(id)
    if (!item) return
    if (isSaid()) void warm(id)
    card.open(item, spot)
  }

  translation.names = { isOn: isMarked, marks, ink: () => choice().ink }

  Object.assign(xray, {
    change, choice, show, isOn, isSaid, press, direction, again: () => void bring(),
    warm, tongue: translation.tongue, shareHere: () => translation.shareOf(Math.max(1, ...translation.visible()) + 0.5), pagesHere: () => { const here = translation.visible(); return here.length ? here : [1] },
    items: () => book?.items ?? [], item: (id) => book?.byId.get(id) ?? null, book: () => book, places: () => book?.places ?? new Map(),
    linksOn: (n) => (isMarked(n) ? book.pages.get(n)?.touch ?? [] : []),
    hover(link) {
      if (hovered?.link === link) return
      clearTimeout(hovered?.timer)
      hovered = link?.near && isSaid() ? { link, timer: setTimeout(link.near, HOVER_MS) } : null
    },
  })

  const readText = reader.readText.bind(reader)
  reader.readText = (doc) => {
    readText(doc)
    book = { item: translation.book().item, visit: reader.visit, items: [], byId: new Map(), version: '', to: null, share: 0, isWhole: false, isOver: false, pages: new Map(), finders: {}, places: new Map() }
    wear()
    void translation.begin().then(() => {
      if (!isOn()) return wear()
      start()
    })
  }
  const close = reader.close.bind(reader)
  reader.close = (...how) => {
    clearTimeout(timer)
    card.close()
    book = null
    wear()
    return close(...how)
  }

  let state = ''
  translation.listeners.add(() => {
    if (!book) return
    const now = `${book.visit} ${translation.visible().join()} ${isOn()} ${direction()} ${isSaid()}`
    if (now === state) return
    state = now
    card.close()
    if (isOn() && book.to !== direction()) start()
    void look()
    wear()
  })

  card.connect(app, xray)
  wear()
}
