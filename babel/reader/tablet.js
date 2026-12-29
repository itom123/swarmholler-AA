import { InkLayer } from '../js/ink.js'
import { nameIt } from '../js/icons.js'
import { call } from './account.js'
import { itemOf, isPages } from './forms.js'
import { open as openPrint } from './printed.js'
import * as slip from './slip.js'
import { bare, besideLines, boxesOf, drawnAt, layInMargin, locateAll, loosened, marginOf, onWords, readBook, spotOf } from './tied.js'

const HIDDEN = 'folio.tablet.hidden'
const NEW_UNITS = 227 / 72
const OLD_SCREEN = { left: 702, wide: 1404, high: 1872 }
const STEP = 8
const NIB = 0.951
const AT_ONCE = 8
const LOOK_MS = 60_000
const PAUSE_MS = 200
const WORDS_MS = 8000
const PENCILS = new Set([1, 7, 13, 14])
const MARKERS = new Set([5, 18, 23])
const COVER = 0.8
const NUMBER_HIGH = 0.012
const BAR = { apart: 0.012, wide: 0.004 }
const GREY = [178, 178, 184, 0.62]
const LIGHT = { yellow: [255, 240, 130, 0.8], green: [176, 238, 142, 0.62], pink: [255, 150, 200, 0.48], blue: [150, 208, 255, 0.55], orange: [255, 195, 140, 0.7], grey: GREY, black: GREY }
const COVERS = { film: 0.75, marker: 0.6 }
const NO_HUE = 24
const ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4.8" y="3.4" width="14.4" height="17.2" rx="2.4"/><path d="M8.2 14.4c1.5-4.4 2.8-5.4 3.4-4.7.8 1.1-1.9 4.5-.5 5 1.2.4 1.8-2.1 2.8-2.1.8 0 .6 1.5 1.9 1.5"/></svg>'

const rgb = (hex) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16))

export function lightOf(colour, covers = COVERS.film) {
  if (colour[0] !== '#') return LIGHT[colour] ?? LIGHT.yellow
  const own = rgb(colour)
  if (colour.length === 9) return [...own, parseInt(colour.slice(7), 16) / 255]
  return Math.max(...own) - Math.min(...own) < NO_HUE ? GREY : [...own, covers]
}

const round = (value) => Math.round(value * 1e5) / 1e5
const escaped = (text) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')

export function placing({ width, height, place, isOld, sheet, toView = (x, y) => [x, height - y] }) {
  const [wide, high] = sheet ? [sheet[2] - sheet[0], sheet[3] - sheet[1]] : [width, height]
  const units = isOld ? Math.min(OLD_SCREEN.wide / wide, OLD_SCREEN.high / high) : NEW_UNITS
  const left = isOld ? OLD_SCREEN.left : (units * wide) / 2
  const own = width / height
  const [across, down] = own > place ? [1, place / own] : [own / place, 1]
  const box = (x, y) => [(1 - across) / 2 + (x / width) * across, (1 - down) / 2 + (y / height) * down]
  return {
    ink: (x, y) => (sheet ? box(...toView(sheet[0] + (x + left) / units, sheet[3] - y / units)) : box((x + left) / units, y / units)),
    byOrigin: (x, y) => box(...toView((x + left) / units, high - y / units)),
    wide: (size) => (size / units / width) * across,
  }
}

function drawn([tool, paint, moves], { ink, wide }) {
  const [pts, widths] = [[], []]
  let [x, y] = [0, 0]
  for (let at = 0; at < moves.length; at += 3) {
    x += moves[at]
    y += moves[at + 1]
    pts.push(...ink(x / STEP, y / STEP).map(round))
    widths.push(wide(moves[at + 2] / STEP))
  }
  if (pts.length === 2) {
    pts.push(pts[0] + 0.0005, pts[1])
    widths.push(widths[0])
  }
  return looks(tool, paint, pts, widths)
}

function looks(tool, paint, pts, widths) {
  const w = widths.reduce((sum, one) => sum + one, 0) / widths.length || 0.001
  const look = { c: rgb(paint), w: round(w), wf: widths.map((one) => Math.round((100 * one) / w) / 100 || 1), pts, tip: 'round' }
  if (MARKERS.has(tool)) {
    const [r, g, b, a] = lightOf(paint, COVERS.marker)
    return { ...look, tool: 'yellow', c: [r, g, b], a }
  }
  if (PENCILS.has(tool)) return { ...look, tool: 'pencil', a: 0.92, gf: widths.map(() => COVER) }
  return { ...look, tool: 'pen', a: 0.96 }
}

