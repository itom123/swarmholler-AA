import { test } from 'node:test'
import assert from 'node:assert/strict'
import { followLight, glassIn, paperIn, toneIn, wallNow, wallSoon } from './babel/reader/light.js'
import { markInOurs } from './babel/reader/marks.js'

const DAY = { dome: [0.5, 0.5, 0.5], key: [0.7, 0.7, 0.7] }
const daylight = (share) => ({ DAY, roomLight: Object.fromEntries(['dome', 'key'].map((name) => [name, { value: Object.fromEntries(['x', 'y', 'z'].map((axis, k) => [axis, DAY[name][k] * share])) }])) })
const rgb = (r, g, b) => ({ r, g, b })
const lamp = (more = {}) => ({ id: 'made-up', side: 'left', color: rgb(1, 0.6, 0.3), s: {}, dim: 1, isBurning: true, ...more })
const isWarm = ([r, g, b]) => r > g && g > b

test('daylight alone leaves our glass as it is', () => {
  const paper = paperIn(daylight(1), [])
  assert.deepEqual(paper.map((value) => value.toFixed(6)), ['1.000000', '1.000000', '1.000000'])
  for (const [tone, tint] of [['light', [1, 1, 1]], ['dark', [0, 0, 0]]]) assert.deepEqual(glassIn({ paper: [1, 1, 1], tone, cloth: [1, 1, 1] }), { tone, light: [1, 1, 1], white: [1, 1, 1], lit: 0, tint })
})

test('white takes the colour of the lamp, and stays lighter than the paper', () => {
  const paper = paperIn(daylight(0.1), [lamp()])
  assert.ok(isWarm(paper), `${paper}`)
  for (const tone of ['light', 'dark']) {
    const { white, light, tint, lit } = glassIn({ paper, tone, cloth: [1, 1, 1] })
    assert.ok(isWarm(white) && isWarm(light) && isWarm(tint), tone)
    assert.ok(white.every((value, k) => value > paper[k]))
    assert.ok(lit > 0 && lit <= 1)
  }
  const [near, far] = [1, 0.2].map((brightness) => paperIn(daylight(0.1), [lamp({ s: { brightness } })]))
  assert.ok(near[0] > far[0])
})

test('the wall gets dark by a shaded lamp, less by an open fire, and not by a window', () => {
  const [shaded, near, fire, sun] = [lamp({ cone: {} }), lamp(), lamp({ far: 58 }), lamp({ day: true })]
  assert.ok(wallSoon(0.8, [shaded]) < wallSoon(0.8, [near]) && wallSoon(0.8, [near]) < wallSoon(0.8, [fire]))
  assert.deepEqual([wallSoon(0.8, []), wallSoon(0.4, [sun]), wallSoon(0.4, [sun, near]), wallSoon(0.7, [{ ...near, isBurning: false }])], [0.8, 0.4, 0.4, 0.7])
  assert.equal(wallNow(0.3, [sun]), 0.3)
  assert.ok(wallNow(0.3, [fire]) > wallNow(0.3, [{ ...fire, dim: 0.5 }]))
})

test('the glass is dark where the wall or the page is dark', () => {
  const shelf = { wallIsDark: false, isBook: false, isDusk: false, paper: 0.9, wall: 0.8, soon: 0.8 }
  const tones = [
    [shelf, 'light'],
    [{ ...shelf, wallIsDark: true }, 'dark'],
    [{ ...shelf, isDusk: true }, 'light'],
    [{ ...shelf, isBook: true, isDusk: true }, 'dark'],
    [{ ...shelf, isBook: true, soon: 0.05 }, 'light'],
    [{ ...shelf, isBook: true, paper: 0.2 }, 'dark'],
    [{ ...shelf, wall: 0.05, soon: 0.05 }, 'dark'],
  ]
  for (const [scene, tone] of tones) assert.equal(toneIn(scene), tone, JSON.stringify(scene))
})

test('between dark and light the tone stays, and it turns when the wall has turned', () => {
  const between = { wallIsDark: false, isBook: false, isDusk: false, paper: 0.5, wall: 0.18, soon: 0.18 }
  for (const was of ['dark', 'light']) assert.equal(toneIn({ ...between, was }), was)
  assert.deepEqual([0.8, 0.2].map((wall) => toneIn({ ...between, wall, soon: 0.05, was: 'light' })), ['light', 'dark'])
  assert.deepEqual([0.05, 0.3].map((wall) => toneIn({ ...between, wall, soon: 0.3, was: 'dark' })), ['dark', 'light'])
})

