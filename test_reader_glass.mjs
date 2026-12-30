import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const SRC = new URL('./babel/frontend/src/', import.meta.url)
const KIT = `data:text/javascript,${encodeURIComponent(`
  export const VERTEX = 'the vertex shader', FRAGMENT = 'the big shader', MIX = 'the small shader', COHESION = { on: true }
  export const getGlassEngine = () => globalThis.kitStarts()
`)}`

registerHooks({
  resolve(name, context, next) {
    if (name === '@/components/liquid-glass/engine') return { url: KIT, shortCircuit: true }
    if (name.startsWith('@/')) return next(new URL(`${name.slice(2)}.ts`, SRC).href, context)
    return next(/^\.\.?\/[\w/-]+$/.test(name) ? `${name}.ts` : name, context)
  },
})

const { findPrint } = await import(new URL('reader-glass/print.ts', SRC))
const { stopsOf } = await import(new URL('reader-glass/track.ts', SRC))
const { colours, forgetColours } = await import(new URL('reader-glass/colours.ts', SRC))
const { shade } = await import(new URL('reader-glass/setting.ts', SRC))
const { arrangeWindows } = await import(new URL('reader-glass/windows.ts', SRC))
const { lightRoom, paintWall, recallRoom } = await import(new URL('library/room.ts', SRC))
const { followPress } = await import(new URL('reader-glass/press.ts', SRC))
const { pictureStage } = await import(new URL('reader-glass/stage.ts', SRC))

let copies = 0
const start = () => import(new URL(`ui/glass-start.ts?copy=${copies += 1}`, SRC))

class Graphics {
  made = []
  steps = []
  isLost = false
  isDone = false
  constructor(isParallel) { this.isParallel = isParallel }
  getExtension() { return this.isParallel ? { COMPLETION_STATUS_KHR: 'done' } : null }
  isContextLost() { return this.isLost }
  createShader(type) { return { type } }
  shaderSource(shader, source) { shader.source = source }
  compileShader() {}
  createProgram() { this.made.push({ shaders: [] }); return this.made.at(-1) }
  attachShader(program, { source }) { program.shaders.push(source) }
  bindAttribLocation() {}
  linkProgram(program) { this.steps.push(['linked', this.made.indexOf(program)]) }
  getProgramParameter() { return this.isDone }
}

function browser(isParallel = true) {
  const canvases = []
  class Page {
    createElement() {
      const graphics = new Graphics(isParallel)
      canvases.push({ graphics, getContext: (kind, options) => { canvases.at(-1).asked = [kind, options]; return graphics } })
      return canvases.at(-1)
    }
  }
  globalThis.document = new Page()
  return canvases
}

function likeTheKit() {
  const canvas = document.createElement('canvas')
  const gl = canvas.graphics
  const programs = ['the big shader', 'another shader'].map((source) => {
    const program = gl.createProgram()
    for (const each of ['the vertex shader', source]) gl.attachShader(program, { source: each })
    gl.linkProgram(program)
    return program
  })
  return { canvas, programs, layer: document.createElement('canvas'), add() {} }
}

test('the kit takes the program that was made ahead, and makes only its other programs', async () => {
  const canvases = browser()
  globalThis.kitStarts = likeTheKit
  const { getGlassEngine, glassReady, glassStarted } = await start()
  const [ahead] = canvases
  assert.deepEqual([glassReady(), getGlassEngine()], [false, null])
  ahead.graphics.isDone = true
  await glassStarted
  assert.equal(glassReady(), true)
  assert.deepEqual(ahead.graphics.made.map(({ shaders }) => shaders), [['the vertex shader', 'the big shader'], ['the vertex shader', 'the small shader']])
  const { canvas, programs, layer } = getGlassEngine()
  assert.equal(canvas, ahead)
  assert.deepEqual(programs.map((program) => ahead.graphics.made.indexOf(program)), [0, 2])
  assert.deepEqual(programs.map(({ shaders }) => shaders), [['the vertex shader', 'the big shader'], ['the vertex shader', 'another shader']])
  assert.deepEqual(ahead.graphics.steps, [['linked', 0], ['linked', 1], ['linked', 2]])
  assert.notEqual(layer, ahead)
  assert.deepEqual(['createProgram', 'attachShader', 'linkProgram'].filter((name) => Object.hasOwn(ahead.graphics, name)), [])
  assert.equal(Object.hasOwn(document, 'createElement'), false)
  assert.equal(canvases.length, 2)
})

