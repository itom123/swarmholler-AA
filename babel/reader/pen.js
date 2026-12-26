import { InkLayer } from '../js/ink.js'
import { apart, between, resampled, settled, Steady, thinned } from './curves.js'
import { drawn, pulled, shapeIn } from './shapes.js'

const HOLD_MS = 480
const STILL = 0.006
const MORPH_MS = 150
const FRAME_MS = 2
const [QUICKEST, SLOWEST] = [0.001, 0.04]

const calm = matchMedia('(prefers-reduced-motion: reduce)')
const { begin, extend, end, cancel, predict, redoOrUndo } = InkLayer.prototype
const four = (value) => Math.round(value * 10000) / 10000
const middleOf = (list) => list.toSorted((a, b) => a - b)[list.length >> 1]

const inPage = (layer, points) => points.flatMap(([x, y]) => [four(x), four(y * layer.aspect)])

function redraw(layer, page) {
  const picture = layer.layers.get(page)
  if (!picture) return
  picture.dirty = picture.full = true
  layer.onDirty?.(page)
}

function along(list, count) {
  return Array.from({ length: count }, (_, k) => {
    const at = (k / Math.max(1, count - 1)) * (list.length - 1)
    const from = Math.floor(at)
    return Math.round((list[from] + ((list[from + 1] ?? list[from]) - list[from]) * (at - from)) * 100) / 100
  })
}

const flowing = (layer, stroke, points) => ({ ...stroke, pts: inPage(layer, points), wf: along(stroke.wf, points.length), ...(stroke.gf && { gf: along(stroke.gf, points.length) }) })

function even(layer, stroke, points) {
  const same = (list) => Array(points.length).fill(middleOf(list))
  return { ...stroke, pts: inPage(layer, points), wf: same(stroke.wf), ...(stroke.gf && { gf: same(stroke.gf) }) }
}

function show(layer, live, points) {
  live.stroke = even(layer, live.hand, points)
  live.pred = live.predRect = null
  redraw(layer, live.page)
}

function morph(layer, live) {
  const to = drawn(live.shape, live.path)
  const from = resampled(live.path, to.length)
  const began = performance.now()
  const step = () => {
    if (layer.live !== live || live.isPulled) return
    const share = calm.matches ? 1 : Math.min(1, (performance.now() - began) / MORPH_MS)
    const eased = 1 - (1 - share) ** 3
    show(layer, live, to.map((point, k) => between(from[k], point, eased)))
    if (share < 1) requestAnimationFrame(step)
  }
  step()
}

function rest(layer) {
  const { live } = layer
  if (!live?.path || live.shape) return
  const path = thinned(live.path.slice(0, live.restsFrom + 1))
  const shape = shapeIn(path, true)
  if (!shape) return
  Object.assign(live, { shape, path, hand: live.stroke, grip: live.raw })
  navigator.vibrate?.(10)
  morph(layer, live)
}

function arm(layer, live) {
  clearTimeout(live.timer)
  live.anchor = live.raw
  live.restsFrom = live.path.length - 1
  live.timer = setTimeout(rest, HOLD_MS, layer)
}

function secondsSince(live) {
  const now = performance.now()
  if (now - live.tick > FRAME_MS) {
    live.pace = (now - live.tick) / 1000 / live.count
    live.tick = now
    live.count = 0
  }
  live.count += 1
  return Math.min(SLOWEST, Math.max(QUICKEST, live.pace))
}

function finish(layer, live) {
  if (live.shape) return { stroke: live.stroke, hand: flowing(layer, live.hand, settled(live.path, live.strength)) }
  const path = thinned(live.path)
  if (path.length < 5) return null
  const smooth = settled(path, live.strength)
  const shape = live.strength && shapeIn(path, false)
  if (shape) return { stroke: even(layer, live.stroke, drawn(shape, path)), hand: flowing(layer, live.stroke, smooth) }
  return smooth === path ? null : { stroke: flowing(layer, live.stroke, smooth) }
}

export function steadyThePen() {
  Object.assign(InkLayer.prototype, {
    begin(page, tool, u, v, ...how) {
      clearTimeout(this.live?.timer)
      begin.call(this, page, tool, u, v, ...how)
      const { live } = this
      const first = [u, v / this.aspect]
      Object.assign(live, { strength: live.k, k: 0, raw: first, path: [first], steady: new Steady(first, live.k), tick: performance.now(), count: 1, pace: 1 / 120 })
      arm(this, live)
    },

    extend(u, v, ...how) {
      const { live } = this
      if (!live) return
      live.raw = [u, v / this.aspect]
      if (live.shape) {
        const shape = pulled(live.shape, live.grip, live.raw)
        if (shape === live.shape && !live.isPulled) return
        live.isPulled = true
        return void show(this, live, drawn(shape, live.path))
      }
      live.path.push(live.raw)
      if (apart(live.anchor, live.raw) > STILL) arm(this, live)
      const [x, y] = live.steady.next(live.raw, secondsSince(live))
      extend.call(this, x, y * this.aspect, ...how)
      Object.assign(live, { ru: u, rv: v })
    },

    predict(points) {
      const { live } = this
      if (!live || live.shape) return
      const [x, y] = live.steady.at
      const shift = [x - live.raw[0], (y - live.raw[1]) * this.aspect]
      predict.call(this, points.map((value, k) => value + shift[k % 2]))
    },

    end() {
      const { live } = this
      if (!live) return
      clearTimeout(live.timer)
      if (live.shape && !live.isPulled) show(this, live, drawn(live.shape, live.path))
      const done = finish(this, live)
      if (done) {
        const [u, v] = done.stroke.pts.slice(-2)
        Object.assign(live, { stroke: done.stroke, ru: u, rv: v })
      }
      end.call(this)
      if (done?.hand) this.undoStack.at(-1).hand = done.hand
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
