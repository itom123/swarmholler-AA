import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const SRC = new URL('./babel/frontend/src/library/', import.meta.url)
const { FOLD_AT, layOut, readingIn, sheetWidth, ZOOM_CLOSE, ZOOM_MOST, zoomed } = await import(new URL('notebook-layout.ts', SRC))
const { draw, drawingOf, forDarkPages, isLikeInk, turned } = await import(new URL('ink.ts', SRC))

const page = (screens, wide = 1620, screen = 2160) => ({ template: '', left: -wide / 2, top: 0, wide, high: screens * screen, screen })

test('all pages have one width, their own length, and stand in order from one line', () => {
  const pages = [1, 2, 1.5, 1, 1, 3, 1, 1, 1, 1, 1].map((screens) => page(screens))
  const { boxes, height } = layOut(pages, 1300)
  assert.equal(new Set(boxes.map(({ width }) => width)).size, 1)
  const row = boxes.filter(({ top }) => top === 0)
  assert.ok(row.length > 4 && row.length < pages.length)
  assert.deepEqual(row.map(({ left }) => left), row.map(({ left }) => left).toSorted((a, b) => a - b))
  assert.ok(Math.abs(boxes[1].height / boxes[0].height - 2) < 1e-9)
  assert.ok(boxes[row.length].top > Math.max(...row.map((box) => box.height)))
  assert.equal(height, Math.max(...boxes.map((box) => box.top + box.height)))
  for (const { left, width } of boxes) assert.ok(left >= 0 && left + width <= 1300.001)
})

test('only a very long page is folded, and it does not push the others away', () => {
  const { boxes } = layOut([page(1), page(FOLD_AT - 0.1), page(22)], 1300)
  assert.deepEqual(boxes.map(({ isFolded }) => isFolded), [false, false, true])
  assert.ok(Math.abs(boxes[2].height / boxes[0].height - FOLD_AT) < 1e-9)
})

test('a phone, a small window and a notebook with one page have room', () => {
  for (const room of [320, 390, 700, 1024, 2600]) {
    for (const count of [1, 2, 71]) {
      const { boxes } = layOut(Array.from({ length: count }, () => page(1)), room)
      for (const { left, width } of boxes) assert.ok(left >= -0.001 && left + width <= room + 0.001 && width >= 90, `${room} ${count}`)
    }
    const view = readingIn(room, 800)
    assert.ok(view.width <= room && view.gap > 0)
    assert.ok(sheetWidth(page(1, 820, 1458), view) <= 558)
  }
})

test('zoom stays between the whole page and its limit, and a small rest goes away', () => {
  assert.deepEqual([0.2, 1, 1.05, 1.07, ZOOM_CLOSE, 99].map(zoomed), [1, 1, 1, 1.07, ZOOM_CLOSE, ZOOM_MOST])
})

function paper() {
  const said = []
  globalThis.Path2D = class {
    lines = 0
    moveTo() {}
    lineTo(x, y) { this.lines += 1; this.last = [x, y] }
  }
  const pen = new Proxy({}, {
    get: (kept, name) => kept[name] ?? (name === 'measureText' ? (text) => ({ width: text.length * 10 }) : (...given) => { said.push([name, ...given, pen.strokeStyle ?? '', pen.lineWidth ?? 0]) }),
    set: (kept, name, value) => { kept[name] = value; return true },
  })
  return { said, canvas: { width: 1620, height: 2160, getContext: () => pen } }
}

const whole = (strokes, more = {}) => ({ old: false, rows: [], lit: [], strokes, ...more })

test('a page is drawn with its paper, highlighters below, then type, then ink', () => {
  const { said, canvas } = paper()
  const drawing = drawingOf(whole([[17, '#000000', [0, 800, 32, 80, 0, 32]], [18, '#7d7d7d', [0, 800, 240, 800, 0, 240]]], { rows: [[-576, 300, 32.5, 'plain', 'typed', 60]] }))
  draw(canvas, { ...page(1), template: 'lines small' }, drawing, 0, 2160)
  const order = said.map(([name]) => name).filter((name) => ['fillRect', 'fillText', 'stroke'].includes(name))
  assert.deepEqual([...new Set(order)], ['fillRect', 'stroke', 'fillText'])
  const strokes = said.filter(([name]) => name === 'stroke')
  assert.deepEqual(strokes.map((one) => one.at(-2)), ['rgb(178 178 184 / 0.62)', '#000000'])
  assert.deepEqual(said.find(([name]) => name === 'scale').slice(1, 3), [1.2, 1])
})