function stand(t, { isOld = false } = {}) {
  const clock = { now: 0 }
  t.mock.method(performance, 'now', () => clock.now)
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const [style, kept, said] = [new Map([['--bg', '#eeeeee'], ['--fg', '#111111']]), new Map(), { walls: [], rooms: [], skies: 0, glass: [] }]
  const body = {
    dataset: {},
    style: { setProperty: (name, value) => { style.set(name, value) }, getPropertyValue: (name) => style.get(name) ?? '' },
    toggleAttribute(name, isOn) { if (isOn) this.dataset[name.slice(5)] = ''; else delete this.dataset[name.slice(5)] },
  }
  const pixels = Uint8ClampedArray.from(Array.from({ length: 24 }, () => [120, 90, 60, 255]).flat())
  const before = { document: globalThis.document, localStorage: globalThis.localStorage, innerWidth: globalThis.innerWidth }
  t.after(() => Object.assign(globalThis, before))
  Object.assign(globalThis, {
    innerWidth: 1000,
    localStorage: { getItem: (name) => kept.get(name) ?? null, setItem: (name, value) => { kept.set(name, value) } },
    document: { body, querySelector: (name) => (name.startsWith('#lamplight') ? { setAttribute() {} } : null), createElement: () => ({ getContext: () => ({ drawImage() {}, getImageData: () => ({ data: pixels }) }) }) },
  })
  const app = {
    theme: 'light',
    canvas: { width: 1000, insertAdjacentHTML() {} },
    reader: { phase: 'closed' },
    lighting: { active: [], at: 0, dark: false, candleLit: null, isOn: () => false, sideOf: () => 1, update() {} },
    palette: { theme: 'light', bg: rgb(0.8, 0.8, 0.8), paint: rgb(0.8, 0.8, 0.8), toPaint: rgb(0.8, 0.8, 0.8), toInk: rgb(0.01, 0.01, 0.01), update: () => true },
    draw() {},
    invalidate() {},
  }
  const host = { account: 7, wall: (...walls) => said.walls.push(walls) }
  if (!isOld) Object.assign(host, { light: (room) => said.rooms.push(room), sky: () => { said.skies += 1 } })
  const light = followLight(app, daylight(1), host)
  light.listen(() => said.glass.push({ tone: body.dataset.tone, isTurning: 'turning' in body.dataset, tint: style.get('--glass-tint') }))
  const blackWall = () => Object.assign(app.palette, { theme: 'dark', toInk: rgb(0.9, 0.9, 0.9), toPaint: rgb(0, 0, 0) })
  return { app, body, clock, kept, said, style, blackWall, step: (ms) => { clock.now += ms; app.palette.update() }, wait: (ms) => t.mock.timers.tick(ms) }
}

test('a turn goes through its colours, and the glass hears its last step when it is over', (t) => {
  const { said, step, blackWall } = stand(t)
  step(0)
  assert.deepEqual(said.glass, [{ tone: 'light', isTurning: false, tint: 'rgb(255 255 255)' }])
  blackWall()
  for (const ms of [100, 240, 100, 300]) step(ms)
  const [, first, ...more] = said.glass
  assert.deepEqual(first, { tone: 'dark', isTurning: true, tint: 'rgb(255 255 255)' })
  assert.deepEqual(more.map(({ isTurning }) => isTurning), [true, true, false])
  assert.equal(more.at(-1).tint, 'rgb(0 0 0)')
  assert.deepEqual(said.rooms.map(({ turned }) => Number(turned.toFixed(2))), [1, 0, 0.5, 0.79, 1])
})

test('a turn that falls into one long frame ends in the right colours too', (t) => {
  const { body, said, step, blackWall } = stand(t)
  step(0)
  blackWall()
  step(100)
  step(5000)
  assert.deepEqual(said.glass.at(-1), { tone: 'dark', isTurning: false, tint: 'rgb(0 0 0)' })
  assert.equal('turning' in body.dataset, false)
})

test('the page gets the wall that the picture shows, and a page from before gets the wall alone', (t) => {
  for (const isOld of [false, true]) {
    const { app, said, step } = stand(t, { isOld })
    step(0)
    app.draw()
    assert.deepEqual(said.walls, [['#eeeeee', '#111111', '#eeeeee', '#111111']])
    app.lighting.active = [lamp({ day: true })]
    step(1000)
    app.draw()
    assert.deepEqual(said.walls.at(-1), ['rgb(120 90 60)', '#1a1917', '#eeeeee', '#111111'])
    assert.equal(said.skies, isOld ? 0 : 2)
    t.mock.reset()
    t.mock.timers.reset()
  }
})

test('a black wall is black at once', (t) => {
  const { said, step, blackWall } = stand(t)
  step(0)
  blackWall()
  step(100)
  assert.equal(said.walls.at(-1)[0], 'rgb(0 0 0)')
})

test('the shelf is remembered in its own tone, but not with a candle that burns down', (t) => {
  const { app, kept, step, wait } = stand(t)
  app.lighting.dark = true
  app.lighting.at = 1
  app.reader.phase = 'reading'
  step(0)
  wait(1000)
  const { tone, turned, walls, theme } = JSON.parse(kept.get('library.room@7'))
  assert.deepEqual({ tone, turned, walls, theme }, { tone: 'light', turned: 1, walls: ['#eeeeee', '#111111', '#eeeeee', '#111111'], theme: 'light' })
  kept.clear()
  app.lighting.candleLit = {}
  app.lighting.active = [lamp()]
  step(1000)
  wait(1000)
  assert.equal(kept.size, 0)
})

test('marks get our colours, and other paint stays', () => {
  class Drawing { set fillStyle(value) { this.paint = value } get fillStyle() { return this.paint } }
  markInOurs(Drawing)
  const drawing = new Drawing()
  const shown = ['rgba(255, 205, 92, 0.62)', 'rgba(255, 148, 38, 0.86)', '#123456'].map((paint) => { drawing.fillStyle = paint; return drawing.fillStyle })
  assert.deepEqual(shown, ['rgba(255, 226, 60, 0.6)', '#ffd400', '#123456'])
})