test('a kit that stops early leaves the page as it was', async () => {
  const [canvases, stops] = [browser(), new Error('no glass here')]
  globalThis.kitStarts = () => { throw stops }
  const { getGlassEngine, glassStarted } = await start()
  canvases[0].graphics.isDone = true
  await glassStarted
  assert.throws(getGlassEngine, stops)
  assert.equal(Object.hasOwn(document, 'createElement'), false)
  assert.equal(Object.hasOwn(canvases[0].graphics, 'createProgram'), false)
})

test('without a program from before, the kit makes its own', async () => {
  for (const [isParallel, isLost] of [[false, false], [true, true]]) {
    const canvases = browser(isParallel)
    globalThis.kitStarts = likeTheKit
    const { getGlassEngine, glassStarted } = await start()
    canvases[0].graphics.isDone = true
    await glassStarted
    canvases[0].graphics.isLost = isLost
    const { canvas, programs } = getGlassEngine()
    assert.equal(canvas, canvases[1])
    assert.deepEqual(programs[0].shaders, ['the vertex shader', 'the big shader'])
  }
})

test('each glass looks at the page again when the page changes its colour', async () => {
  const watched = []
  const [canvases, woken, drawn] = [browser(), [], []]
  const page = (name) => ({ name, dataset: {} })
  Object.assign(document, { documentElement: page('root'), body: page('body') })
  globalThis.MutationObserver = class { constructor(tell) { this.tell = tell } observe(place, options) { watched.push({ place, options, tell: this.tell }) } }
  globalThis.kitStarts = () => (globalThis.kitStarts.engine ??= { add: (view) => drawn.push(view), remove: (view) => drawn.splice(drawn.indexOf(view), 1), wake: () => woken.push(1) })
  const { followThePage, getGlassEngine, glassStarted } = await start()
  followThePage()
  canvases[0].graphics.isLost = true
  canvases[0].graphics.isDone = true
  await glassStarted
  const [stays, goes] = [{ lens: () => null }, { lens: () => null }]
  getGlassEngine().add(stays)
  getGlassEngine().add(goes)
  getGlassEngine().remove(goes)
  assert.deepEqual(drawn, [stays])
  for (const { tell } of watched) {
    const { near } = stays
    stays.dirty = false
    tell()
    assert.equal(stays.dirty, true)
    assert.deepEqual(stays.near, [])
    assert.notEqual(stays.near, near)
  }
  assert.equal(goes.near, undefined)
  assert.equal(woken.length, watched.length)
  assert.deepEqual(watched.map(({ place, options }) => [place.name, options.attributeFilter]), [['root', ['data-theme', 'data-reading']], ['body', ['data-theme', 'data-away']]])
  delete globalThis.MutationObserver
})

test('the colours of a slider come from its gradient', () => {
  assert.deepEqual(stopsOf('linear-gradient(90deg, #111, rgb(1, 2, 3) 40%, hsl(4 5% 6%))'), [[0, '#111'], [0.4, 'rgb(1, 2, 3)'], [1, 'hsl(4 5% 6%)']])
  assert.deepEqual(stopsOf('linear-gradient(to right, red 10%, blue 90%)'), [[0.1, 'red'], [0.9, 'blue']])
})

const WHITE = [255, 255, 255, 255]
const BLACK = [0, 0, 0, 255]

