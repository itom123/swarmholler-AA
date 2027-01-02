import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const INK = `
  export const TOOL_KIND = { pen: 'pen', pencil: 'pencil', yellow: 'marker', strip: 'marker' }
  export const MARKER_COLORS = [{ ui: '#f4e400' }, { ui: '#ff5fa8' }, { ui: '#5fd35a' }]
  export const RANGES = { pen: { size: [0.4, 3.5] }, pencil: { size: [0.5, 3] }, marker: { size: [0.5, 1.8], opacity: [0.4, 1.25] }, eraser: { size: [0.5, 3] } }
  export const inkSettings = {
    get: (tool) => ({ pressure: made.pressure, size: made.size ?? 1, opacity: 1, tip: made.tip ?? 'chisel', tool }),
    penColor: () => ({ rgb: [30, 28, 52] }),
    pencilColor: () => ({ rgb: null }),
    pencilGrade: () => ({ id: 'HB', rgb: [48, 48, 52] }),
    markerColor: () => ({ ui: '#f4e400' }),
    onChange() {},
  }
  export const makeStroke = (tool) => (tool === 'yellow' || tool === 'strip' ? { w: 0.02, c: [255, 240, 130], tip: 'chisel' } : { w: 0.0024, c: [30, 28, 52], tip: 'round' })
  export const pointFactors = (tool, force, sens) => ({ wf: force === null ? 1 : 1 + (0.15 + 2 * force ** 0.8 - 1) * sens, gf: tool === 'pencil' ? 0.7 : null })
  export const drawStroke = (ctx, stroke) => { ctx.drawn = stroke }
  export class InkLayer {
    aspect = 0.75
    marks = new Map()
    layers = new Map()
    undoStack = []
    redoStack = []
    saved = 0
    begin(page, tool, u, v, force) { this.live = { page, stroke: { tool, w: 0.002, pts: [u, v], wf: [1] }, k: made.steadiness, sens: force === null ? 0 : 1, ru: u, rv: v } }
    touchLive() {}
    liveForDrawing() { return this.live.stroke }
    redrawRect() {}
    setOver(over, as) { this[as] = over }
    drawOver() {}
    texture() {}
    end() {
      const { page, stroke, ru, rv } = this.live
      if (Math.hypot(ru - stroke.pts.at(-2), rv - stroke.pts.at(-1)) > 0.0006) { stroke.pts.push(ru, rv); stroke.wf.push(1) }
      this.live = null
      this.marks.set(page, [...this.marks.get(page) ?? [], stroke])
      this.undoStack.push({ type: 'add', page, strokes: [stroke] })
      this.redoStack.length = 0
    }
    cancel() { this.live = null }
    undo() { return this.redoOrUndo(this.undoStack, this.redoStack, 'add') }
    redo() { return this.redoOrUndo(this.redoStack, this.undoStack, 'remove') }
    redoOrUndo(from, to, take) {
      const op = from.pop()
      if (!op) return null
      to.push(op)
      const list = this.marks.get(op.page) ?? []
      this.marks.set(op.page, op.type === take ? list.filter((stroke) => !op.strokes.includes(stroke)) : [...list, ...op.strokes])
      return op.page
    }
    invalidate() {}
    save() { this.saved += 1 }
  }`