function likeness(one, other) {
  const [short, long] = [bare(one).str, bare(other).str].sort((a, b) => a.length - b.length)
  if (!short || short === long) return short ? 1 : 0
  const pairs = new Map()
  for (let k = 0; k + 1 < long.length; k += 1) pairs.set(long.slice(k, k + 2), (pairs.get(long.slice(k, k + 2)) ?? 0) + 1)
  let shared = 0
  for (let k = 0; k + 1 < short.length; k += 1) {
    const left = pairs.get(short.slice(k, k + 2)) ?? 0
    if (left) shared += 1
    pairs.set(short.slice(k, k + 2), left - 1)
  }
  return (2 * shared) / (short.length + long.length - 2)
}

export function lettersIn(words, { x0, y0, x1, y1 }) {
  const middle = (y0 + y1) / 2
  return words.lines.filter((line) => middle >= line.y0 && middle <= line.y1).map(({ a, b }) => {
    let said = ''
    for (let k = a; k < b; k += 1) if (words.xs[k] + words.xe[k] >= 2 * x0 && words.xs[k] + words.xe[k] <= 2 * x1) said += words.str[k]
    return said
  }).join(' ')
}

const boxesAt = (boxes, spot) => boxes.map(([x, y, w, h]) => {
  const [[x0, y0], [x1, y1]] = [spot(x, y), spot(x + w, y + h)]
  return { x0: Math.min(x0, x1), y0: Math.min(y0, y1), x1: Math.max(x0, x1), y1: Math.max(y0, y1) }
})

function placed(text, boxes, { ink, byOrigin }, words) {
  const [shown, origin] = [boxesAt(boxes, ink), boxesAt(boxes, byOrigin)]
  if (!words) return shown
  const [here, there] = [shown, origin].map((all) => likeness(text, all.map((box) => lettersIn(words, box)).join(' ')))
  return there > here ? origin : shown
}

function filmOf(colour) {
  const [r, g, b, a] = lightOf(colour)
  return { c: [r, g, b], a }
}

function lit([colour, text, boxes], spot, { words }) {
  return { ...filmOf(colour), text, boxes: placed(text, boxes, spot, words) }
}

const marksOf = ({ c, a, text, boxes }, place) => boxes.map(({ x0, y0, x1, y1 }, at) => {
  const middle = round((y0 + y1) / 2)
  return { tool: 'yellow', c, a, w: round((y1 - y0) / place / NIB), wf: [1, 1], tip: 'chisel', pts: [round(x0), middle, round(x1), middle], t: at ? '' : text }
})

export function layUnder(pen, films, wide, high) {
  const colours = new Map()
  for (const film of films) {
    const key = `${film.c} ${film.a}`
    colours.set(key, { ...film, boxes: [...(colours.get(key)?.boxes ?? []), ...film.boxes] })
  }
  pen.save()
  pen.globalCompositeOperation = 'destination-over'
  for (const { c, a, boxes } of colours.values()) {
    pen.globalAlpha = a
    pen.fillStyle = `rgb(${c})`
    pen.beginPath()
    for (const { x0, y0, x1, y1 } of boxes) pen.rect(x0 * wide, y0 * high, (x1 - x0) * wide, (y1 - y0) * high)
    pen.fill('nonzero')
  }
  pen.restore()
}

export function partsOf(layer, geometry) {
  const spot = placing({ ...geometry, isOld: layer.old, sheet: layer.sheet })
  const isHere = layer.sheet ? ({ pts }) => pts.some((u, k) => k % 2 === 0 && u > 0 && u < 1) : () => true
  const films = layer.lit.map((one) => lit(one, spot, geometry)).filter(({ boxes }) => !layer.sheet || boxes.some(({ x0, x1 }) => x1 > 0 && x0 < 1))
  return {
    films,
    marks: films.flatMap((film) => marksOf(film, geometry.place)),
    ink: layer.strokes.filter(([, , moves]) => moves.length).map((one) => drawn(one, spot)).filter(isHere),
  }
}

const strokeOf = ({ tool, paint, points }) => {
  const rows = points.length === 1 ? [points[0], [points[0][0] + 0.0005, ...points[0].slice(1)]] : points
  return looks(tool, paint, rows.flatMap(([x, y]) => [round(x), round(y)]), rows.map((row) => row[2]))
}

const slipOf = ({ w, h, s, t }) => ({ w, h, t, strokes: (wide, high) => drawnAt({ s, x: 0, y: 0, scale: 1 }, 1).map(({ points, ...one }) => strokeOf({ ...one, points: points.map(([x, y, width]) => [x / wide, y / high, width / wide]) })) })

