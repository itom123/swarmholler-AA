import { drawStroke, InkLayer, inkSettings, pointFactors, TOOL_KIND } from '../js/ink.js'
import { apart, between, lengthOf, resampled, thinned, Trail } from './curves.js'
import { Fair, settled } from './fair.js'
import { drawn, pulled, ruled, shapeIn } from './shapes.js'

const FEEL = { pen: [0.008, 0.02], touch: [0.02, 0.045], mouse: [0.04, 0.06] }
const USUAL = { pen: 0.343, pencil: 0.293 }
const [SLOW_FORCE, QUICK_FORCE, PACE] = [1.32, 0.72, 0.5]
const [TIP, TAPER, DOT] = [0.62, 0.008, 0.004]
const CALM_PACE = 0.12
const APART = 0.0012
const [HOLD_MS, HEARD_MS] = [420, 60]
const STILL = 0.006
const EASE_MS = 150
const MOST_EASED = 900
const KNOWN = 12
const UPRIGHT = Math.PI / 2

const calm = matchMedia('(prefers-reduced-motion: reduce)')
const { begin, end, cancel, invalidate, redraw, redrawRect, liveForDrawing, setOver, drawOver, redoOrUndo } = InkLayer.prototype
const pictures = CanvasRenderingContext2D.prototype
const { closePath } = pictures
const five = (value) => Math.round(value * 100000) / 100000
const two = (value) => Math.round(value * 100) / 100
const middleOf = (list) => list.toSorted((a, b) => a - b)[list.length >> 1]
const nowhere = () => ({ next: 0, count: 0, along: 0, pace: 0, last: null })

const inPage = (layer, points) => points.flatMap(([x, y]) => [five(x), five(y * layer.aspect)])
const taper = (far) => TIP + (1 - TIP) * Math.min(1, far / TAPER)
const tapered = (live, width, far) => (live.isFelt || !live.usual ? width : width * (1 - (1 - taper(far)) * live.sens))

function withoutClosing(job) {
  pictures.closePath = () => {}
  try { return job() } finally { pictures.closePath = closePath }
}

const sameOver = (one, other) => one.page === other.page && !one.wash && !other.wash && !!one.strokes && one.strokes.length === other.strokes?.length
  && one.strokes.every(({ pts }, k) => pts.every((value, i) => value === other.strokes[k].pts[i]))

function join(a, b) {
  if (!a || !b) return a || b
  return { x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1) }
}

function boxOf({ pts, wf, w }, { width, height }) {
  const pad = w * width * Math.max(1, ...wf) + 4
  const [xs, ys] = [0, 1].map((side) => pts.filter((_, k) => k % 2 === side))
  return { x0: Math.min(...xs) * width - pad, y0: Math.min(...ys) * height - pad, x1: Math.max(...xs) * width + pad, y1: Math.max(...ys) * height + pad }
}

function touch(layer, page, box) {
  const picture = layer.layers.get(page)
  if (!picture) return
  picture.rect = join(picture.rect, box)
  picture.dirty = true
  layer.onDirty?.(page)
}

export function lastPart(stroke, box, { width, height }) {
  const { pts, wf, gf } = stroke
  const pad = stroke.w * width * Math.max(1, ...wf) + 4
  const isNear = (k) => [[box.x0, box.x1, width], [box.y0, box.y1, height]].every(([from, to, size], side) => {
    const [a, b] = [pts[2 * k + side] * size, (pts[2 * k + 2 + side] ?? pts[2 * k + side]) * size]
    return Math.max(a, b) + pad >= from && Math.min(a, b) - pad <= to
  })
  let first = 0
  while (first < pts.length / 2 - 1 && !isNear(first)) first += 1
  const from = Math.max(0, first - 3)
  return from ? { ...stroke, pts: pts.slice(2 * from), wf: wf.slice(from), ...(gf && { gf: gf.slice(from) }) } : stroke
}

const laid = (layer, { pts, wf, gf }) => wf.map((width, k) => [pts[2 * k], pts[2 * k + 1] / layer.aspect, width, gf ? gf[k] : 1])