const made = (globalThis.made = { steadiness: 0.3, pressure: 0.75 })
registerHooks({
  resolve: (specifier, context, next) => (specifier === '../js/ink.js' ? { url: 'fake:ink', shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url === 'fake:ink' ? { format: 'module', source: INK, shortCircuit: true } : next(url, context)),
})
globalThis.matchMedia = () => ({ matches: true })
globalThis.CanvasRenderingContext2D = class { closePath() {} }

const { apart, lengthOf, resampled, sizeOf, thinned, TICK, Trail } = await import('./babel/reader/curves.js')
const { Fair, settled } = await import('./babel/reader/fair.js')
const { drawn, pulled, ruled, shapeIn } = await import('./babel/reader/shapes.js')
const { lastPart, steadyThePen } = await import('./babel/reader/pen.js')
const { between, isSecond, pictureOf, samplesOf } = await import('./babel/reader/nib.js')
const { keepOurTray, lookOf, standing } = await import('./babel/reader/tools.js')
const { BEFORE, cellOf, REACH } = await import('./babel/reader/hand.js')
const { InkLayer } = await import('../js/ink.js')
steadyThePen()

function chance(seed) {
  let state = seed
  return () => { state = (state * 48271) % 2147483647; return state / 2147483647 }
}

function byHand(path, random, { shaky = 0.05, count = 90 } = {}) {
  const points = Array.from({ length: count }, (_, k) => path(k / (count - 1)))
  const size = (shaky * sizeOf(points)) / 2.8
  const waves = Array.from({ length: 4 }, (_, k) => [size / (k + 1), k + 1 + random(), 7 * random(), 7 * random()])
  return points.map((point, k) => point.map((value, axis) => value + waves.reduce((sum, wave) => sum + wave[0] * Math.sin(2 * Math.PI * wave[1] * (k / count) + wave[2 + axis]), 0) / 2 + (random() - 0.5) * 0.0012))
}
const oval = (wide, high, { tilt = 0, from = 1, turns = 1.02 } = {}) => (t) => {
  const at = from + turns * 2 * Math.PI * t
  const [x, y] = [wide * Math.cos(at), high * Math.sin(at)]
  return [0.5 + x * Math.cos(tilt) - y * Math.sin(tilt), 0.6 + x * Math.sin(tilt) + y * Math.cos(tilt)]
}
const through = (...corners) => (t) => {
  const at = Math.min(corners.length - 1.000001, t * (corners.length - 1))
  const [a, b] = corners.slice(Math.floor(at))
  return a.map((value, axis) => value + (b[axis] - value) * (at % 1))
}
const box = through([0.2, 0.2], [0.42, 0.2], [0.42, 0.33], [0.2, 0.33], [0.2, 0.2])
const triangle = through([0.3, 0.2], [0.45, 0.42], [0.16, 0.4], [0.3, 0.2])
const near = (value, wanted, within, about) => assert.ok(Math.abs(value - wanted) <= within, `${about}: ${value}, not ${wanted}`)
const [PEN, MOUSE] = [{ quick: 0.008, slow: 0.02 }, { quick: 0.04, slow: 0.06 }]
const SEEDS = Array.from({ length: 40 }, (_, k) => 11 + 7 * k)
const shareOf = (path, isHeld, kind, how) => SEEDS.filter((seed) => shapeIn(thinned(byHand(path, chance(seed), how)), isHeld)?.kind === kind).length / SEEDS.length

test('a shape that is held is known, also if it is drawn badly', () => {
  for (const [name, path, kind] of [['circle', oval(0.08, 0.08), 'ellipse'], ['oval', oval(0.12, 0.06, { tilt: 0.4 }), 'ellipse'], ['oval round a word', oval(0.09, 0.02), 'ellipse'], ['box', box, 'polygon'], ['triangle', triangle, 'polygon'], ['line', through([0.1, 0.3], [0.6, 0.36]), 'line']]) {
    for (const shaky of [0.03, 0.08]) assert.ok(shareOf(path, true, kind, { shaky }) >= 0.9, `${name}, ${shaky}`)
  }
})

test('without holding, only a clear oval and an almost straight line are made even', () => {
  assert.ok(shareOf(oval(0.08, 0.08), false, 'ellipse') >= 0.95)
  assert.ok(shareOf(oval(0.09, 0.022), false, 'ellipse') >= 0.9)
  assert.ok(shareOf(through([0.1, 0.3], [0.6, 0.3]), false, 'line', { shaky: 0.01 }) >= 0.95)
  for (const path of [box, triangle]) for (const kind of ['ellipse', 'polygon', 'line']) assert.equal(shareOf(path, false, kind), 0)
})

test('writing and open curves are never taken for a shape', () => {
  const others = {
    'the letter o': oval(0.012, 0.015), 'the letter C': oval(0.06, 0.08, { turns: 0.72 }), 'the letter S': (t) => [0.4 + 0.05 * Math.sin(2 * Math.PI * t), 0.3 + 0.2 * t],
    'a bracket': (t) => [0.4 - 0.02 * Math.sin(Math.PI * t), 0.3 + 0.2 * t], 'a wavy line': (t) => [0.2 + 0.4 * t, 0.4 + 0.012 * Math.sin(8 * Math.PI * t)],
    'an eight': (t) => [0.4 + 0.05 * Math.sin(4 * Math.PI * t), 0.4 + 0.09 * Math.sin(2 * Math.PI * t)], 'a tick': through([0.3, 0.3], [0.33, 0.35], [0.42, 0.2]),
    'a circle drawn twice': oval(0.08, 0.08, { turns: 2 }), 'a cloud': (t) => { const r = 0.08 + 0.016 * Math.abs(Math.sin(6 * Math.PI * t)); return [0.5 + 1.5 * r * Math.cos(2 * Math.PI * t), 0.5 + r * Math.sin(2 * Math.PI * t)] },
  }
  for (const [name, path] of Object.entries(others)) {
    const found = SEEDS.filter((seed) => shapeIn(thinned(byHand(path, chance(seed), { shaky: 0.02 })), false)).length
    assert.ok(found <= 1, `${name}: ${found}`)
  }
  assert.equal(shapeIn([[0.1, 0.1], [0.1, 0.1]], true), null)
})

const waving = (bends, high, wide = 0.45) => (t) => [0.2 + wide * t, 0.5 + high * Math.sin(Math.PI * bends * t)]

test('a wave that is held becomes even, and follows the pen', () => {
  for (const [bends, high] of [[6, 0.022], [12, 0.014], [20, 0.01]]) assert.ok(shareOf(waving(bends, high), true, 'wave', { shaky: 0.008, count: 400 }) > 0.9, `${bends} bends`)
  assert.equal(shareOf(waving(12, 0.014), false, 'wave', { shaky: 0.008, count: 400 }), 0)
  const made = shapeIn(thinned(byHand(waving(12, 0.014), chance(5), { shaky: 0.008, count: 400 })), true)
  const even = drawn(made, [[0.2, 0.5]])
  near(made.step, 0.45 / 12, 0.002, 'from crest to hollow')
  near(Math.abs(made.high), 0.014, 0.002, 'height')
  assert.ok(Math.max(...even.map(([x, y]) => Math.abs(y - waving(12, 0.014)((x - 0.2) / 0.45)[1]))) < 0.008)
  const longer = pulled(made, [0.65, 0.5], [0.8, 0.5])
  near(longer.long, 0.6, 0.003, 'length')
  assert.deepEqual([longer.step, longer.high], [made.step, made.high])
})

test('a shaky line and writing are not waves', () => {
  assert.equal(shareOf((t) => [0.2 + 0.5 * t, 0.4], true, 'wave'), 0)
  assert.equal(shareOf((t) => [0.3 + 0.12 * t + 0.006 * Math.sin(50 * t + 1), 0.4 + 0.009 * Math.sin(50 * t)], false, 'wave', { shaky: 0.01, count: 300 }), 0)
})

test('a wave by hand keeps its height and loses its kinks, while it is drawn and after', () => {
  const bendsOf = (points) => resampled(points, 160).flatMap((point, k, all) => (k > 1 ? [Math.atan2(point[1] - all[k - 1][1], point[0] - all[k - 1][0]) - Math.atan2(all[k - 1][1] - all[k - 2][1], all[k - 1][0] - all[k - 2][0])] : []))
  const kinks = (points) => { const bends = bendsOf(points); return Math.sqrt(bends.slice(1).reduce((sum, bend, k) => sum + (bend - bends[k]) ** 2, 0) / bends.length) }
  const tall = (points) => { const ys = points.map(([, y]) => y); return Math.max(...ys) - Math.min(...ys) }
  const pure = Array.from({ length: 400 }, (_, k) => waving(12, 0.014)(k / 399))
  for (const [by, feel, hertz] of [['mouse', MOUSE, 125], ['pen', PEN, 240]]) {
    for (const seed of SEEDS.slice(0, 8)) {
      const random = chance(seed)
      const shakes = [3, 5, 8].map((rate) => [rate * (0.8 + 0.4 * random()), 7 * random(), 7 * random()])
      const size = by === 'mouse' ? 0.0013 : 0.0005
      const at = (k) => waving(12, 0.014)(k / (4 * hertz)).map((value, axis) => value + shakes.reduce((sum, [rate, ...turns]) => sum + size * Math.sin((2 * Math.PI * rate * k) / hertz + turns[axis]), 0))
      const trail = new Trail(at(0), 0, feel)
      const fair = new Fair(0.3, by)
      let line = []
      for (let k = 1; k <= 4 * hertz; k += 1) {
        trail.add(at(k), k / hertz)
        if (k % 2 === 0) line = fair.follow(trail.follow(), trail.sure)
      }
      const done = settled(thinned(trail.follow()), 0.3, by)
      assert.ok(apart(line.at(-1), at(4 * hertz)) < 1e-6)
      for (const [name, points] of [['while it is drawn', thinned(line)], ['after', done]]) {
        assert.ok(kinks(points) < 1.5 * kinks(pure), `${by} ${name}: ${kinks(points)}, ideal ${kinks(pure)}`)
        near(tall(points) / tall(pure), 1, 0.12, `${by} ${name}, height`)
      }
    }
  }
})

test('the line that was fixed while drawing does not change any more', () => {
  const fair = new Fair(0.3, 'mouse')
  const trail = new Trail([0.1, 0.4], 0, MOUSE)
  let [before, sure] = [[], 0]
  for (let k = 1; k < 500; k += 1) {
    trail.add([0.1 + 0.0012 * k, 0.4 + 0.02 * Math.sin(k / 14) + 0.001 * Math.sin(k)], k / 125)
    const line = fair.follow(trail.follow(), trail.sure)
    assert.deepEqual(line.slice(0, sure), before)
    ;[before, sure] = [line.slice(0, fair.sure).map((point) => [...point]), fair.sure]
  }
  assert.ok(sure > 300)
})

test('a shape is where it was drawn, and even', () => {
  const circle = shapeIn(thinned(byHand(oval(0.08, 0.075), chance(5))), true)
  assert.equal(circle.wide, circle.high)
  for (const [value, wanted] of [[circle.centre[0], 0.5], [circle.centre[1], 0.6], [circle.wide, 0.0775]]) near(value, wanted, 0.004, 'circle')
  const flat = shapeIn(thinned(byHand(oval(0.1, 0.03, { tilt: 0.08 }), chance(6))), true)
  assert.equal(flat.angle, 0)
  near(shapeIn(thinned(byHand(oval(0.1, 0.04, { tilt: 0.6 }), chance(7))), true).angle, 0.6, 0.06, 'tilt')
  const { corners } = shapeIn(thinned(byHand(box, chance(8))), true)
  assert.deepEqual([new Set(corners.map(([x]) => x.toFixed(6))).size, new Set(corners.map(([, y]) => y.toFixed(6))).size], [2, 2])
  for (const corner of [[0.2, 0.2], [0.42, 0.2], [0.42, 0.33], [0.2, 0.33]]) assert.ok(Math.min(...corners.map((other) => apart(corner, other))) < 0.012)
  const line = shapeIn(thinned(byHand(through([0.1, 0.3], [0.6, 0.312]), chance(9))), true)
  assert.equal(line.from[1], line.to[1])
})

test('a shape begins where the pen began, goes the same way round and is closed', () => {
  for (const turns of [1, -1]) {
    const path = thinned(byHand(oval(0.1, 0.06, { turns, from: 2 }), chance(4)))
    const points = drawn(shapeIn(path, true), path)
    assert.ok(apart(points[0], path[0]) < 0.02 && apart(points[0], points.at(-2)) < 1e-9)
    assert.ok(apart(points[18], path[Math.round(path.length / 4)]) < 0.03, `${turns}`)
  }
  const path = thinned(byHand(box, chance(3)))
  const points = drawn(shapeIn(path, true), path)
  assert.deepEqual(points[0], points.at(-1))
  assert.ok(apart(points[0], path[0]) < 0.015)
})

test('a held shape follows the pen, but not a trembling one', () => {
  const circle = { kind: 'ellipse', centre: [0.5, 0.5], wide: 0.1, high: 0.1, angle: 0 }
  assert.equal(pulled(circle, [0.6, 0.5], [0.605, 0.503]), circle)
  near(pulled(circle, [0.6, 0.5], [0.712, 0.5]).wide, 0.2, 0.001, 'size')
  const line = pulled({ kind: 'line', from: [0.1, 0.1], to: [0.4, 0.1] }, [0.4, 0.1], [0.4, 0.4])
  assert.deepEqual([line.from, line.to.map((value) => +value.toFixed(6))], [[0.1, 0.1], [0.4, 0.4]])
  const [a, b] = pulled({ kind: 'polygon', corners: [[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6]] }, [0.6, 0.5], [0.5, 0.612]).corners
  near(Math.abs(b[1] - a[1]), 0.2, 0.01, 'a quarter turn')
})

test('a large curve becomes smooth, its corners and ends stay, and writing stays as it is', () => {
  const rough = (points) => points.slice(2).reduce((sum, point, k) => sum + apart([point[0] + points[k][0], point[1] + points[k][1]], points[k + 1].map((value) => 2 * value)), 0)
  const curve = (t) => [0.2 + 0.5 * t, 0.4 + 0.1 * Math.sin(3 * t)]
  const path = thinned(byHand(curve, chance(2), { shaky: 0.02, count: 200 }))
  const smooth = settled(path, 0.3)
  assert.ok(rough(resampled(smooth, 100)) < 0.25 * rough(resampled(path, 100)))
  assert.deepEqual([smooth[0], smooth.at(-1)].map((point) => point.map((value) => +value.toFixed(6))), [path[0], path.at(-1)].map((point) => point.map((value) => +value.toFixed(6))))
  assert.ok(Math.max(...resampled(smooth, 100).map((point, k) => apart(point, resampled(path, 100)[k]))) < 0.012)
  const corner = settled(thinned(byHand(through([0.2, 0.2], [0.5, 0.2], [0.5, 0.5]), chance(3), { shaky: 0.005 })), 0.6)
  assert.ok(Math.min(...corner.map((point) => apart(point, [0.5, 0.2]))) < 0.006)
  const letter = thinned(byHand(oval(0.009, 0.011), chance(4)))
  assert.equal(settled(letter, 1), letter)
  assert.equal(settled(path, 0), path)
})

function trailOf(path, hz, feel) {
  const trail = new Trail(path[0], 0, feel)
  path.slice(1).forEach((point, k) => trail.add(point, (k + 1) / hz))
  return trail
}

test('the ink is at the pen without delay, also while it is steadied behind it', () => {
  for (const feel of [PEN, MOUSE]) {
    const trail = new Trail([0.1, 0.1], 0, feel)
    const random = chance(3)
    for (let k = 1; k < 200; k += 1) {
      const point = [0.1 + 0.002 * k, 0.1 + 0.01 * Math.sin(k / 9) + (random() - 0.5) * 0.002]
      trail.add(point, k / 125)
      assert.ok(apart(trail.follow().at(-1), point) < 1e-9)
    }
  }
})

test('small loops in a long word keep their form when the pen is lifted', () => {
  const word = Array.from({ length: 500 }, (_, k) => { const t = k / 499; return [0.2 + 0.2 * t + 0.011 * Math.sin(50 * t), 0.4 + 0.014 * Math.cos(50 * t)] })
  const done = resampled(settled(word, 0.3), 500)
  near(lengthOf(done) / lengthOf(word), 1, 0.03, 'length')
  assert.ok(Math.max(...resampled(word, 500).map((point, k) => apart(point, done[k]))) < 0.003)
})

test('the hand is steadied more when it is slow, a mouse more than a pen, and the device rate does not matter', () => {
  const left = (hz, speed, feel) => {
    const random = chance(8)
    const waves = [7, 11, 17].map((rate) => [rate, 7 * random()])
    const at = (k) => [(speed * k) / hz, waves.reduce((sum, [rate, turn]) => sum + 0.0005 * Math.sin((2 * Math.PI * rate * k) / hz + turn), 0)]
    const size = (list) => Math.sqrt(list.reduce((sum, [, y]) => sum + y * y, 0) / list.length)
    const path = Array.from({ length: 2 * hz }, (_, k) => at(k))
    return size(trailOf(path, hz, feel).follow().slice(80, -80)) / size(path)
  }
  assert.ok(left(240, 0.05, PEN) < 0.7 * left(240, 1.2, PEN))
  assert.ok(left(240, 0.3, MOUSE) < 0.25 && left(240, 0.3, MOUSE) < 0.5 * left(240, 0.3, PEN))
  near(left(60, 0.3, MOUSE), left(1000, 0.3, MOUSE), 0.04, 'the rate')
})

test('steadying keeps the size of a circle and of small letters', () => {
  const round = (feel, seconds, wide) => { const n = Math.round(240 * seconds); return sizeOf(trailOf(Array.from({ length: n }, (_, k) => oval(wide, wide)(k / n)), 240, feel).follow()) / sizeOf(Array.from({ length: 90 }, (_, k) => oval(wide, wide)(k / 89))) }
  near(round(MOUSE, 1.2, 0.08), 1, 0.01, 'circle by mouse')
  near(round(PEN, 0.3, 0.008), 1, 0.05, 'letter by pen')
})

test('what is laid down behind the pen does not change any more', () => {
  const trail = trailOf(Array.from({ length: 200 }, (_, k) => [0.003 * k, 0.1 * Math.sin(k / 20)]), 240, PEN)
  const before = trail.follow().map((point) => [...point])
  const { sure } = trail
  assert.ok(sure > 100)
  for (let k = 0; k < 60; k += 1) trail.add([0.6 + 0.001 * k, 0.4 * k], 200 / 240 + k / 240)
  assert.deepEqual(trail.follow().slice(0, sure), before.slice(0, sure))
})

test('a pause of the mouse is a stop, not a slow way to the next place', () => {
  const trail = new Trail([0.1, 0.1], 0, MOUSE)
  trail.add([0.2, 0.1], 0.1)
  trail.add([0.3, 0.1], 1.1)
  assert.deepEqual(trail.raw.slice(Math.round(0.12 / TICK), Math.round(1 / TICK)).filter(([x]) => Math.abs(x - 0.2) > 1e-9), [])
})

test('the next few milliseconds are drawn ahead, and nothing when the pen rests', () => {
  const moving = trailOf(Array.from({ length: 60 }, (_, k) => [0.002 * k, 0.3]), 240, PEN)
  const [half, all] = moving.ahead()
  near(all[0] - moving.tip[0], 0.014 * 0.48, 0.0005, 'way')
  near(half[0] - moving.tip[0], 0.007 * 0.48, 0.0005, 'half the way')
  moving.add(moving.tip, 1)
  assert.deepEqual(moving.ahead(), [])
})

let waiting = null
globalThis.setTimeout = (job, _ms, ...values) => { waiting = () => job(...values); return 1 }
globalThis.clearTimeout = () => { waiting = null }
function holdStill() {
  waiting()
  waiting()
}

function draw(points, { hold = false, then = [], by = 'mouse', tool = 'pen', seconds = 1, force = null, isRuled = false } = {}) {
  const ink = Object.assign(new InkLayer(), { by, clock: 0 })
  const put = ([x, y], k = 0) => [x, y * ink.aspect, force?.(k / points.length) ?? null, null]
  const step = seconds / points.length
  ink.begin(3, tool, ...put(points[0]))
  points.slice(1).forEach((point, k) => { ink.extend(...put(point, k + 1), (k + 1) * step); if (k % 2) ink.follow(isRuled) })
  if (hold) holdStill()
  then.forEach((point, k) => { ink.extend(...put(point), seconds + 0.5 + k * step); ink.follow() })
  return ink
}
const pointsOf = ({ pts }) => Array.from({ length: pts.length / 2 }, (_, k) => [pts[2 * k], pts[2 * k + 1] / 0.75])
const only = (ink) => { assert.equal(ink.marks.get(3).length, 1); return ink.marks.get(3)[0] }
const unround = (points) => { const [x, y] = [0, 1].map((axis) => { const values = points.map((point) => point[axis]); return (Math.min(...values) + Math.max(...values)) / 2 }); const far = points.map((point) => apart(point, [x, y])); return (Math.max(...far) - Math.min(...far)) / Math.max(...far) }

test('a rough circle is round when the pen is lifted, and undo brings back what was drawn', () => {
  const path = byHand(oval(0.08, 0.08), chance(12), { shaky: 0.06 })
  const ink = draw(path)
  ink.end()
  const round = only(ink)
  assert.ok(unround(pointsOf(round)) < 0.03)
  assert.deepEqual([round.tool, round.w, new Set(round.wf).size, round.wf.length], ['pen', 0.002, 1, round.pts.length / 2])
  assert.equal(ink.undo(), 3)
  const hand = only(ink)
  assert.ok(unround(pointsOf(hand)) > 0.05 && hand.wf.length === hand.pts.length / 2)
  ink.undo()
  assert.deepEqual(ink.marks.get(3), [])
  ink.redo()
  assert.equal(only(ink), hand)
  ink.redo()
  assert.equal(only(ink), round)
  ink.undo()
  assert.equal(only(ink), hand)
  assert.equal(ink.saved, 3)
})

test('a box is made when the pen rests, can be pulled larger, and is one thing to undo', () => {
  const path = byHand(box, chance(13))
  const still = draw(path, { hold: true })
  assert.equal(still.live.shape.kind, 'polygon')
  still.end()
  const ink = draw(path, { hold: true, then: [[0.2, 0.2], [0.12, 0.12]] })
  ink.end()
  assert.ok(sizeOf(pointsOf(only(ink))) > 1.3 * sizeOf(pointsOf(only(still))))
  ink.undo()
  near(sizeOf(pointsOf(only(ink))), sizeOf(path), 0.02, 'what was drawn')
  ink.undo()
  assert.deepEqual(ink.marks.get(3), [])
})

test('a device that stalls while the pen moves on does not take that for a rest', () => {
  const ink = draw(byHand(box, chance(13)))
  waiting()
  ink.extend(0.26, 0.21 * ink.aspect, null, null, 2)
  waiting()
  assert.equal(ink.live.shape, undefined)
  waiting()
  assert.equal(ink.live.shape?.kind, 'polygon')
})

test('a shape that was held is made when the pen is lifted, also if the device is too busy for its clock', () => {
  const lifted = (after) => { const ink = draw(byHand(box, chance(13))); ink.clock = 1 + after; ink.end(); return ink.undoStack.at(-1) }
  const held = lifted(0.9)
  assert.equal(new Set(held.strokes[0].wf).size, 1)
  assert.ok(held.hand && held.strokes[0].wf.length < 50)
  assert.equal(lifted(0.2).hand, undefined)
})

test('nothing is made of writing, of a rest in the middle of it, or without steadiness', () => {
  const word = byHand((t) => [0.2 + 0.1 * t, 0.4 + 0.008 * Math.sin(40 * t)], chance(14), { shaky: 0.01 })
  const ink = draw(byHand(oval(0.012, 0.09, { turns: 0.6 }), chance(15)), { hold: true, then: word })
  assert.equal(ink.live.shape, undefined)
  ink.end()
  assert.equal(ink.undoStack.at(-1).hand, undefined)
  made.steadiness = 0
  const circle = byHand(oval(0.08, 0.08), chance(12))
  const plain = draw(circle)
  plain.end()
  assert.equal(plain.undoStack.at(-1).hand, undefined)
  assert.ok(unround(pointsOf(only(plain))) > 0.05)
  const held = draw(circle, { hold: true })
  held.end()
  assert.ok(unround(pointsOf(only(held))) < 0.03)
  made.steadiness = 0.3
})

test('a stroke that is broken off leaves no clock behind, and a dot stays a dot', () => {
  const ink = draw(byHand(box, chance(16)))
  ink.cancel()
  assert.deepEqual([waiting, ink.live, ink.marks.size], [null, null, 0])
  const dot = draw([[0.3, 0.3]])
  dot.end()
  assert.deepEqual([only(dot).pts.length, waiting], [2, null])
})

test('a long line needs few points', () => {
  const ink = draw(byHand((t) => [0.1 + 0.7 * t, 0.3 + 0.1 * Math.sin(5 * t)], chance(18), { count: 700, shaky: 0.01 }))
  ink.end()
  const points = pointsOf(only(ink))
  assert.ok(points.length < 1.1 * lengthOf(points) / 0.003 + 2, `${points.length}`)
})

test('each device has its own line: a mouse by its speed, a pen by its pressure, a highlighter stays even', () => {
  const curve = byHand((t) => [0.1 + 0.5 * t ** 3, 0.3 + 0.1 * Math.sin(5 * t)], chance(19), { shaky: 0.005 })
  const widths = (how) => { const ink = draw(curve, how); ink.end(); return only(ink).wf }
  const mouse = widths({ by: 'mouse' })
  const middle = mouse.slice(20, -20)
  assert.ok(mouse[0] < 0.8 * Math.max(...mouse) && mouse.at(-1) < 0.8 * Math.max(...mouse))
  assert.ok(middle[0] > middle.at(-1))
  const pen = widths({ by: 'pen', force: (share) => 0.1 + 0.6 * share })
  assert.ok(pen.at(-10) > 1.5 * pen[10])
  assert.ok(new Set(widths({ by: 'pen', force: () => 0.5 })).size > 3)
  assert.deepEqual([...new Set(widths({ by: 'mouse', tool: 'yellow' }))], [1])
  made.pressure = 0
  assert.deepEqual([...new Set(widths({ by: 'mouse' }))], [1])
  made.pressure = 0.75
})

test('with Shift it is a straight line in steps of 15 degrees, and without it again what was drawn', () => {
  const slope = byHand((t) => [0.1 + 0.4 * t, 0.3 + 0.03 * t + 0.02 * Math.sin(9 * t)], chance(20))
  const ink = draw(slope, { isRuled: true })
  assert.equal(new Set(pointsOf(ink.live.stroke).map(([, y]) => y.toFixed(4))).size, 1)
  ink.follow()
  assert.ok(new Set(pointsOf(ink.live.stroke).map(([, y]) => y.toFixed(4))).size > 20)
  ink.follow(true)
  ink.end()
  assert.equal(new Set(pointsOf(only(ink)).map(([, y]) => y.toFixed(4))).size, 1)
  const line = ruled([0, 0], [1, 0.62])
  near((180 / Math.PI) * Math.atan2(line.to[1], line.to[0]), 30, 1e-9, 'angle')
})

test('only the part of a stroke that is drawn again is drawn', () => {
  const pts = Array.from({ length: 400 }, (_, k) => [0.1 + 0.002 * k, 0.5]).flat()
  const stroke = { w: 0.002, pts, wf: Array(400).fill(1), gf: Array(400).fill(0.7) }
  const part = lastPart(stroke, { x0: 850, y0: 0, x1: 1000, y1: 1000 }, { width: 1000, height: 1000 })
  assert.ok(part.wf.length < 40 && part.pts.length === 2 * part.wf.length && part.gf.length === part.wf.length)
  assert.deepEqual(part.pts.slice(-2), pts.slice(-2))
  assert.equal(lastPart(stroke, { x0: 90, y0: 0, x1: 1000, y1: 1000 }, { width: 1000, height: 1000 }), stroke)
})

test('the second button of a mouse erases, and a quick one leaves no gaps', () => {
  const mouse = { pointerType: 'mouse', button: 2, ctrlKey: false }
  assert.deepEqual([isSecond(mouse), isSecond({ ...mouse, button: 0 }), isSecond({ ...mouse, button: 1 }), isSecond({ ...mouse, pointerType: 'touch' })], [true, false, false, false])
  const way = [...between([0, 0], [30, 40], 6)]
  assert.deepEqual([way.length, way.at(-1)], [9, [30, 40]])
  assert.deepEqual([...between([5, 5], [5, 5], 6)], [[5, 5]])
})

test('a quick mouse is thinned out, the last place counts, and a browser without times is helped', () => {
  const event = (timeStamp, all = []) => ({ timeStamp, getCoalescedEvents: () => all })
  const quick = samplesOf(event(116, Array.from({ length: 16 }, (_, k) => event(101 + k))), 100)
  assert.ok(quick.length <= 6 && quick.at(-1).time === 116)
  assert.deepEqual(samplesOf(event(116, Array.from({ length: 4 }, () => event(116))), 100).map(({ time }) => time), [104, 108, 112, 116])
  assert.deepEqual(samplesOf(event(7), 0).map(({ time }) => time), [7])
})

const TOOLS = ['pen', 'pencil', 'yellow', 'eraser']

test('a stylus and a mouse that rests have only the mark, and a highlighter and a strip only the usual cursor', () => {
  const alone = (tool, wide = 600) => pictureOf(tool, wide, { isAlone: true })
  assert.deepEqual(alone('pen').mark, { shape: 'dot', across: 2.4, fill: 'rgb(30,28,52)', line: 0.18 })
  assert.equal(alone('eraser').mark.shape, 'ring')
  for (const tool of ['yellow', 'strip']) assert.deepEqual(alone(tool), { isPlain: true })
  for (const tool of TOOLS.filter((tool) => tool !== 'yellow')) assert.deepEqual([alone(tool).cell, alone(tool).size], [null, 2 * alone(tool).before])
  assert.ok(alone('pen').size <= 8)
})

test('a mouse that moves holds the tool, its tip is the place of the ink, and no browser refuses its size', () => {
  for (const tool of TOOLS) for (let wide = 200; wide < 9000; wide += 37) {
    const picture = pictureOf(tool, wide)
    if (!picture) continue
    assert.ok(picture.size <= 128 && picture.before >= BEFORE && picture.size - picture.before >= REACH, `${tool} ${wide} ${picture.size}`)
    if (picture.mark) assert.ok(picture.mark.across / 2 < picture.before)
  }
  assert.equal(pictureOf('eraser', 6000), null)
})

test('each tool and each colour has a picture of its own, and an unknown colour has the first of its kind', () => {
  assert.deepEqual(TOOLS.map((tool) => cellOf(tool)), [0, 5, 8, 20])
  const inked = (color, tip) => ({ get: () => ({ color, tip }) })
  const pens = ['ink', 'black', 'red', 'blue', 'green'].map((color) => cellOf('pen', inked(color)))
  const marks = ['chisel', 'round'].flatMap((tip) => ['yellow', 'pink', 'green', 'blue', 'orange', 'violet'].map((color) => cellOf('yellow', inked(color, tip))))
  assert.deepEqual([...pens, ...marks], [0, 1, 2, 3, 4, ...Array.from({ length: 12 }, (_, k) => 8 + k)])
  assert.deepEqual([cellOf('pen', inked('gold')), cellOf('pencil', inked('gold')), cellOf('yellow', inked('gold', 'round'))], [0, 5, 14])
})

test('no bar shows at the pointer what a highlighter or a strip would mark', () => {
  for (const wide of [300, 900, 9000]) {
    assert.deepEqual([pictureOf('yellow', wide).mark, pictureOf('yellow', wide).cell], [null, cellOf('yellow')])
    assert.deepEqual(pictureOf('strip', wide), { isPlain: true })
  }
})

test('the mark of a dark ink is light on a dark page', () => {
  assert.equal(pictureOf('pen', 600, { isNight: true }).mark.fill, 'rgb(170,169,178)')
})

const plain = (tool) => decodeURIComponent(standing(lookOf(tool)))

test('each tool shows its ink, and a thicker line has a thicker core or felt', () => {
  assert.match(plain('pen'), /fill="rgb\(30,28,52\)"/)
  assert.match(plain('pencil'), /fill="rgb\(48,48,52\)"/)
  assert.match(plain('yellow'), /fill="rgb\(244,228,0\)"/)
  for (const [tool, part] of [['pen', 'core'], ['yellow', 'felt']]) {
    const thick = [0.5, 1, 1.8].map((size) => { made.size = size; return lookOf(tool)[part] })
    assert.ok(thick[0] < thick[1] && thick[1] < thick[2], `${tool} ${thick}`)
  }
  delete made.size
})

test('no tool has a white outline or a sign: white is only a gleam along the barrel', () => {
  for (const drawing of ['pen', 'pencil', 'yellow', 'strip', 'eraser'].map(plain)) {
    const lines = drawing.match(/<path d="[^"]*" fill="none" stroke="#fff"[^>]*>/g) ?? []
    for (const line of lines) {
      assert.doesNotMatch(line, /d="[^"]*Z"/)
      assert.ok(Number(line.match(/stroke-width="([\d.]+)"/)[1]) <= 2 && Number(line.match(/stroke-opacity="([\d.]+)"/)[1]) < 0.9, line)
    }
    assert.equal(drawing.split('stroke="#fff"').length - 1, lines.length)
    assert.doesNotMatch(drawing, /<text/)
  }
})

test('the strips stand in the tray in their colour', () => {
  const look = lookOf('strip')
  assert.deepEqual([look.shape, look.ink, look.others], ['film', '#f4e400', ['#ff5fa8', '#5fd35a']])
  const pad = decodeURIComponent(standing(look))
  for (const colour of ['#f4e400', '#ff5fa8', '#5fd35a']) assert.match(pad, new RegExp(`fill="${colour}"`))
})

test('a highlight on the facing page does not take away the one that it began with', () => {
  const layer = new InkLayer()
  const [here, beside] = [{ page: 4, strokes: [{ pts: [0.1, 0.2] }] }, { page: 5, strokes: [{ pts: [0.1, 0.2] }] }]
  layer.setOver(here)
  layer.setOver(beside, 'beside')
  assert.deepEqual([layer.over, layer.beside], [here, beside])
  layer.setOver(null, 'beside')
  assert.deepEqual([layer.over, layer.beside], [here, null])
})

function trayOf(t) {
  const before = ['document', 'localStorage'].map((name) => [name, Object.getOwnPropertyDescriptor(globalThis, name)])
  t.after(() => before.forEach(([name, was]) => (was ? Object.defineProperty(globalThis, name, was) : delete globalThis[name])))
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const places = []
  const button = (id, tool) => {
    const classes = new Set()
    return { id, dataset: { tool }, classes, classList: { add: (name) => classes.add(name), remove: (name) => classes.delete(name) }, before: (other) => places.push(`${other.id} ${id}`) }
  }
  const parts = new Map(['rb-bookmark', 'rb-redo', 'rb-back', 'rb-prev', 'type-btn'].map((id) => [id, button(id)]))
  const kept = new Map()
  Object.defineProperty(globalThis, 'document', { configurable: true, value: { getElementById: (id) => parts.get(id) } })
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value) } })
  const reader = { tool: null }
  const ui = {
    chromeHidden: false, popped: null, poked: 0, tools: [button('rb-pen', 'pen'), button('rb-pencil', 'pencil')],
    updateReaderBar() {}, pokeChrome() { ui.poked += 1 }, toolTap(tool) { reader.tool = reader.tool === tool ? null : tool },
  }
  keepOurTray({ ui, reader })
  return { ui, reader, parts, places }
}