export function pageOfNotes(items, { words, place, isRight, taken = [] }) {
  const found = { films: [], marks: [], ink: [], slips: [] }
  const beside = []
  for (const { note, piece, isNear, isFirst } of items) {
    if (note.k === 'lit' && !isNear) {
      const film = { ...filmOf(note.c), text: isFirst ? note.t : '', boxes: boxesOf(words, piece) }
      if (!film.boxes.length) continue
      found.films.push(film)
      found.marks.push(...marksOf(film, place))
    } else if (note.k === 'lit') {
      const line = spotOf(words, piece)
      const margin = marginOf(words, isRight)
      const x = margin.isRight ? margin.left - BAR.apart / 2 : margin.right + BAR.apart / 2
      if (line) found.ink.push({ ...looks(17, `#${filmOf(note.c).c.map((one) => Math.round(0.86 * one).toString(16).padStart(2, '0')).join('')}`, [x, line.y0, x, line.y1].map(round), [BAR.wide, BAR.wide]), t: note.t })
    } else if (note.k === 'on' && !isNear) found.ink.push(...onWords(words, piece, note, place).map(strokeOf))
    else if (note.k === 'by' && !isNear) found.ink.push(...besideLines(words, piece, note, place).map(strokeOf))
    else if (isFirst) {
      const line = spotOf(words, piece)
      beside.push({ ...(note.k === 'note' ? note : loosened(note)), v: line ? line.y0 : 0.1 })
    }
  }
  if (beside.length) {
    for (const one of layInMargin(beside, marginOf(words, isRight), place, taken)) {
      found.ink.push(...drawnAt(one, place).map(strokeOf))
      found.slips.push({ x: one.x, y: one.y, wide: one.wide, high: one.high, ...slipOf(one) })
    }
  }
  return found
}

let app = null
let isOn = true
let book = null

const of = (ink) => (isOn && book && ink === app?.reader.ink ? book.drawn : null)

const all = ({ marks, ink }) => [...marks, ...ink]
const justInk = ({ ink }) => ink

function lend(ink, pages, part, job) {
  const more = of(ink)
  const lent = pages.filter((page) => more?.has(page) && part(more.get(page)).length)
  const own = lent.map((page) => [page, ink.marks.get(page)])
  for (const [page, strokes] of own) ink.marks.set(page, [...part(more.get(page)), ...(strokes ?? [])])
  try { return job() } finally {
    for (const [page, strokes] of own) {
      if (strokes) ink.marks.set(page, strokes)
      else ink.marks.delete(page)
    }
  }
}

export function lendTheTablet() {
  const { redraw, texture } = InkLayer.prototype
  InkLayer.prototype.redraw = function (page) {
    const picture = this.layers.get(page)
    const isBaseReady = !!picture?.base && !picture.baseDirty
    lend(this, [page], justInk, () => redraw.call(this, page))
    const films = of(this)?.get(page)?.films
    if (!picture || !films?.length || picture.base && isBaseReady) return
    const { base, bctx, ctx, canvas } = picture
    if (base) layUnder(bctx, films, base.width, base.height)
    layUnder(ctx, films, canvas.width, canvas.height)
  }
  InkLayer.prototype.texture = function (page) { return lend(this, [page], all, () => texture.call(this, page)) }
}

