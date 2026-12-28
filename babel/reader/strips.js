import { InkLayer, inkSettings, makeStroke, MARKER_COLORS, TOOL_KIND } from '../js/ink.js'
import { boxes, letterAt, plain, wordAt } from '../js/text.js'
import { alongLine } from '../js/words.js'
import { boxOf, isFilm, layOut, LONG, paint, SHORT, shorten, under, widthFor } from './film.js'

const KEPT = 'folio.ink.v1'
const FILM = { color: 'yellow', cut: SHORT, size: 1, opacity: 1, tip: 'chisel', smooth: 0, pressure: 0, lines: true }
const HIGH_CM = 0.42
const FAR_FROM_LINES = 1.6
const DRAGGED_LINES = 0.9
const DRAGGED_PX = 10
const TOUCH_MS = 8
const PREVIEW = { page: 0.8, left: 0.06, tall: 3.3 }

const textOf = (t, { a, b }) => plain(t.str.slice(a, b))

let app = null
let version = 0
let hasNew = false
const layouts = new WeakMap()

export const changes = () => version
export const isStripTool = (tool) => tool === LONG
export const touch = () => { navigator.vibrate?.(TOUCH_MS) }
export const inkOf = () => inkSettings.markerColor(LONG)

export function takeStrips() {
  TOOL_KIND[LONG] = TOOL_KIND[SHORT] = 'marker'
  let kept = null
  try { kept = JSON.parse(localStorage.getItem(KEPT))?.[LONG] } catch { }
  const { color, cut } = { ...FILM, ...kept }
  const settings = { ...FILM, color: MARKER_COLORS.some(({ id }) => id === color) ? color : FILM.color, cut: cut === LONG ? LONG : SHORT }
  inkSettings.v[LONG] = settings
  Object.defineProperty(inkSettings.v, SHORT, { value: settings, enumerable: false })
  const button = Object.assign(document.createElement('button'), { type: 'button', id: `rb-${LONG}` })
  button.dataset.tool = LONG
  button.setAttribute('aria-pressed', 'false')
  document.getElementById('rb-pink').after(button)
}

function sideOf(page, then) {
  const { reader } = app
  const isInView = reader.leafOf.has(reader.leafWith(page))
  const words = (isInView && reader.text?.words(page, then)) || null
  const place = reader.d.Wp / reader.d.Hp
  const ends = (v) => words?.lines.find(({ y0, y1, down, turned }) => !down && !turned && v >= y0 && v <= y1) ?? null
  return { place, words, isRight: !!reader.sideWith(page), ends, column: words && reader.column(page) }
}

function nameAgain(stroke, { words, ends, place }) {
  const { y0, y1 } = boxOf(stroke, place)
  const line = ends((y0 + y1) / 2)
  if (line) stroke.t = textOf(words, line)
}

function layoutOf(ink, page) {
  const strokes = ink.marks.get(page)
  if (!strokes?.some(isFilm)) return []
  const known = layouts.get(strokes)
  if (known?.count === strokes.length && known.isSure) return known.runs
  const side = sideOf(page, () => { if (app.reader.ink === ink) ink.invalidate(page) })
  if (known?.count === strokes.length && !side.words) return known.runs
  if (side.words) strokes.filter(({ tool, t }) => tool === SHORT && t).forEach((stroke) => nameAgain(stroke, side))
  const runs = layOut(strokes, side)
  layouts.set(strokes, { runs, count: strokes.length, isSure: !!side.words })
  return runs
}

export function runsIn(ink) {
  return [...ink.marks.keys()].flatMap((page) => layoutOf(ink, page).map((run, at) => ({ ...run, page, at })))
}

export const runsInHand = () => (app.reader.ink?.over?.film ?? []).map((run) => ({ ...run, page: app.reader.ink.over.page, at: 'hand' }))

function without(ink, page, job) {
  const strokes = ink.marks.get(page)
  ink.marks.set(page, strokes.filter((stroke) => !isFilm(stroke)))
  try { return job() } finally { ink.marks.set(page, strokes) }
}

function drawFilms() {
  const { redraw, drawOver, invalidate, eraseAt, load } = InkLayer.prototype
  Object.assign(InkLayer.prototype, {
    redraw(page) {
      const picture = this.layers.get(page)
      const runs = picture ? layoutOf(this, page) : []
      if (!runs.length) return redraw.call(this, page)
      const isBaseReady = !!picture.base && !picture.baseDirty
      without(this, page, () => redraw.call(this, page))
      const { base, bctx, ctx, canvas } = picture
      if (base && isBaseReady) return
      if (base) paint(bctx, runs, base.width, base.height)
      paint(ctx, runs, canvas.width, canvas.height)
    },

    drawOver(page, ctx, width, height) {
      const { over } = this
      if (over?.page !== page || !over.film) return drawOver.call(this, page, ctx, width, height)
      paint(ctx, over.film, width, height)
    },

    invalidate(page, strokes = true) {
      if (strokes) version += 1
      invalidate.call(this, page, strokes)
    },

    eraseAt(page, u, v, ...more) {
      const run = under(layoutOf(this, page), u, v)
      const peeled = run ? peel(this, page, run) : 0
      const films = (this.marks.get(page) ?? []).filter(isFilm)
      if (!films.length) return peeled + eraseAt.call(this, page, u, v, ...more)
      this.marks.set(page, this.marks.get(page).filter((stroke) => !isFilm(stroke)))
      const erased = eraseAt.call(this, page, u, v, ...more)
      this.marks.set(page, [...this.marks.get(page), ...films])
      if (erased) this.invalidate(page)
      return peeled + erased
    },

    async load() {
      await load.call(this)
      version += 1
    },
  })
}

