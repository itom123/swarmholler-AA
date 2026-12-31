import { test } from 'node:test'
import assert from 'node:assert/strict'
import { withoutNeighbours } from './babel/reader/overprint.js'
import { inkMap, leadOf, offsetsOf, straightened, tiltOf, turnedBack } from './babel/reader/straight.js'
import { classOf, faceFor, runsIn, styleOf } from './babel/reader/typeface.js'

const [WIDE, HIGH] = [600, 900]
const lines = Array.from({ length: 24 }, (_, k) => ({ a: 60 * k, b: 60 * k + 55, x0: 0.12, x1: 0.88, base: 0.1 + 0.03 * k, h: 0.016, y0: 0.088 + 0.03 * k, y1: 0.104 + 0.03 * k }))
function scan(tilt = 0, lower = 0) {
  const data = new Uint8ClampedArray(4 * WIDE * HIGH).fill(236)
  for (const { base, x0, x1 } of lines) for (let x = Math.round(x0 * WIDE); x < x1 * WIDE; x += 1) {
    if (x % 9 > 5) continue
    const foot = Math.round((base + lower) * HIGH + tilt * (x - WIDE / 2))
    for (let y = foot - 7; y < foot; y += 1) if (y % 7 !== 3 || x % 9 < 2) data.set([20, 20, 20, 255], 4 * (y * WIDE + x))
  }
  return { data, width: WIDE, height: HIGH }
}

test('a straight scan stays straight', () => {
  assert.equal(tiltOf(inkMap(scan()), lines), 0)
})

test('a crooked scan is measured', () => {
  for (const tilt of [-0.02, 0.012]) assert.ok(Math.abs(tiltOf(inkMap(scan(tilt)), lines) - tilt) < 0.003, String(tilt))
})

test('what is turned straight comes back to its place', () => {
  const picture = scan(0.02)
  const before = picture.data.slice()
  const lead = leadOf(0.02, WIDE)
  const made = straightened(picture, 0.02, { lead })
  assert.equal(made.height, HIGH + 2 * lead)
  turnedBack(made.data, picture, 0.02, { lead })
  let other = 0
  for (let k = 0; k < before.length; k += 4) if (before[k] !== picture.data[k]) other += 1
  assert.equal(other, 0)
})

test('text that lies beside its ink is brought back to it', () => {
  const found = offsetsOf(inkMap(scan(0, 0.008)), lines, 0)
  for (const by of found.values()) assert.ok(Math.abs(by - 0.008) < 0.0025, String(by))
})

test('a typeface is known by its name', () => {
  const names = { 'ABCDEF+TimesNewRomanPS-BoldMT': 'times', 'EBGaramond-Italic': 'garamond', 'Helvetica-Bold': 'inter', 'Bembo-Std': 'garamond', SimSun: 'song', 'FZKTK--GBK1-0': 'kai', 'FZSSK--GBK1-0': 'song', 'FZXBSJW--GB1-0': 'song', 'FZHTK--GBK1-0': 'hei', 'CourierNewPSMT': 'courier' }
  assert.deepEqual(Object.fromEntries(Object.keys(names).map((name) => [name, classOf(name)])), names)
  assert.deepEqual([classOf('XYZ'), classOf('XYZ', 'sans-serif')], [null, 'inter'])
  assert.deepEqual(styleOf('Bembo-SemiboldItalic'), { bold: true, italic: true })
  assert.deepEqual(styleOf('Bembo'), { bold: false, italic: false })
})

test('the translation wears a typeface of the same kind', () => {
  const first = (font, to, choice) => faceFor(font, to, choice).ids[0]
  assert.equal(first({ id: 'times' }, 'zh-Hans'), 'song-sc')
  assert.equal(first({ id: 'inter' }, 'zh-Hant'), 'hei-tc')
  assert.equal(first({ id: 'garamond' }, 'ja'), 'song-jp')
  assert.equal(first({ id: 'inter' }, 'ko'), 'hei-kr')
  assert.equal(first({ id: 'times' }, 'zh-Hans', 'kai'), 'kai')
  assert.equal(first({ id: 'garamond' }, 'fr'), 'garamond')
  assert.equal(first({ id: 'song' }, 'en'), 'source')
  assert.equal(first({ id: 'garamond' }, 'de', 'sans'), 'humanist')
  assert.equal(faceFor({ id: 'times', italic: true }, 'zh-Hans').slant, 'normal')
  assert.equal(faceFor({ id: 'times', italic: true, bold: true }, 'es').css(20).slice(0, 15), 'italic 700 20px')
})

test('a typeface that is not here is never asked for', () => {
  assert.deepEqual(faceFor({ id: 'garamond' }, 'fr', 'auto', ['source']).ids, ['source'])
  assert.deepEqual(faceFor({ id: 'garamond' }, 'fr', 'auto', []).ids, [])
  assert.match(faceFor({ id: 'inter' }, 'fr', 'auto', []).css(12), /sans-serif$/)
})

test('raised numbers are written with the digits of the typeface', () => {
  assert.deepEqual(runsIn('fin.¹²'), [{ text: 'fin.', isRaised: false }, { text: '12', isRaised: true }])
  assert.deepEqual(runsIn('1604'), [{ text: '1604', isRaised: false }])
})

test('words that are copied do not take the feet of the line above with them', () => {
  const [across, down] = [12, 20]
  const ink = new Uint8Array(across * down)
  const draw = (x, y0, y1) => { for (let y = y0; y < y1; y += 1) ink[y * across + x] = 200 }
  draw(2, 0, 3)
  draw(5, 4, 18)
  draw(8, 0, 14)
  draw(10, 17, 20)
  const own = withoutNeighbours({ ink, across, down }, 40, 8, 15)
  const left = (x) => Array.from({ length: down }, (_, y) => own[y * across + x]).filter(Boolean).length
  assert.deepEqual([2, 5, 8, 10].map(left), [0, 14, 14, 0])
})