function paper(pages) {
  let rows = []
  globalThis.innerHeight = 800
  globalThis.document = {
    createElement: () => ({
      getContext: () => ({
        drawImage: ({ lines, from = 0, to = 1 }, _x, _y, _w, _h, _left, top, width, height) => { for (let row = 0; row < height; row += 1) rows[top + row] = Array.from({ length: width }, (_, column) => (row < lines && column % 4 < 2 && column >= from * width && column < to * width ? BLACK : WHITE)) },
        getImageData: (_x, _y, width, height) => ({ data: Uint8ClampedArray.from(Array.from({ length: height }, (_, row) => Array.from({ length: width }, (_, column) => rows[row]?.[column] ?? WHITE)).flat(2)) }),
      }),
    }),
  }
  const found = findPrint(pages.map(({ width = 200, ...page }) => {
    const box = { left: 0, top: 0, right: width, bottom: 46 }
    return { picture: { width, ...page }, region: box, box }
  }))
  rows = []
  return found
}

test('only glass that lies over print gets a cover', () => {
  assert.deepEqual(paper([{ lines: 0 }, { lines: 9 }, { lines: 2 }]), [false, true, false])
  assert.deepEqual(paper([]), [])
})

test('the stripes at the spine of a book are no print', () => {
  const [stripes, letters] = [{ lines: 9, width: 600, from: 0.45, to: 0.55 }, { lines: 9, width: 600, from: 0.55, to: 0.95 }]
  assert.deepEqual(paper([stripes, letters, { ...stripes, width: 240 }, { ...letters, width: 120, from: 0.2 }, { lines: 9, width: 52 }]), [false, true, false, true, false])
})

test('the click of a press that was answered does not turn the switch again, however late it comes', (t) => {
  const heard = {}
  const listens = {
    addEventListener: (type, job) => { heard[type] = job },
    removeEventListener: (type, job) => { if (heard[type] === job) delete heard[type] },
  }
  const { addEventListener, removeEventListener } = globalThis
  t.after(() => Object.assign(globalThis, { addEventListener, removeEventListener }))
  Object.assign(globalThis, listens)
  let now = 0
  t.mock.method(performance, 'now', () => now)
  const control = { ...listens, contains: (el) => el === control }
  const arrives = (event) => {
    let isStopped = false
    heard.click({ isTrusted: true, detail: 1, target: control, preventDefault() {}, stopImmediatePropagation() { isStopped = true }, ...event })
    return !isStopped
  }
  const press = followPress(control)
  assert.equal(arrives(), true)
  heard.pointerdown()
  press.answered()
  now = 60_000
  assert.deepEqual([arrives({ isTrusted: false }), arrives({ target: {} }), arrives({ detail: 0 })], [true, true, true])
  assert.deepEqual([arrives(), arrives()], [false, true])
  press.answered()
  heard.pointerdown()
  assert.equal(arrives(), true)
  press.end()
  assert.deepEqual(heard, {})
})

test('a colour takes the light in every notation', () => {
  const [tokens, pixels] = [{ 'var(--white, #fff)': 'rgb(255, 204, 102)' }, { 'color(srgb 1 0.5 0 / 0.5)': [255, 128, 0, 128] }]
  const library = { style: { color: '' } }
  const before = globalThis.getComputedStyle
  globalThis.getComputedStyle = ({ style }) => ({ color: tokens[style.color] ?? 'rgb(255, 255, 255)' })
  globalThis.document = {
    getElementById: () => library,
    createElement: () => ({ getContext: () => ({ clearRect() {}, fillRect() {}, getImageData() { return { data: pixels[this.fillStyle] } } }) }),
  }
  forgetColours()
  const { knob, lit, shaded } = colours()
  assert.deepEqual([knob, lit('#ffffff'), lit('rgba(100, 100, 100, 0.25)'), lit('color(srgb 1 0.5 0 / 0.5)')], ['#ffcc66', '#ffcc66', 'rgba(100,80,40, 0.25)', `rgba(255,102,0, ${128 / 255})`])
  assert.equal(shaded('#0a6cff'), '#0a6cff')
  assert.equal(library.style.color, '')
  forgetColours()
  globalThis.getComputedStyle = before
})

