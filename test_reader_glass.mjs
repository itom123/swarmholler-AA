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
const { openFromButtons, shade } = await import(new URL('reader-glass/setting.ts', SRC))
const { followPress } = await import(new URL('reader-glass/press.ts', SRC))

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

function parts(dataset, opener) {
  const part = () => ({ dataset: {}, hidden: false, offsetLeft: 600, offsetTop: 60, offsetWidth: 350, offsetHeight: 400, style: { set: {}, setProperty(name, value) { this.set[name] = value } } })
  const shown = { panel: part(), 'light-pop': part() }
  globalThis.document = { body: { dataset }, getElementById: (id) => shown[id] ?? null, querySelector: () => opener }
  return shown
}

test('every part of the reader has the tone of the page', () => {
  for (const [dataset, tone] of [[{ theme: 'light' }, 'light'], [{ theme: 'light', night: '' }, 'dark'], [{ theme: 'dark' }, 'dark']]) {
    const { panel } = parts(dataset, null)
    shade()
    assert.deepEqual(panel.dataset, { theme: tone, glassSkip: '' })
  }
})

test('a panel opens from its button, once each time it opens', () => {
  const button = { box: { left: 900, top: 10, width: 40, height: 40 }, getBoundingClientRect() { return this.box } }
  const shown = parts({ theme: 'light' }, button)
  const place = ({ style }) => [style.set['--from-x'], style.set['--from-y']]
  openFromButtons()
  assert.deepEqual(place(shown.panel), ['320px', '0px'])
  button.box = { left: 700, top: 200, width: 40, height: 40 }
  openFromButtons()
  assert.deepEqual(place(shown.panel), ['320px', '0px'])
  shown.panel.hidden = true
  openFromButtons()
  shown.panel.hidden = false
  openFromButtons()
  assert.deepEqual([place(shown.panel), place(shown['light-pop'])], [['120px', '160px'], ['320px', '0px']])
})