test('the flag, the way back and redo stand where our bars have them', (t) => {
  const { ui, parts, places } = trayOf(t)
  assert.deepEqual(places, ['rb-bookmark type-btn', 'rb-back rb-prev'])
  const redo = parts.get('rb-redo')
  assert.equal(redo.hidden, true)
  for (const [state, isHidden] of [[{ undo: true, redo: false }, false], [{ undo: false, redo: true }, false], [{ undo: false, redo: false }, true]]) {
    ui.updateReaderBar(state)
    assert.equal(redo.hidden, isHidden)
  }
})

test('the first tool that is taken up bobs once, to show that it has settings', (t) => {
  const { ui, reader } = trayOf(t)
  const [pen, pencil] = ui.tools
  ui.toolTap('pen')
  assert.ok(pen.classes.has('pulse'))
  t.mock.timers.tick(2300)
  assert.ok(!pen.classes.has('pulse'))
  ui.toolTap('pencil')
  assert.deepEqual([reader.tool, pencil.classes.has('pulse')], ['pencil', false])
})

test('a tap on the small tool brings the tray back and keeps the tool', (t) => {
  const { ui, reader } = trayOf(t)
  Object.assign(reader, { tool: 'pen' })
  ui.chromeHidden = true
  ui.toolTap('pen')
  assert.deepEqual([reader.tool, ui.poked], ['pen', 1])
})

test('a round highlighter has a round tip, as wide as its line', () => {
  made.tip = 'round'
  const look = lookOf('yellow')
  assert.equal(look.shape, 'round')
  const half = look.felt / 2
  assert.ok(decodeURIComponent(standing(look)).includes(`A${half} ${half} 0 0 1 ${half} ${half}`))
  delete made.tip
})