export function connect(folio) {
  app = folio
  const { reader, ui } = app
  const readText = reader.readText.bind(reader)
  const close = reader.close.bind(reader)
  const showFinds = ui.showFinds.bind(ui)
  const fillNotes = ui.fillNotes.bind(ui)
  const button = Object.assign(document.createElement('button'), { type: 'button', className: 'ib r', id: 'rb-tablet', innerHTML: ICON, hidden: true })
  document.getElementById('rb-bookmark').before(button)
  isOn = localStorage.getItem(HIDDEN) !== '1'

  const ask = (body) => call('POST', '/paper/layer', { book: itemOf(reader.meta.id), ...body })
  const isHere = (mine) => book === mine && reader.isOpen && reader.visit === mine.visit
  const repaint = (pages) => { if (reader.isOpen) for (const page of pages) reader.ink?.invalidate(page) }

  function wear() {
    button.hidden = !book?.tags.size
    button.setAttribute('aria-pressed', String(isOn))
    nameIt(button, isOn ? 'Hide the tablet notes' : 'Show the tablet notes')
  }

  const wordsOn = (page) => new Promise((done) => {
    const limit = setTimeout(done, WORDS_MS, null)
    const tell = (words) => { clearTimeout(limit); done(words ?? null) }
    const words = reader.text?.words(page, tell)
    if (words) tell(words)
  })

  async function geometryOf(page, isCut) {
    const { doc, d } = reader
    const sheet = await doc.getPage(page)
    const view = sheet.getViewport({ scale: 1 })
    const isMoved = view.viewBox.slice(0, 2).some((edge) => Math.abs(edge) > 0.5)
    const words = isMoved || isCut ? await wordsOn(page) : null
    return { words, width: view.width, height: view.height, place: d.Wp / d.Hp, toView: view.rotation ? undefined : (x, y) => view.convertToViewportPoint(x, y) }
  }

  const wholeText = (mine) => new Promise((done) => {
    const { text } = reader
    if (!text) return done(null)
    text.hurry()
    const look = () => {
      if (!isHere(mine) || reader.text !== text) done(null)
      else if (text.ready) done(text.pages)
      else return false
      return true
    }
    if (look()) return
    const stop = text.onRead(() => { if (look()) stop() })
  })

  async function bringTied(mine, wanted) {
    for (let at = 0; at < wanted.length; at += AT_ONCE) {
      const pages = wanted.slice(at, at + AT_ONCE)
      const { layers } = await ask({ pages })
      if (!isHere(mine)) return
      for (const page of pages) mine.notes.delete(page)
      for (const { page, notes = [] } of layers) mine.notes.set(page, [...(mine.notes.get(page) ?? []), ...notes])
    }
    const pages = await wholeText(mine)
    if (!pages || !isHere(mine)) return
    const all = [...mine.notes].sort(([a], [b]) => a - b).flatMap(([from, notes]) => notes.map((note) => ({ from, note })))
    mine.text ??= readBook(pages)
    mine.placed = locateAll(mine.text, all.map(({ note }) => note)).map((found, k) => ({ ...all[k], ...found }))
    const items = new Map()
    for (const { note, pieces = [], isNear } of mine.placed) pieces.forEach((piece, k) => items.set(piece.page, [...(items.get(piece.page) ?? []), { note, piece, isNear, isFirst: k === 0 }]))
    const here = reader.pageHere()
    const order = [...new Set([...items.keys(), ...mine.drawn.keys()])].sort((a, b) => Math.abs(a - here) - Math.abs(b - here))
    const place = reader.d.Wp / reader.d.Hp
    for (const page of order) {
      const words = items.has(page) ? await wordsOn(page) : null
      if (!isHere(mine)) return
      const taken = (openPrint.prints?.begins ?? []).filter(([n]) => n === page).map(([, v]) => [v - NUMBER_HIGH, v + NUMBER_HIGH])
      if (words) mine.drawn.set(page, pageOfNotes(items.get(page), { words, place, isRight: !!reader.sideWith(page), taken }))
      else mine.drawn.delete(page)
      if (isOn) repaint([page])
    }
  }

  async function bring(mine, wanted) {
    if (mine.isTied) return bringTied(mine, wanted)
    const here = reader.pageHere()
    const back = (page) => reader.doc.back?.(page) ?? page
    const order = wanted.sort((a, b) => Math.abs(back(a) - here) - Math.abs(back(b) - here))
    for (let at = 0; at < order.length; at += AT_ONCE) {
      const pages = order.slice(at, at + AT_ONCE)
      const { layers } = await ask({ pages })
      const found = new Map(pages.map((page) => [back(page), { films: [], marks: [], ink: [] }]))
      for (const layer of layers) {
        const page = back(layer.page)
        if (!isHere(mine)) return
        if (!(page > 0 && page <= reader.meta.pages) || !found.has(page)) continue
        const parts = partsOf(layer, await geometryOf(page, !!layer.sheet))
        for (const [name, list] of Object.entries(parts)) found.get(page)[name].push(...list)
      }
      if (!isHere(mine)) return
      for (const [page, strokes] of found) mine.drawn.set(page, strokes)
      if (isOn) repaint(found.keys())
    }
  }

  async function look(mine) {
    if (mine.isBusy || !isHere(mine)) return
    mine.isBusy = true
    try {
      const { enabled, pages } = await ask({})
      mine.isOver = !enabled
      if (!enabled || !isHere(mine)) return
      const now = new Map(Object.entries(pages).map(([page, tag]) => [Number(page), tag]))
      const changed = [...new Set([...now.keys(), ...mine.tags.keys()])].filter((page) => now.get(page) !== mine.tags.get(page))
      if (changed.length) mine.finds.clear()
      const before = mine.tags
      mine.tags = now
      wear()
      try { await bring(mine, changed) } catch (failure) {
        mine.tags = before
        throw failure
      }
    } catch (failure) {
      if (failure.status === 404) mine.isOver = true
      else console.warn('tablet', failure.message)
    } finally { mine.isBusy = false }
  }

  function open() {
    book = null
    wear()
    slip.close()
    const { meta, visit } = reader
    book = { visit, isTied: isPages(meta.id) || !!meta.text, tags: new Map(), notes: new Map(), placed: [], drawn: new Map(), finds: new Map(), isBusy: false, isOver: false }
    void look(book)
  }

  reader.readText = (doc) => {
    readText(doc)
    open()
  }
  reader.close = (...how) => {
    book = null
    slip.close()
    wear()
    return close(...how)
  }
  const again = () => { if (book && !book.isOver && !document.hidden) void look(book) }
  setInterval(again, LOOK_MS)
  document.addEventListener('visibilitychange', again)

  button.addEventListener('click', () => {
    if (!book) return
    isOn = !isOn
    slip.close()
    try { localStorage.setItem(HIDDEN, isOn ? '0' : '1') } catch { }
    wear()
    repaint(book.drawn.keys())
    if (ui.panelMode === 'book' && reader.search) ui.showFinds(true)
  })

  ui.fillNotes = (box) => lend(reader.ink, [...(book?.drawn.keys() ?? [])], all, () => fillNotes(box))

  reader.tabletPages = () => book?.drawn ?? new Map()
  const slipAt = (x, y) => {
    const hit = isOn && book?.isTied && !reader.tool ? reader.hitPage(x, y) : null
    return hit && { note: slip.under(book.drawn.get(hit.page)?.slips, hit.u, hit.v), page: hit.page }
  }
  const tap = reader.tap.bind(reader)
  reader.tap = (x, y, ...more) => {
    if (slip.close()) return
    const { note, page } = slipAt(x, y) ?? {}
    const spot = note && !reader.pickFlag(x, y) && reader.pagePx(page, note.x + note.wide / 2, note.y + note.high / 2)
    if (!spot) return tap(x, y, ...more)
    app.clearPeek()
    slip.open(note, spot, 'Handwriting')
  }
  const mouseHover = reader.mouseHover.bind(reader)
  reader.mouseHover = (x, y) => {
    mouseHover(x, y)
    if (slipAt(x, y)?.note) app.canvas.style.cursor = 'pointer'
  }
  window.addEventListener('keydown', (event) => { if (event.key === 'Escape' && slip.close()) event.stopImmediatePropagation() }, true)
  window.addEventListener('wheel', slip.close, { passive: true })
  window.addEventListener('resize', slip.close)

  function whereIs({ page, text }) {
    if (!book.isTied) return reader.doc.back?.(page) ?? page
    const own = book.placed.filter(({ from, pieces }) => from === page && pieces?.length)
    const said = text && bare(text).str
    const exact = said && own.find(({ note }) => { const words = bare(note.t).str; return words && (words.includes(said) || said.includes(words)) })
    return (exact || own.find(({ note }) => text ? note.k === 'lit' : note.k !== 'lit') || own[0])?.pieces[0].page ?? null
  }

  const rowOf = (found) => {
    const page = whereIs(found)
    if (!page) return ''
    const { text } = found
    const name = escaped(String(reader.pageName(page)))
    return `<li><button type="button" data-page="${page}"><span class="w tablet">${ICON}${text ? escaped(text) : 'Possible handwriting'}</span><span class="n">${name}</span></button></li>`
  }

  function addFinds() {
    const box = document.getElementById('f-finds')
    const query = reader.search?.q
    if (!box || !query || !isOn || !book?.tags.size) return
    const found = book.finds.get(query)
    box.querySelector('.from-tablet')?.remove()
    if (found?.length) box.insertAdjacentHTML('afterbegin', `<ul class="rows finds from-tablet">${found.map(rowOf).join('')}</ul>`)
    if (found || query.length > 160) return
    const mine = book
    clearTimeout(mine.timer)
    mine.timer = setTimeout(async () => {
      try {
        const answer = await ask({ q: query })
        if (!isHere(mine)) return
        mine.finds.set(query, answer.found)
        if (reader.search?.q === query) addFinds()
      } catch (failure) { console.warn('tablet', failure.message) }
    }, PAUSE_MS)
  }

  ui.showFinds = (...how) => {
    showFinds(...how)
    addFinds()
  }
}
