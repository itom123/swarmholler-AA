import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

registerHooks({
  resolve: (specifier, context, next) => (specifier.endsWith('sheets.js') || specifier.endsWith('strips.js') ? { url: 'fake:parts', shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url === 'fake:parts' ? { format: 'module', source: 'export const chanceOf = () => [0, 0, 0, 0]\nexport const touch = () => {}', shortCircuit: true } : next(url, context)),
})
const { nearest, sidesOf, spread } = await import('./babel/reader/fringe.js')

const ROOM = { top: 60, foot: 720, high: 17 }
const tabs = (...ys) => ys.map((y) => ({ y, isHere: false }))
const gapOf = (placed) => Math.min(...placed.slice(1).map(({ y }, k) => y - placed[k].y))

test('notes with room stay at the height of their line', () => {
  assert.deepEqual(spread(tabs(100, 300, 500), ROOM).map(({ y }) => y), [100, 300, 500])
})

test('notes at one height stand below each other, and all of them are on the screen', () => {
  const placed = spread(tabs(300, 300, 301, 302, 715, 719, 20), ROOM)
  assert.ok(gapOf(placed) >= 19.9)
  assert.ok(placed[0].y >= ROOM.top && placed.at(-1).y <= ROOM.foot)
})

test('a note of the open page keeps its place, the others make room', () => {
  const placed = spread([...tabs(296, 300, 304), { y: 300, isHere: true }], ROOM)
  assert.equal(placed.find(({ isHere }) => isHere).y, 300)
  assert.ok(gapOf(placed) >= 19.9)
})

test('very many notes come closer together, and none lies on another', () => {
  for (const count of [40, 90, 120]) {
    const placed = spread(tabs(...Array.from({ length: count }, (_, k) => 60 + ((k * 37) % 660))), ROOM)
    assert.equal(placed.length, count)
    assert.ok(gapOf(placed) >= 2.9, `${count}: ${gapOf(placed)}`)
    assert.ok(placed[0].y >= ROOM.top && placed.at(-1).y <= ROOM.foot)
  }
})

test('earlier notes are on the left, later ones on the right, those of the page at its own edge', () => {
  const tab = (page, v) => ({ page, v, isFront: page % 2 === 1 })
  const pages = (sides) => sides.map((side) => side.map(({ page }) => page))
  const all = [tab(3, 0.5), tab(9, 0.2), tab(5, 0.9), tab(4, 0.1), tab(20, 0.8)]
  assert.deepEqual(pages(sidesOf(all, 5)), [[3, 4], [5, 20, 9]])
  assert.deepEqual(pages(sidesOf(all, 4)), [[3, 4], [5, 20, 9]])
})

test('a finger that slides takes the nearest note', () => {
  const placed = spread(tabs(100, 300, 500), ROOM)
  assert.deepEqual([90, 190, 210, 900].map((y) => nearest(placed, y).y), [100, 100, 300, 500])
})