function strokeOf(layer, stroke, points, widths) {
  return { ...stroke, pts: inPage(layer, points), wf: widths.map(([, , width]) => two(width)), ...(stroke.gf && { gf: widths.map(([, , , cover]) => two(cover)) }) }
}

function flowing(layer, live, points) {
  const widths = resampled(laid(layer, live.stroke), points.length)
  const all = lengthOf(points)
  let far = 0
  return strokeOf(layer, live.stroke, points, widths.map((point, k) => {
    far += k ? apart(points[k - 1], points[k]) : 0
    return [0, 0, all < DOT ? 1 : tapered(live, point[2], all - far), point[3]]
  }))
}

function even(layer, live, stroke, points) {
  const usual = (list) => (live.isFelt ? middleOf(list) : 1)
  return strokeOf(layer, stroke, points, Array(points.length).fill([0, 0, usual(stroke.wf), stroke.gf ? middleOf(stroke.gf) : 1]))
}

function show(layer, live, points) {
  layer.touchLive(0)
  live.stroke = even(layer, live, live.hand ?? live.stroke, points)
  live.pred = null
  layer.touchLive(0)
}

function eased(job, isOver) {
  const began = performance.now()
  const step = () => {
    if (isOver()) return
    const share = calm.matches ? 1 : Math.min(1, (performance.now() - began) / EASE_MS)
    job(1 - (1 - share) ** 3, share === 1)
    if (share < 1) requestAnimationFrame(step)
  }
  step()
}

function morph(layer, live) {
  const to = drawn(live.shape, live.path)
  const from = resampled(live.path, to.length)
  eased((share) => show(layer, live, to.map((point, k) => between(from[k], point, share))), () => layer.live !== live || live.isPulled)
}

function settle(layer, page, under, from, to) {
  const picture = layer.layers.get(page)
  const box = join(boxOf(from, picture.canvas), boxOf(to, picture.canvas))
  const goal = laid(layer, to)
  const start = resampled(laid(layer, from), goal.length)
  const easing = (layer.easing = { page, box, under, stroke: from })
  touch(layer, page, box)
  eased((share, isLast) => {
    const points = goal.map((point, k) => between(start[k], point, share))
    easing.stroke = strokeOf(layer, to, points, points)
    if (isLast) layer.easing = null
    touch(layer, page, box)
  }, () => layer.easing !== easing)
}

function pictureUnder(layer, page, box) {
  const { base, baseDirty } = layer.layers.get(page)
  if (!base || baseDirty) return null
  const [x, y] = [Math.max(0, Math.floor(box.x0)), Math.max(0, Math.floor(box.y0))]
  const picture = document.createElement('canvas')
  picture.width = Math.max(1, Math.min(base.width, Math.ceil(box.x1)) - x)
  picture.height = Math.max(1, Math.min(base.height, Math.ceil(box.y1)) - y)
  picture.getContext('2d', { willReadFrequently: true }).drawImage(base, -x, -y)
  return { picture, x, y }
}

function findShape(live) {
  if (!live?.trail || live.shape || live.ruler) return false
  const path = pathOf(live.trail.raw.slice(0, live.restsFrom + 1))
  const shape = shapeIn(path, true)
  if (shape) Object.assign(live, { shape, path, hand: live.stroke, grip: live.raw })
  return !!shape
}

function rest(layer) {
  const { live } = layer
  if (!findShape(live)) return
  navigator.vibrate?.(10)
  morph(layer, live)
}

function arm(layer, live, at) {
  clearTimeout(live.timer)
  live.anchor = live.raw
  live.restsSince = at
  live.restsFrom = live.trail.raw.length
  live.timer = setTimeout(() => { live.timer = setTimeout(rest, HEARD_MS, layer) }, HOLD_MS)
}

const pathOf = (points) => thinned(points.map(([x, y]) => [x, y]))

function feelTheForce(live) {
  const { raw } = live.trail
  if (!live.isFelt || live.isKnown || raw.length < KNOWN) return
  live.isKnown = true
  live.isFelt = raw.some((point) => point[2] !== raw[0][2])
  if (!live.isFelt) live.sure = nowhere()
}