function parts(dataset, opener) {
  const part = () => ({ dataset: {}, hidden: false, children: [], moves: [], offsetLeft: 600, offsetTop: 60, offsetWidth: 350, offsetHeight: 400, style: { set: {}, setProperty(name, value) { this.set[name] = value } }, querySelector: () => null, animate(frames) { this.moves.push(frames); return { pause() {}, play() {}, cancel() {} } } })
  const shown = { panel: part(), 'light-pop': part() }
  Object.assign(globalThis, { innerWidth: 1000, innerHeight: 800, requestAnimationFrame: () => 1, matchMedia: () => ({ matches: false }), getComputedStyle: () => ({ translate: 'none', getPropertyValue: () => '' }) })
  globalThis.document = { body: { dataset }, getElementById: (id) => shown[id] ?? null, querySelector: () => opener }
  return shown
}

test('every part of the reader has the tone of its light, or else of the page', () => {
  for (const [dataset, tone] of [[{ theme: 'light' }, 'light'], [{ theme: 'light', night: '' }, 'dark'], [{ theme: 'dark' }, 'dark'], [{ theme: 'light', tone: 'dark' }, 'dark'], [{ theme: 'color', tone: 'light' }, 'light']]) {
    const { panel } = parts(dataset, null)
    shade()
    assert.deepEqual(panel.dataset, { theme: tone, glassSkip: '' })
  }
})

test('a window opens from its button, once each time it opens', () => {
  const button = { box: { left: 900, top: 10, width: 40, height: 40 }, getBoundingClientRect() { return this.box } }
  const shown = parts({ theme: 'light' }, button)
  const place = ({ style }) => [style.set['--from-x'], style.set['--from-y']]
  arrangeWindows()
  assert.deepEqual(place(shown.panel), ['320px', '0px'])
  button.box = { left: 700, top: 200, width: 40, height: 40 }
  arrangeWindows()
  assert.deepEqual(place(shown.panel), ['320px', '0px'])
  shown.panel.hidden = true
  arrangeWindows()
  shown.panel.hidden = false
  arrangeWindows()
  assert.deepEqual([place(shown.panel), place(shown['light-pop'])], [['120px', '160px'], ['320px', '0px']])
  assert.deepEqual([shown.panel.moves, shown['light-pop'].moves], [[], []])
})

test('an open window glides to its new size and place, and jumps with the screen', () => {
  const shown = parts({ theme: 'light' }, null)
  const pop = shown['light-pop']
  const row = { offsetTop: 40, offsetHeight: 30, firstElementChild: null, children: [], moves: [], animate(frames) { this.moves.push(frames); return { pause() {}, cancel() {} } } }
  pop.children = [row]
  arrangeWindows()
  Object.assign(pop, { offsetHeight: 520, offsetLeft: 580 })
  row.offsetTop = 90
  arrangeWindows()
  assert.deepEqual(pop.moves, [{ height: ['400px', '520px'], translate: ['20px 0', '0 0'] }])
  assert.deepEqual(row.moves, [{ translate: ['0 -50px', '0 0'] }])
  assert.equal(pop.dataset.growing, '')
  globalThis.innerWidth = 700
  pop.offsetLeft = 300
  arrangeWindows()
  assert.equal(pop.moves.length, 1)
  assert.equal('growing' in pop.dataset, false)
})

