import { test } from 'node:test'
import assert from 'node:assert/strict'
import { groundOf, near, PICTURE, shareOf, standOf, toneOn } from './babel/reader/table.js'

const SRC = new URL('./babel/frontend/src/library/', import.meta.url)
const { clockOf, glowOf: glowAt, minutesOf, skyAt } = await import(new URL('light-colours.ts', SRC))
const { glowOf, turned } = await import(new URL('ink.ts', SRC))

const CANDLE = { foot: 7 }
const parts = (colour) => colour.match(/\d+/g).map(Number)

test('a table has the size of the window, on a phone and on a large screen', () => {
  for (const [width, height] of [[390, 844], [1440, 900], [3840, 2160]]) {
    const { cm, half } = near(width, height)
    assert.ok(cm >= 11 && cm <= 27)
    assert.deepEqual([half.x * 2 * cm, half.y * 2 * cm].map(Math.round), [width, height])
  }
})

test('a lamp stands beside the page, and never on its middle', () => {
  const room = near(1440, 900)
  const free = 320
  const [left, right] = [-1, 1].map((side) => standOf(CANDLE, side, { ...room, left: free, right: free }))
  assert.equal(left.x, -right.x)
  assert.ok((right.x - CANDLE.foot * PICTURE) * room.cm >= 720 - free)
  assert.ok(right.x < room.half.x)
  const tight = standOf(CANDLE, 1, room)
  assert.ok(tight.x >= room.half.x && tight.x - CANDLE.foot < room.half.x)
  assert.ok(standOf(CANDLE, 1, { ...room, top: 60 }).y < standOf(CANDLE, 1, room).y)
})

test('a lamp with a shade hangs above the page, whatever room is beside it', () => {
  const room = near(1440, 900)
  const lamp = { cone: {}, foot: 9 }
  assert.deepEqual(standOf(lamp, 1, { ...room, right: 0 }), standOf(lamp, 1, { ...room, right: 300 }))
  assert.ok(Math.abs(standOf(lamp, 1, room).x) < room.half.x)
})

test('the veil starts and ends without a step', () => {
  const day = { active: [], daylight: 1, gloom: 0 }
  assert.equal(shareOf(day), 0)
  assert.equal(shareOf({ ...day, active: [{ there: 0.4 }, { there: 0.1 }] }), 0.4)
  assert.equal(shareOf({ ...day, active: [{ there: 1 }] }), 1)
  assert.ok(shareOf({ ...day, daylight: 0.99 }) < 0.1)
  assert.equal(shareOf({ ...day, daylight: 0.6 }), 1)
  assert.equal(shareOf({ ...day, gloom: 1 }), 1)
})

test('a brighter print does not make the table brighter, and a black table shines a little by a lamp', () => {
  const paint = [0.5, 0.4, 0.3]
  assert.deepEqual(groundOf(paint, { gain: 1, lamp: 1 }), paint)
  assert.deepEqual(groundOf(paint, { gain: 2, lamp: 1 }), [0.25, 0.2, 0.15])
  assert.deepEqual(groundOf([0, 0, 0], { gain: 1, lamp: 0 }), [0, 0, 0])
  assert.ok(groundOf([0, 0, 0], { gain: 1, lamp: 1 }).every((value) => value > 0 && value < 0.02))
})

test('the signs on the table do not flicker between light and dark', () => {
  assert.equal(toneOn(0.2, 1, 'light'), 'light')
  assert.equal(toneOn(0.2, 1, 'dark'), 'dark')
  assert.deepEqual([toneOn(0.1, 1, 'light'), toneOn(0.4, 1, 'dark')], ['dark', 'light'])
})

test('a highlight glows on a dark page in its own colour', () => {
  const shown = (light) => turned(glowOf(light).slice(0, 3))
  const [yellow, green, grey] = [[255, 240, 130, 0.8], [176, 238, 142, 0.62], [178, 178, 184, 0.62]].map(shown)
  assert.ok(yellow[0] > 90 && yellow[1] > 90 && yellow[2] < 70, `${yellow}`)
  assert.ok(green[1] > green[0] + 20 && green[1] > green[2] + 20, `${green}`)
  assert.ok(Math.max(...grey) - Math.min(...grey) < 8 && grey[0] > 55, `${grey}`)
  for (const colour of [yellow, green, grey]) assert.ok(Math.max(...colour) < 140)
  for (const value of glowOf([255, 240, 130, 0.8]).slice(0, 3)) assert.ok(value >= 0 && value <= 255)
})

test('the controls show the colour that the lamp gets', () => {
  const [red, , blue] = parts(glowAt(1900))
  assert.ok(red > blue + 100)
  const [cloud, , sky] = parts(glowAt(7500))
  assert.ok(sky > cloud)
  const [noon, evening] = [skyAt(12), skyAt(18.4)].map(parts)
  assert.ok(evening[0] - evening[2] > noon[0] - noon[2])
  assert.deepEqual([skyAt(7), skyAt(20)].map((colour) => parts(colour).length), [3, 3])
})

test('times are written as on a clock', () => {
  assert.deepEqual([clockOf(16.5), clockOf(7), clockOf(9.99)], ['16:30', '7:00', '9:59'])
  assert.deepEqual([minutesOf(1498), minutesOf(60), minutesOf(5)], ['24:58', '1:00', '0:05'])
})