test('a picture lies on the paper and below highlighters and ink, in its corners and with its part of the file', () => {
  const { said, canvas } = paper()
  const picture = { light: 'light', dark: 'dark', wide: 200, high: 100 }
  const placed = [{ picture, corners: [100, 200, 500, 200, 100, 400], part: [0.25, 0, 0.75, 1] }]
  const drawing = drawingOf(whole([[17, '#000000', [0, 800, 32, 80, 0, 32]]], { placed }))
  for (const [isDark, image] of [[false, 'light'], [true, 'dark']]) {
    said.length = 0
    draw(canvas, { ...page(1), template: 'lines small' }, drawing, 0, 2160, isDark)
    const order = said.map(([name]) => name).filter((name) => ['fillRect', 'drawImage', 'stroke'].includes(name))
    assert.deepEqual([...new Set(order)], ['fillRect', 'drawImage', 'stroke'])
    assert.deepEqual(said.find(([name]) => name === 'transform').slice(1, 7), [400, 0, 0, 200, 100, 200])
    assert.deepEqual(said.find(([name]) => name === 'drawImage').slice(1, 10), [image, 50, 0, 100, 100, 0, 0, 1, 1])
  }
  said.length = 0
  draw(canvas, page(5), drawing, 500, 1200)
  assert.ok(!said.some(([name]) => name === 'drawImage'))
})

test('a picture whose file is not here yet keeps its place', () => {
  const { said, canvas } = paper()
  draw(canvas, page(1), drawingOf(whole([], { placed: [{ picture: null, corners: [0, 0, 9, 0, 0, 9], part: [0, 0, 1, 1] }] })), 0, 2160)
  assert.deepEqual(said.filter(([name]) => name === 'fillRect').map((one) => one.slice(1, 5)), [[0, 0, 1, 1]])
})

test('on dark pages a photo keeps its colours, and a sign without a ground turns like ink', () => {
  const photo = new Uint8ClampedArray([200, 120, 60, 255])
  forDarkPages(photo)
  const shown = turned([...photo.slice(0, 3)])
  for (const [k, value] of [200, 120, 60].entries()) assert.ok(Math.abs(shown[k] - value * 0.86) < 2, `${shown}`)
  assert.equal(isLikeInk(new Uint8ClampedArray([0, 0, 0, 255, 0, 0, 0, 0])), true)
  assert.equal(isLikeInk(new Uint8ClampedArray([9, 9, 9, 255, 0, 0, 0, 255])), false)
})

test('ink outside the part that is drawn costs nothing', () => {
  const { said, canvas } = paper()
  const drawing = drawingOf(whole([[17, '#000000', [0, 8 * 9000, 32, 80, 0, 32]]]))
  draw(canvas, page(5), drawing, 0, 720)
  assert.equal(said.filter(([name]) => name === 'stroke').length, 0)
  draw(canvas, page(5), drawing, 8900, 9620)
  assert.equal(said.filter(([name]) => name === 'stroke').length, 1)
})

test('the light drawing and the whole drawing of a stroke stand at the same place', () => {
  const ends = [{ rows: [], lit: [], strokes: [[17, '#000000', 4, [-100, 200, 50, 60]]] }, whole([[17, '#000000', [-800, 1600, 32, 400, 480, 32]]])].map((said) => {
    const paths = []
    const [mark] = drawingOf(said).marks
    const line = { moveTo() {}, lineTo: (x, y) => paths.push([x, y]) }
    mark.run(() => line)
    return [paths.at(-1), mark.high, mark.low]
  })
  assert.deepEqual(ends[0], [[-50, 260], 196, 264])
  assert.deepEqual(ends[1], ends[0])
})

test('the reader and the library page have the same rule for the colours of highlighters', () => {
  const [one, other] = ['./babel/reader/lights.js', './babel/frontend/src/library/lights.js'].map((path) => readFileSync(new URL(path, import.meta.url), 'utf8'))
  assert.equal(one, other)
})