function page() {
  const [style, told] = [new Map(), []]
  const root = { dataset: {}, style: { setProperty: (name, value) => { style.set(name, value) } }, toggleAttribute(name, isOn) { if (isOn) this.dataset[name.slice(5)] = ''; else delete this.dataset[name.slice(5)] } }
  globalThis.document = {
    documentElement: root,
    querySelectorAll: () => [{ dispatchEvent: ({ type }) => told.push(type) }],
    createElementNS: () => ({ querySelector: () => ({ setAttribute() {} }) }),
  }
  return { style, told, root }
}
const FIRE = { tone: 'light', light: [0.9, 0.8, 0.7], lit: 0.8, shines: true, tint: 'rgb(230 204 178)', turned: 1 }

test('the header takes the light of the room, and gives it back', () => {
  const { style, told, root } = page()
  lightRoom({ ...FIRE, turned: 0.5 })
  assert.deepEqual(root.dataset, { lit: '', turning: '' })
  lightRoom(FIRE)
  assert.deepEqual([root.dataset, style.get('--room-r'), style.get('--room-b'), style.get('--room-tint'), told.length], [{ lit: '' }, '0.900', '0.700', FIRE.tint, 2])
  lightRoom({ ...FIRE, light: [1, 1, 1], lit: 0, shines: false, tint: 'rgb(255 255 255)' })
  assert.deepEqual(root.dataset, {})
})

test('the room of the last visit is there before the reader, unless the look has changed', () => {
  const kept = new Map([['library.room@7', JSON.stringify({ ...FIRE, walls: ['#a08060', '#111111', '#eeeeee', '#222222'], theme: 'light' })], ['library.room@8', '{']])
  globalThis.localStorage = { getItem: (name) => kept.get(name) ?? null }
  const { style } = page()
  for (const [account, theme] of [[7, 'dark'], [8, 'light'], [9, 'light']]) assert.equal(recallRoom(account, theme), null)
  assert.equal(style.size, 0)
  assert.equal(recallRoom(7, 'light').tone, 'light')
  assert.deepEqual(['wall', 'wall-ink', 'ground', 'ground-ink', 'room-lit'].map((name) => style.get(`--${name}`)), ['#a08060', '#111111', '#eeeeee', '#222222', '0.80'])
  paintWall('#000000', '#ffffff')
  assert.deepEqual([style.get('--ground'), style.get('--ground-ink')], ['#000000', '#ffffff'])
})

test('the glass copies the book only when it looks at it, at the end of a movement, and when the screen turns', (t) => {
  t.after(() => { delete globalThis.window })
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let now = 1000
  t.mock.method(performance, 'now', () => now)
  const pass = (ms) => { now += ms; t.mock.timers.tick(ms) }
  const book = { width: 780, height: 1688 }
  let copies = 0
  Object.assign(globalThis, { window: globalThis, innerWidth: 390, innerHeight: 844, matchMedia: () => ({ matches: false }) })
  const pen = { drawImage: (from) => { if (from === book) copies += 1 }, getImageData: (_x, _y, width, height) => ({ data: new Uint8ClampedArray(4 * width * height) }) }
  globalThis.document = { hidden: false, getAnimations: () => [], createElement: () => ({ style: {}, getContext: () => pen, remove() {} }) }
  const bar = { offsetWidth: 100, isConnected: true, checkVisibility: () => true, dispatchEvent() {}, getBoundingClientRect: () => ({ left: 40, top: 40, right: 140, bottom: 86, width: 100, height: 46 }) }
  const app = { canvas: book, draw() {}, invalidate() {} }
  const stage = pictureStage(app, { append() {} }, () => [bar])
  app.draw()
  const before = copies
  for (let k = 0; k < 6; k += 1) { pass(16); app.draw() }
  assert.equal(copies, before)
  pass(150)
  assert.equal(copies, before + 1)
  pass(1000)
  assert.equal(copies, before + 1)
  app.draw()
  pass(16)
  app.draw()
  assert.equal(copies, before + 2)
  Object.assign(globalThis, { innerWidth: 844, innerHeight: 390 })
  app.draw()
  assert.equal(copies, before + 3)
  stage.end()
})
