import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const INK = `
  export class InkLayer {
    aspect = 0.75
    marks = new Map()
    layers = new Map([[3, {}]])
    undoStack = []
    redoStack = []
    saved = 0
    begin(page, tool, u, v) { this.live = { page, stroke: { tool, w: 0.002, pts: [u, v], wf: [1] }, k: made.steadiness, ru: u, rv: v } }
    extend(u, v) { this.live.stroke.pts.push(u, v); this.live.stroke.wf.push(1 + (this.live.stroke.wf.length % 3) / 10); this.live.ru = u; this.live.rv = v }
    predict(points) { this.live.pred = points }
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
const made = (globalThis.made = { steadiness: 0.3 })
registerHooks({
  resolve: (specifier, context, next) => (specifier === '../js/ink.js' ? { url: 'fake:ink', shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url === 'fake:ink' ? { format: 'module', source: INK, shortCircuit: true } : next(url, context)),
})
globalThis.matchMedia = () => ({ matches: true })

const { apart, lengthOf, resampled, settled, sizeOf, Steady, thinned } = await import('./babel/reader/curves.js')
const { drawn, pulled, shapeIn } = await import('./babel/reader/shapes.js')
const { steadyThePen } = await import('./babel/reader/pen.js')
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

test('the pen is steadied more when it is slow, hardly lags when it is quick, and the device does not matter', () => {
  const run = (hz, speed, strength = 0.3) => {
    const random = chance(8)
    const steady = new Steady([0, 0], strength)
    let [noise, left, lag, count] = [0, 0, 0, 0]
    for (let k = 1; k < 2 * hz; k += 1) {
      const [x, y] = [(speed * k) / hz, (random() - 0.5) * 0.002]
      const [sx, sy] = steady.next([x, y], 1 / hz)
      if (k < hz / 3) continue
      ;[noise, left, lag, count] = [noise + y * y, left + sy * sy, lag + (x - sx) / speed, count + 1]
    }
    return { jitter: Math.sqrt(left / noise), lag: lag / count }
  }
  assert.ok(run(240, 0.05).jitter < 0.35)
  assert.ok(run(240, 0.05).jitter < run(240, 1.2).jitter)
  assert.ok(run(240, 0.3).lag < 0.012 && run(240, 1.2).lag < 0.004)
  near(run(60, 0.3).lag, run(240, 0.3).lag, 0.002, 'lag')
  assert.ok(run(240, 0.05, 1).jitter < run(240, 0.05).jitter)
  assert.deepEqual(run(120, 0.3, 0), { jitter: 1, lag: 0 })
})

let waiting = null
globalThis.setTimeout = (job, _ms, ...values) => { waiting = () => job(...values); return 1 }
globalThis.clearTimeout = () => { waiting = null }

function draw(points, { hold = false, then = [] } = {}) {
  const ink = new InkLayer()
  const put = ([x, y]) => [x, y * ink.aspect]
  ink.begin(3, 'pen', ...put(points[0]))
  for (const point of points.slice(1)) ink.extend(...put(point))
  if (hold) waiting()
  for (const point of then) ink.extend(...put(point))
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

test('what is drawn ahead goes on from the steadied line', () => {
  const ink = draw(byHand(oval(0.08, 0.08), chance(17)).slice(0, 30))
  const [u, v] = [ink.live.ru, ink.live.rv]
  ink.predict([u, v, u + 0.01, v])
  const [x, y] = ink.live.stroke.pts.slice(-2)
  assert.ok(apart(ink.live.pred.slice(0, 2), [x, y]) < 1e-9)
  near(ink.live.pred[2] - ink.live.pred[0], 0.01, 1e-9, 'ahead')
})

test('a long line needs few points', () => {
  const ink = draw(byHand((t) => [0.1 + 0.7 * t, 0.3 + 0.1 * Math.sin(5 * t)], chance(18), { count: 700, shaky: 0.01 }))
  ink.end()
  const points = pointsOf(only(ink))
  assert.ok(points.length < 1.1 * lengthOf(points) / 0.004 + 2, `${points.length}`)
})
