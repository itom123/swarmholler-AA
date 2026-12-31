import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  '../js/text.js': 'export const boxes = (words, a, b) => w.boxes(words, a, b)',
  './forms.js': 'export const isPages = (id) => id.endsWith(".pages")',
  './printed.js': 'export const editionOf = () => 2',
  './realm.js': 'export const host = { outside: (address) => w.said.push(`outside ${address}`) }',
  './slip.js': 'export const isOpen = () => false',
  './store.js': 'export const getMade = async () => null',
  './xray.js': 'export const xray = { linksOn: () => w.names ?? [] }',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
const node = () => ({ classList: Object.assign(new Set(), { remove(name) { this.delete(name) }, contains(name) { return this.has(name) } }), setAttribute() {}, append(child) { this.firstChild = child } })
globalThis.document = { createElementNS: node, body: { append() {} } }
globalThis.window = { addEventListener() {} }
globalThis.requestAnimationFrame = () => 0
globalThis.cancelAnimationFrame = () => {}

const { byBlock, fromContents, fromPdf, fromText, isFor, spotsOf, under, webAddress } = await import('./babel/reader/anchors.js')
const { lettersIn, tagger, trace } = await import('./babel/reader/trail.js')
const { manuscript } = await import('./babel/reader/manuscript.js')
const { connect } = await import('./babel/reader/links.js')

const wait = (ms) => new Promise((done) => { setTimeout(done, ms) })
const plain = (text) => text.replace(/&amp;/g, '&')

function wordsOf(lines, { x = 0.1, each = 0.01 } = {}) {
  const words = { str: '', xs: [], xe: [], lines: [] }
  lines.forEach((line, k) => {
    const [text, base] = Array.isArray(line) ? line : [line, 0.1 + 0.05 * k]
    const a = words.str.length
    for (let i = 0; i <= text.length; i += 1) { words.xs.push(x + i * each); words.xe.push(x + (i + 1) * each) }
    words.str += `${text}\n`
    words.lines.push({ a, b: a + text.length, x0: x, x1: x + text.length * each, y0: base - 0.02, y1: base + 0.005, base, h: 0.025 })
  })
  return words
}
const boxes = (words, a, b) => words.lines.flatMap((line) => {
  const [i, j] = [Math.max(a, line.a), Math.min(b, line.b)]
  return i < j ? [{ x0: words.xs[i], x1: words.xe[j - 1], y0: line.y0, y1: line.y1 }] : []
})
const readBack = (words, box) => { const line = words.lines.find(({ y0 }) => y0 === box.y0); return [...words.str].slice(line.a, line.b).filter((_, k) => words.xs[line.a + k] >= box.x0 - 1e-9 && words.xe[line.a + k] <= box.x1 + 1e-9).join('') }

test('only addresses of the web and of a mailbox lead outside', () => {
  const safe = { 'https://example.org/a b': 'https://example.org/a%20b', '//example.org/x': 'https://example.org/x', ' http://example.org ': 'http://example.org/', 'mailto:a@example.org': 'mailto:a@example.org' }
  for (const [address, wanted] of Object.entries(safe)) assert.equal(webAddress(address), wanted)
  for (const address of ['javascript:alert(1)', 'file:///C:/x', 'C:\\books\\x.htm', 'data:text/html,x', 'chapter03.html', 'http://', 'mailto:', '', 'kindle:embed:1']) assert.equal(webAddress(address), null, address)
})