export function peel(ink, page, { strokes }) {
  const gone = new Set(strokes)
  ink.did({ type: 'remove', page, strokes })
  ink.marks.set(page, ink.marks.get(page).filter((stroke) => !gone.has(stroke)))
  ink.invalidate(page)
  ink.save(page)
  return strokes.length
}

function loose(tool, from, to, v) {
  const { Wp, Hp } = app.reader.d
  const place = Wp / Hp
  const made = makeStroke(tool)
  const [x0, x1] = from < to ? [from, to] : [to, from]
  const line = [x0, v, (x0 + x1) / 2, v, x1, v].map((value) => Number(value.toFixed(4)))
  return Object.assign(made, { w: Number(widthFor(HIGH_CM / Hp, place).toFixed(5)), pts: line, wf: [1, 1, 1] })
}

function onLine(t, line, cut) {
  if (cut === LONG) return boxes(t, line.a, line.b).filter((box) => box.line === line).map((box) => alongLine(t, box, LONG))
  let first = line.a
  while (first < line.b - 1 && !wordAt(t, first)) first += 1
  const [a, b] = wordAt(t, first) ?? [first, first + 1]
  const [box] = boxes(t, a, Math.min(b, line.b)).filter((box) => box.line === line)
  return box ? [Object.assign(alongLine(t, box, SHORT), { t: textOf(t, line) })] : []
}

function place() {
  const { reader } = app
  const { follow: hand, ink } = reader
  const { page, side, strokes } = hand
  const film = layOut(strokes, side)
  ink.setOver(strokes.length ? { page, film, strokes, wash: film.flatMap(({ films }) => films) } : null)
  version += 1
  app.invalidate()
}

function begin({ page, u, v }) {
  const { reader } = app
  const side = sideOf(page, () => {})
  const { words: t } = side
  const near = t && letterAt(t, u, v)
  const line = near && Math.abs(v - (near.line.y0 + near.line.y1) / 2) < FAR_FROM_LINES * near.line.h ? near.line : null
  const runs = layoutOf(reader.ink, page)
  const { cut } = inkSettings.get(LONG)
  const isOnLine = ({ strokes: [{ tool }], y0, y1 }) => cut === SHORT && tool === SHORT && v >= y0 && v <= y1
  const lying = under(runs, u, v) ?? runs.find(isOnLine)
  reader.follow = { page, side, t: line && t, line, i: near?.i, u, v, lying, strokes: [], isDrawn: false }
  if (!lying) {
    app.clearPeek()
    reader.follow.strokes = line ? onLine(t, line, cut) : [cut === LONG ? loose(LONG, 0.08, 0.92, v) : loose(SHORT, side.isRight ? 0.92 : 0.02, side.isRight ? 0.98 : 0.08, v)]
  }
  place()
}

function drag(u, v) {
  const { reader } = app
  const { follow: hand } = reader
  const { t, line, side } = hand
  const pixel = reader.worldPerPx() / reader.root.scale.x / reader.d.Hp
  const gone = Math.hypot((u - hand.u) * side.place, v - hand.v)
  if (!hand.isDrawn && gone < Math.max(DRAGGED_PX * pixel, line ? DRAGGED_LINES * line.h : 0)) return
  hand.isDrawn = true
  if (!t) {
    hand.strokes = [loose(LONG, hand.u, u, hand.v)]
    return place()
  }
  const to = letterAt(t, u, v, Infinity, hand.last ?? line)
  if (!to) return
  hand.last = to.line
  const words = [hand.i, to.i].map((i) => wordAt(t, i) ?? [i, i + 1])
  hand.strokes = boxes(t, Math.min(words[0][0], words[1][0]), Math.max(words[0][1], words[1][1])).map((box) => alongLine(t, box, LONG))
  place()
}

function finish(isKept) {
  const { reader } = app
  const { follow: hand, ink } = reader
  reader.follow = null
  ink.setOver(null)
  version += 1
  if (!hand || !isKept) return
  if (hand.lying && !hand.isDrawn) return reader.offerStrip(hand)
  app.clearPeek()
  ink.addStrokes(hand.page, hand.strokes)
  hasNew = true
  touch()
}