function factorsAt(live, [, , force, lean], pace, along) {
  if (live.isFelt) return pointFactors(live.stroke.tool, Math.max(0.02, force), live.sens, lean)
  const made = live.usual && live.usual * (QUICK_FORCE + (SLOW_FORCE - QUICK_FORCE) / (1 + (pace / PACE) ** 1.5))
  const { wf, gf } = pointFactors(live.stroke.tool, made ?? null, live.sens)
  return { wf: tapered(live, wf, along), gf }
}

function finish(layer, live) {
  if (live.ruler) return { stroke: live.stroke }
  if (live.shape) return { stroke: live.stroke, hand: flowing(layer, { ...live, stroke: live.hand }, settled(live.path, live.strength, live.by)) }
  const path = pathOf(live.trail.follow())
  if (path.length < 5) return { stroke: flowing(layer, live, laid(layer, live.stroke)) }
  const smooth = settled(path, live.strength, live.by)
  const shape = live.strength && shapeIn(path, false)
  const hand = flowing(layer, live, smooth)
  return shape ? { stroke: even(layer, live, live.stroke, drawn(shape, path)), hand } : { stroke: hand }
}

export function steadyThePen() {
  Object.assign(InkLayer.prototype, {
    keepBase(picture) {
      if (picture.base) return
      picture.base = document.createElement('canvas')
      picture.base.width = picture.canvas.width
      picture.base.height = picture.canvas.height
      picture.bctx = picture.base.getContext('2d', { willReadFrequently: true })
      picture.baseDirty = true
    },

    redraw(page) { withoutClosing(() => redraw.call(this, page)) },

    redrawRect(page, picture, { x, y, w, h }) {
      this.within = [{ x0: x, y0: y, x1: x + w, y1: y + h }, picture.canvas]
      try { withoutClosing(() => redrawRect.call(this, page, picture, { x, y, w, h })) } finally { this.within = null }
    },

    liveForDrawing() {
      const stroke = liveForDrawing.call(this)
      return this.within ? lastPart(stroke, ...this.within) : stroke
    },

    setOver(over, as = 'over') {
      if (!over || !this[as] || !sameOver(over, this[as])) setOver.call(this, over, as)
    },

    drawOver(page, ctx, width, height) {
      if (this.easing?.page === page) {
        const { under: { picture, x, y }, stroke } = this.easing
        ctx.clearRect(x, y, picture.width, picture.height)
        ctx.drawImage(picture, x, y)
        drawStroke(ctx, stroke, width, height)
      }
      drawOver.call(this, page, ctx, width, height)
    },

    invalidate(page, strokes = true) {
      if (strokes && this.easing?.page === page) this.easing = null
      invalidate.call(this, page, strokes)
    },

    begin(page, tool, u, v, force = null, lean = null) {
      clearTimeout(this.live?.timer)
      const { easing } = this
      this.easing = null
      if (easing) touch(this, easing.page, easing.box)
      begin.call(this, page, tool, u, v, force, lean)
      const { live } = this
      const first = [u, v / this.aspect, force ?? 0, lean ?? UPRIGHT]
      const [strength, at] = [live.k, this.clock ?? performance.now() / 1000]
      const [quick, slow] = (FEEL[this.by] ?? FEEL.touch).map((seconds) => strength && seconds * (0.4 + 2 * strength))
      Object.assign(live, { strength, k: 0, by: this.by, raw: first, trail: new Trail(first, at, { quick, slow }), fair: new Fair(strength, this.by), sure: nowhere(), isFelt: force !== null, usual: USUAL[TOOL_KIND[tool]], sens: inkSettings.get(tool).pressure ?? 0 })
      arm(this, live, at)
    },

    extend(u, v, force = null, lean = null, at = performance.now() / 1000) {
      const { live } = this
      if (!live) return
      Object.assign(live, { ru: u, rv: v, raw: [u, v / this.aspect, force ?? 0, lean ?? UPRIGHT] })
      if (live.shape) {
        const shape = pulled(live.shape, live.grip, live.raw)
        if (shape === live.shape && !live.isPulled) return
        live.isPulled = true
        return void show(this, live, drawn(shape, live.path))
      }
      live.trail.add(live.raw, at)
      if (apart(live.anchor, live.raw) > STILL) arm(this, live, at)
    },

    follow(isRuled = false) {
      const { live } = this
      if (!live || live.shape) return
      if (isRuled) {
        live.hand ??= live.stroke
        live.ruler = ruled(live.trail.raw[0], live.trail.tip)
        return void show(this, live, drawn(live.ruler))
      }
      if (live.ruler) {
        this.touchLive(0)
        Object.assign(live, { ruler: null, stroke: live.hand, hand: null, sure: nowhere() })
      }
      feelTheForce(live)
      const { stroke, trail, fair } = live
      const from = 2 * live.sure.count - 4
      this.touchLive(from)
      const line = fair.follow(trail.follow(), trail.sure)
      let { next, count, along, pace, last } = live.sure
      stroke.pts.length = 2 * count
      for (const list of [stroke.wf, stroke.gf]) if (list) list.length = count
      for (let k = next; k < line.length; k += 1) {
        const point = line[k]
        const far = last ? apart(last, point) : 0
        pace += (point[4] - pace) * CALM_PACE
        if (last && (!far || (far < APART && k < line.length - 1))) continue
        along += far
        last = point
        const { wf, gf } = factorsAt(live, point, pace, along)
        stroke.pts.push(five(point[0]), five(point[1] * this.aspect))
        stroke.wf.push(two(wf))
        stroke.gf?.push(two(gf))
        if (k < fair.sure) live.sure = { next: k + 1, count: stroke.wf.length, along, pace, last }
      }
      live.pred = inPage(this, trail.ahead())
      this.touchLive(from)
    },

    end() {
      const { live } = this
      if (!live) return
      clearTimeout(live.timer)
      if (live.shape && !live.isPulled) show(this, live, drawn(live.shape, live.path))
      this.follow(!!live.ruler)
      live.pred = null
      this.touchLive(0)
      const { page, stroke: shown } = live
      const isHeld = 1000 * (this.clock - live.restsSince) >= HOLD_MS + HEARD_MS
      if (isHeld && findShape(live)) live.stroke = even(this, live, live.hand, drawn(live.shape, live.path))
      const done = finish(this, live)
      const picture = this.layers.get(page)
      const box = picture && join(boxOf(shown, picture.canvas), boxOf(done.stroke, picture.canvas))
      const isEased = picture && !calm.matches && done.stroke !== shown && shown.wf.length < MOST_EASED
      const under = isEased && pictureUnder(this, page, box)
      const [u, v] = done.stroke.pts.slice(-2)
      Object.assign(live, { stroke: done.stroke, ru: u, rv: v })
      const wasFull = picture?.full
      withoutClosing(() => end.call(this))
      if (done.hand) this.undoStack.at(-1).hand = done.hand
      if (!picture?.base || picture.baseDirty || wasFull) return
      picture.full = false
      touch(this, page, box)
      if (under) settle(this, page, under, shown, done.stroke)
    },

    cancel() {
      clearTimeout(this.live?.timer)
      cancel.call(this)
    },

    redoOrUndo(from, to, take) {
      const op = from.at(-1)
      const swap = (was, now) => {
        this.marks.set(op.page, (this.marks.get(op.page) ?? []).map((stroke) => (stroke === was ? now : stroke)))
        this.invalidate(op.page)
        this.save(op.page)
        return op.page
      }
      if (op?.hand && take === 'add') {
        from[from.length - 1] = { type: 'add', page: op.page, strokes: [op.hand] }
        to.push({ type: 'shape', page: op.page, shaped: op })
        return swap(op.strokes[0], op.hand)
      }
      if (op?.shaped) {
        from.pop()
        to[to.length - 1] = op.shaped
        return swap(op.shaped.hand, op.shaped.strokes[0])
      }
      return redoOrUndo.call(this, from, to, take)
    },
  })
}