test('a link of a PDF keeps its place, also on a page of another shape', () => {
  const sheet = { width: 400, height: 600, place: 400 / 600, toView: (x, y) => [x, 600 - y] }
  const [link] = fromPdf([{ subtype: 'Link', rect: [40, 540, 80, 570], dest: 'here' }], sheet)
  assert.deepEqual(link, { boxes: [{ x0: 0.1, x1: 0.2, y0: 0.05, y1: 0.1 }], dest: 'here' })
  const [wide] = fromPdf([{ subtype: 'Link', rect: [0, 0, 400, 60], dest: 'here' }], { ...sheet, place: 400 / 1200 })
  assert.deepEqual([wide.boxes[0].y0, wide.boxes[0].y1], [0.7, 0.75])
  const quads = [40, 570, 80, 570, 40, 540, 80, 540, 20, 530, 60, 530, 20, 500, 60, 500]
  assert.equal(fromPdf([{ subtype: 'Link', rect: [20, 500, 80, 570], quadPoints: quads, dest: 'here' }], sheet)[0].boxes.length, 2)
})

test('dead, hidden and page-wide links of a PDF are no links', () => {
  const sheet = { width: 400, height: 600, place: 400 / 600, toView: (x, y) => [x, 600 - y] }
  const rect = [40, 540, 80, 570]
  const none = [{ subtype: 'Link', rect }, { subtype: 'Link', rect, url: 'javascript:x()' }, { subtype: 'Widget', rect, dest: 'x' }, { subtype: 'Link', rect: [0, 0, 400, 600], url: 'https://example.org' }, { subtype: 'Link', rect: [40, 540, 40, 570], dest: 'x' }]
  assert.deepEqual(fromPdf(none, sheet), [])
})