function takeOver(reader) {
  const [followFrom, followTo, followEnd] = ['followFrom', 'followTo', 'followEnd'].map((name) => reader[name].bind(reader))
  const isOurs = () => isStripTool(reader.tool)
  reader.followFrom = (hit) => {
    if (!isOurs()) {
      const isTaken = followFrom(hit)
      if (isTaken) app.clearPeek()
      return isTaken
    }
    begin(hit)
    return true
  }
  const setTool = reader.setTool.bind(reader)
  reader.setTool = (tool) => {
    app.clearPeek()
    setTool(tool)
    if (!hasNew || isOurs()) return
    hasNew = false
    if (!reader.tool) reader.showEdge?.()
  }
  reader.followTo = (u, v, page = reader.follow?.page) => {
    if (!reader.follow?.side) return followTo(u, v, page)
    if (page === reader.follow.page) drag(u, v)
  }
  reader.followEnd = (isKept = true) => (reader.follow?.side ? finish(isKept) : followEnd(isKept))
}

const CUTS = {
  [SHORT]: ['Short', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M4 4.5h11.5v15H4z"/><rect x="13" y="9.6" width="8" height="4.8" rx="0.8" fill="currentColor" stroke="none"/></svg>'],
  [LONG]: ['Long', '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M4 4.5h11.5v15H4z"/><rect x="6.4" y="9.6" width="14.6" height="4.8" rx="0.8" fill="currentColor" stroke="none"/></svg>'],
}

function preview() {
  const canvas = document.getElementById('ip-preview')
  const scale = Math.min(2, window.devicePixelRatio || 1)
  const [wide, high] = [canvas.width, canvas.height] = [Math.round((canvas.clientWidth || 300) * scale), Math.round((canvas.clientHeight || 72) * scale)]
  const pen = canvas.getContext('2d')
  const { rgb, a, ui } = inkOf()
  const { cut } = inkSettings.get(LONG)
  const [edge, step, left] = [PREVIEW.page * wide, high / PREVIEW.tall, PREVIEW.left * wide]
  pen.fillStyle = '#d8dade'
  pen.fillRect(0, 0, wide, high)
  pen.fillStyle = '#f4f1ea'
  pen.fillRect(0, 0, edge, high)
  const lines = ['It was the hour when the lamps are lit,', 'and nobody in the long room looked up', 'until the last page had been turned.']
  const type = (size) => { pen.font = `${size.toFixed(1)}px "Folio Serif", Georgia, serif` }
  type(0.56 * step)
  type(0.56 * step * Math.min(1, (edge - 2.4 * left) / Math.max(...lines.map((words) => pen.measureText(words).width))))
  pen.textBaseline = 'middle'
  pen.fillStyle = 'rgba(38,34,30,0.86)'
  lines.forEach((words, k) => pen.fillText(words, left, high / 2 + (k - 1) * step))
  const [y, tall] = [high / 2 - 0.46 * step, 0.92 * step]
  const from = cut === LONG ? left - 0.3 * step : edge - left
  pen.globalCompositeOperation = 'multiply'
  pen.fillStyle = `rgba(${rgb},${a})`
  pen.fillRect(from, y, edge - from, tall)
  pen.globalCompositeOperation = 'source-over'
  pen.fillStyle = ui
  pen.shadowColor = 'rgba(20,22,30,0.28)'
  pen.shadowBlur = 5 * scale
  pen.shadowOffsetY = 1.5 * scale
  pen.fillRect(edge, y, 0.1 * wide, tall)
}

function buildPop() {
  const { color, cut } = inkSettings.get(LONG)
  const pop = document.getElementById('ink-pop')
  pop.setAttribute('aria-label', 'Sticky strips')
  pop.innerHTML = `<canvas id="ip-preview" aria-hidden="true"></canvas>
<div class="inks" role="radiogroup" aria-label="Colour">${MARKER_COLORS.map(({ id, name, ui }) => `<button type="button" class="dot" role="radio" data-color="${id}" aria-checked="${id === color}" aria-label="${name}" title="${name}" style="background:${ui}"></button>`).join('')}</div>
<div class="seg" role="radiogroup" aria-label="Length">${Object.entries(CUTS).map(([key, [name, icon]]) => `<button type="button" role="radio" data-ours data-cut="${key}" aria-checked="${key === cut}">${icon}<span>${name}</span></button>`).join('')}</div>`
  preview()
  app.ui.placePop()
}

function serve(ui) {
  const [build, draw, name] = ['buildInkPop', 'drawInkPreview', 'inkName'].map((part) => ui[part].bind(ui))
  ui.buildInkPop = () => (isStripTool(ui.inkTool) ? buildPop() : build())
  ui.drawInkPreview = () => (isStripTool(ui.inkTool) ? preview() : draw())
  ui.inkName = (tool) => (isStripTool(tool) ? `Sticky strips, ${inkOf().name.toLowerCase()}` : name(tool))
  document.getElementById('ink-pop').addEventListener('click', ({ target }) => {
    const cut = target.closest('[data-cut]')?.dataset.cut
    if (!cut) return
    inkSettings.set(LONG, 'cut', cut)
    buildPop()
  })
}

export function connect(folio) {
  app = folio
  drawFilms()
  takeOver(app.reader)
  serve(app.ui)
}

export const nameOf = ({ words }) => shorten(words)