function epub(bodies) {
  const files = new Map(bodies.map((body, k) => [`OPS/c${k + 1}.xhtml`, `<html><head><title>c</title></head><body>${body}</body></html>`]))
  files.set('META-INF/container.xml', '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
  files.set('OPS/book.opf', `<package><manifest>${bodies.map((_, k) => `<item id="i${k}" href="c${k + 1}.xhtml" media-type="application/xhtml+xml"/>`).join('')}</manifest><spine>${bodies.map((_, k) => `<itemref idref="i${k}"/>`).join('')}</spine></package>`)
  return { names: [...files.keys()], text: async (name) => files.get(name) ?? null }
}

function storyFrom(sources) {
  const blocks = []
  for (const source of sources) {
    const open = []
    for (const [, close, tag, rest, text] of source.slice(source.indexOf('<body')).matchAll(/<(\/?)(\w+)([^>]*)>|([^<]+)/g)) {
      if (text !== undefined) { if (text.trim()) blocks.at(-1).runs.push({ t: plain(text), l: open.findLast(({ code }) => code)?.code }) } else if (close) open.pop()
      else {
        if (/^(?:p|h1|li)$/.test(tag)) blocks.push({ k: 'p', runs: [] })
        if (!/\/$/.test(rest)) open.push({ tag, code: /xml:lang="(z\d+)"/.exec(rest)?.[1] })
      }
    }
  }
  return { blocks, notes: new Map() }
}

async function traced(bodies, change = (story) => story) {
  const { files, tag } = tagger(plain)
  const { changed } = await manuscript(epub(bodies), 0, 2, tag)
  return trace(change(storyFrom([...changed.values()])), files)
}

test('each link of an EPUB leads from its words to the place of its target', async () => {
  const { links, lengths } = await traced([
    '<h1 id="top">The Quay</h1><p>See <a href="c2.xhtml#two">the <i>second</i> harbour</a> and <a href="https://example.org/tide?a=1&amp;b=2">the tide</a>.</p>',
    '<p>Before it.</p><p>Here <span id="two"/>lies the harbour, <a href="c1.xhtml">as said</a>.</p>',
  ])
  assert.deepEqual(links.map(({ block, at, words, to }) => [block, at, words, to]), [
    [1, 3, 'thesecondharbour', [3, 4]],
    [1, 22, 'thetide', 'https://example.org/tide?a=1&b=2'],
    [3, 18, 'assaid', [0, 0]],
  ])
  assert.deepEqual(lengths, [7, 29, 8, 24])
})

test('the marks of the tracer replace the language of an element and add no word', async () => {
  const { tag } = tagger(plain)
  const body = '<p lang="de" xml:lang="de">Eins <a href="#x">zwei</a></p><p id="x">drei &amp; vier</p>'
  const text = (html) => html.replace(/<[^>]*>/g, '')
  const made = [...(await manuscript(epub([body]), 0, 2, tag)).changed.values()][0]
  assert.doesNotMatch(made, /lang="de"/)
  assert.match(made, /<a xml:lang="z\d+" href="#x">/)
  assert.ok(text(made).includes(text(body)))
})

test('a link whose target or words the book does not show is left out', async () => {
  const bodies = ['<p>One <a href="c9.xhtml">two</a> <a href="c2.xhtml#gone">three</a> <a href="kindle:1">four</a></p>', '<p id="gone">Contents</p>']
  const { links } = await traced(bodies, ({ blocks, notes }) => ({ blocks: blocks.slice(0, 1), notes }))
  assert.deepEqual(links, [])
})

test('the words of a link are found on the page, over a broken word, a note number and an equal number beside it', () => {
  const words = wordsOf(['12, see the light-7', 'house and 112, 12.'])
  const rows = [5, 0, 40, 300, 60, 5, 13, 40, 300, 90]
  const links = byBlock([{ block: 5, at: 8, words: 'Lighthouse', to: [9, 0] }, { block: 5, at: 24, words: '12', to: [9, 5] }, { block: 7, at: 0, words: 'none', to: [1, 1] }])
  const found = fromText(rows, words, links, { boxes, width: 400, height: 600 })
  assert.deepEqual(found.map((link) => link.boxes.map((box) => readBack(words, box))), [['12']])
  const joined = wordsOf(['12, see the light-', 'house and 112, 12.'])
  assert.deepEqual(fromText(rows, joined, links, { boxes, width: 400, height: 600 }).map((link) => link.boxes.map((box) => readBack(joined, box))), [['light-', 'house'], ['12']])
})

test('a link that goes over the page shows its part on each page', () => {
  const links = byBlock([{ block: 1, at: 7, words: 'harbourlight', to: [2, 0] }])
  const sheet = { boxes, width: 400, height: 600 }
  const [first, second] = [wordsOf(['see the harbour']), wordsOf(['light and sea'])]
  assert.equal(readBack(first, fromText([1, 0, 40, 300, 60], first, byBlock([{ block: 1, at: 6, words: 'harbourlight', to: [2, 0] }]), sheet)[0].boxes[0]), 'harbour')
  assert.equal(readBack(second, fromText([1, 14, 40, 300, 60], second, links, sheet)[0].boxes[0]), 'light')
})

test('in a table only words that stand there once are a link', () => {
  const links = byBlock([{ block: 1, at: 0, words: '12', isTable: true, to: [2, 0] }, { block: 1, at: 2, words: 'Quay', isTable: true, to: [3, 0] }])
  const words = wordsOf(['12 Quay 12'])
  assert.deepEqual(fromText([1, 0, 40, 300, 60], words, links, { boxes, width: 400, height: 600 }).map(({ place }) => place), [[3, 0]])
})

test('a place in the text leads to its page, and the opening of a chapter to the page that it opens', () => {
  const map = { lines: [[], [4, 0, 0, 0, 300, 4, 50, 0, 0, 330], [4, 90, 0, 0, 60], [7, 0, 0, 0, 120]], places: [-1, 0, 3, 0, 4, 90, 6, 0] }
  const spot = spotsOf(map, 600)
  assert.deepEqual([[4, 0], [4, 60], [4, 95], [6, 0], [7, 3]].map((place) => spot(place).page), [2, 2, 3, 4, 4])
  assert.equal(spot([-1000, 0]), null)
  assert.ok(isFor(map, [0, 0, 0, 5, 120, 0, 8, 9]))
  assert.ok(!isFor(map, [0, 0, 0, 5, 60]))
})

test('a contents page leads to its chapters, over long titles and lines that are not listed', () => {
  const outline = [{ title: 'Preface', page: 7 }, { title: '1 The Quay and the Rain', page: 9 }, { title: 'Not shown', page: 11 }, { title: '2 The Lantern', page: 30 }]
  const page = wordsOf(['Contents', 'Preface vii', '1 The Quay', 'and the Rain 1', 'A line of its own', '2 The Lantern 22'])
  assert.deepEqual(fromContents(page, outline).map((link) => [link.page, link.boxes.length]), [[7, 1], [9, 2], [30, 1]])
  assert.deepEqual(fromContents(wordsOf(['Preface', 'It rained at the quay.']), outline), [])
  assert.deepEqual(fromContents(wordsOf(['1 9', '2 30']), [{ title: '1', page: 9 }, { title: '2', page: 30 }], { isOurs: true }).map(({ page }) => page), [9, 30])
})

test('the nearest link within reach answers, and the smaller one of two that lie on each other', () => {
  const link = (x0, x1, name) => ({ name, boxes: [{ x0, x1, y0: 0.1, y1: 0.12 }] })
  const links = [link(0.1, 0.2, 'one'), link(0.22, 0.3, 'two'), link(0.1, 0.5, 'wide')]
  const at = (u, slack) => under(links, [u, 0.11], { across: 400, down: 600, slack })?.name
  assert.deepEqual([at(0.15, 0), at(0.25, 0), at(0.4, 0), at(0.55, 0), at(0.55, 30)], ['one', 'two', 'wide', undefined, 'wide'])
})

test('letters count as the typesetter counts them', () => {
  assert.equal(lettersIn('Zoe\u0308’s 2nd—(quay)'), 'Zoës2ndquay')
  assert.equal(lettersIn('𠮷野').length, 2)
})

async function reading({ notes = [], tool = null, turnAt = () => 0, s = 5 } = {}) {
  const said = []
  globalThis.w = { said, boxes }
  const reader = {
    said, visit: 1, isOpen: true, phase: 'reading', tool, fan: null, flights: [], zoomed: false, s, side: 1, finger: null, jumpLanded: null, pointers: new Map(), hover: { target: 0 }, outline: [],
    meta: { id: 'book', pages: 99, pageW: 400, pageH: 600 }, d: { Wp: 4, Hp: 6 }, root: { scale: { x: 1 } }, worldPerPx: () => 0.01, turnAt,
    doc: { getPage: async () => ({ getAnnotations: async () => notes, getViewport: () => ({ width: 400, height: 600, convertToViewportPoint: (x, y) => [x, 600 - y] }) }), getDestination: async (name) => (name === 'gone' ? null : [{ num: 1 }, { name: 'Fit' }]), getPageIndex: async () => 39 },
    spreadPages: () => ({ left: 10, right: 11 }), spreadWith: (page) => page >> 1, spot: () => null, pickFlag: () => null, __proto__: { startDrag: () => true },
    hitPage: (x, y) => ({ page: 11, u: x / 400, v: y / 600 }), pagePx: (_page, u, v) => [400 * u, 600 * v],
    goToPage(page) { const to = page >> 1; if (reader.finger?.s === to) return reader.returnToFinger(); reader.finger ??= { s: reader.s, side: 1 }; reader.s = to; said.push(`page ${page}`) },
    returnToFinger() { said.push(`back to ${reader.finger.s}`); reader.s = reader.finger.s; reader.finger = null },
    syncFinger() {}, lookAt() {}, readText() {}, close() {}, onSpreadChanged() {}, mouseHover() {}, pointerMove() {}, pointerUp() {},
    pointerDown() { said.push(reader.startDrag() ? 'the edge is taken' : 'down') }, tap: () => said.push('tap as before'),
  }
  const app = { reader, draw() {}, ui: { pokeChrome() {} }, clearPeek() {}, canvas: { style: {}, addEventListener() {} } }
  connect(app)
  reader.readText()
  await wait(20)
  return { reader, said, app }
}
const noted = (more, x = 100) => ({ subtype: 'Link', rect: [x, 480, x + 40, 500], ...more })

test('a tap on a link goes to its page, a tap beside it does what it did before', async () => {
  const { reader, said } = await reading({ notes: [noted({ dest: 'here' })] })
  reader.tap(300, 110, 'mouse')
  reader.tap(110, 110, 'mouse')
  reader.tap(110, 110, 'mouse')
  await wait(220)
  assert.deepEqual(said, ['tap as before', 'page 40'])
})

test('a tap on a name opens its card and turns no page, and the links of the book still work', async () => {
  const { reader, said } = await reading({ notes: [noted({ dest: 'here' })] })
  globalThis.w.names = [{ boxes: [{ x0: 0.5, x1: 0.6, y0: 0.5, y1: 0.55 }], open: (spot) => said.push(`card at ${spot.map(Math.round)}`) }]
  reader.tap(210, 315, 'mouse')
  await wait(480)
  reader.tap(110, 110, 'mouse')
  await wait(220)
  reader.leap(41)
  assert.deepEqual(said, ['card at 220,330,30', 'page 40', 'page 41'])
})

test('an address outside only asks', async () => {
  const { reader, said } = await reading({ notes: [noted({ url: 'https://example.org/' })] })
  reader.tap(110, 110, 'touch')
  await wait(220)
  assert.deepEqual(said, ['outside https://example.org/'])
})

test('a link without a target gives the tap back', async () => {
  const { reader, said } = await reading({ notes: [noted({ dest: 'gone' })] })
  reader.tap(110, 110, 'mouse')
  await wait(220)
  await wait(300)
  reader.tap(110, 110, 'mouse')
  assert.deepEqual(said, ['tap as before', 'tap as before'])
})

test('a finger may miss a link by a little, but not where a tap turns the page, and a mouse never', async () => {
  const beside = 152
  const answers = async (type, turnAt) => { const { reader, said } = await reading({ notes: [noted({ dest: 'here' })], turnAt }); reader.tap(beside, 110, type); await wait(200); return said }
  assert.deepEqual(await answers('touch'), ['page 40'])
  assert.deepEqual(await answers('touch', () => 1), ['tap as before'])
  assert.deepEqual(await answers('mouse'), ['tap as before'])
})

test('a link at the edge of the page does not lift the page, and a tool in hand draws over links', async () => {
  const { reader, said, app } = await reading({ notes: [noted({ dest: 'here' }, 340)] })
  const event = { clientX: 350, clientY: 110, pointerType: 'mouse', pointerId: 1 }
  reader.pointerDown(event)
  reader.pointerDown({ ...event, clientX: 330 })
  reader.hover.target = 1
  reader.mouseHover(350, 110)
  assert.deepEqual([said, reader.hover.target, app.canvas.style.cursor], [['down', 'the edge is taken'], 0, 'pointer'])
  const drawing = await reading({ notes: [noted({ dest: 'here' })], tool: 'pen' })
  drawing.reader.tap(110, 110, 'mouse')
  assert.deepEqual(drawing.said, ['tap as before'])
})

test('Back leads to the page with the link first, and then to the place before it', async () => {
  const { reader, said } = await reading({ notes: [noted({ dest: 'here' })], s: 30 })
  reader.finger = { s: 3, side: 0 }
  reader.tap(110, 110, 'mouse')
  await wait(200)
  assert.deepEqual([reader.s, reader.finger.s], [20, 30])
  reader.returnToFinger()
  assert.deepEqual([reader.s, reader.finger.s], [30, 3])
  reader.returnToFinger()
  assert.deepEqual([reader.s, reader.finger], [3, null])
  assert.deepEqual(said, ['page 40', 'back to 30', 'back to 3'])
})
