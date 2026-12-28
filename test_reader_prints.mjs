import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  '../js/text.js': 'export class Numbers { constructor(meta) { this.meta = meta } page() { return "theirs" } }; export const plain = (text) => text',
  '../js/textbook.js': 'export const printOf = async () => "key"',
  '../js/icons.js': 'export const nameIt = () => {}',
  '../js/textmarks.js': 'export const notesOn = () => []',
  '../js/words.js': 'export const wordsUnder = () => ""',
  './realm.js': 'export const host = { account: 7 }',
  './store.js': 'export const getMade = async () => null',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
const sent = []
globalThis.location = { href: 'https://library.example/reader/' }
globalThis.window = globalThis
globalThis.Worker = class { constructor(address) { this.address = String(address) } postMessage(message) { sent.push(message) } }

const { printsOf, signsIn, valueOf, SIGNS } = await import('./babel/reader/prints.js')
const { repack } = await import('./babel/reader/repack.js')
const { asBefore } = await import('./babel/reader/numbers.js')
const { number, pageWith } = await import('./babel/reader/printed.js')
const { inner, printedAt, printedFrom, whole } = await import('./babel/reader/quote.js')
const { Numbers } = await import('../js/text.js').catch(() => import('fake:..%2Fjs%2Ftext.js'))

const WORDS = 'the harbour lay under slow rain and nobody came down to count the boats that evening because the ledger was already closed'.split(' ')
const prose = (n) => Array.from({ length: 60 }, (_, k) => WORDS[(n * 7 + k) % WORDS.length]).join(' ')
const upTo = (last, first = 1) => Array.from({ length: last - first + 1 }, (_, k) => first + k)

function book(chapters, { nav = '', ncx = '' } = {}) {
  const files = new Map(chapters.map((body, k) => [`OPS/c${k + 1}.xhtml`, `<html><head><title>c</title></head><body>${body}</body></html>`]))
  const items = [...files.keys()].map((name, k) => `<item id="i${k}" href="${name.slice(4)}" media-type="application/xhtml+xml"/>`).join('')
  files.set('META-INF/container.xml', '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
  files.set('OPS/book.opf', `<package><manifest>${items}<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest><spine toc="ncx">${chapters.map((_, k) => `<itemref idref="i${k}"/>`).join('')}</spine></package>`)
  files.set('OPS/nav.xhtml', `<html><body>${nav}</body></html>`)
  files.set('OPS/toc.ncx', `<ncx>${ncx}</ncx>`)
  return { names: [...files.keys()], text: async (name) => files.get(name) ?? null }
}
const inside = (mark, numbers) => numbers.map((n) => `<p>${prose(n)} ${mark(n)}${prose(n + 1)}</p>`).join('')
const textWith = (prints) => [...prints.changed.values()].join('\n')
const wordAfter = (prints, label) => {
  const text = textWith(prints)
  const at = [...text.matchAll(SIGNS)].find(([signs]) => signsIn(signs).some((k) => prints.labels[k] === label))
  return at && text.slice(at.index + at[0].length).split(' ')[0]
}

test('Roman and Arabic numbers are read, and words are not', () => {
  assert.deepEqual(['xiv', '14', 'IX', 'mild', 'iiii', ''].map((text) => valueOf(text)?.value ?? null), [14, 14, 9, null, null, null])
})

test('each usual sign of a printed page is found', async () => {
  const signs = {
    'epub:type': (n) => `<span epub:type="pagebreak" id="x${n}" title="${n}"/>`,
    role: (n) => `<span role="doc-pagebreak" id="x${n}" aria-label="Page ${n}"></span>`,
    class: (n) => `<span class="pagenum">[${n}]</span>`,
    name: (n) => `<a id="page_${n}"></a>`,
    'name with a prefix': (n) => `<a id="pagebreak-rw_${n}"/>`,
  }
  for (const [name, sign] of Object.entries(signs)) {
    const prints = await printsOf(book([inside(sign, upTo(12)), inside(sign, upTo(24, 13))]))
    assert.equal(prints?.labels.join(), upTo(24).join(), name)
    assert.equal(wordAfter(prints, '7'), prose(8).split(' ')[0], name)
  }
})

test('the list of pages of the publisher decides', async () => {
  const mark = (n) => `<a id="r${n * 3}"></a>`
  const nav = `<nav epub:type="page-list"><ol>${upTo(20).map((n) => `<li><a href="c1.xhtml#r${n * 3}">${n + 100}</a></li>`).join('')}</ol></nav>`
  const ncx = `<pageList>${upTo(20).map((n) => `<pageTarget value="${n}"><navLabel><text>Page ${n + 100}</text></navLabel><content src="c1.xhtml#r${n * 3}"/></pageTarget>`).join('')}</pageList>`
  for (const lists of [{ nav }, { ncx }]) {
    const prints = await printsOf(book([inside(mark, upTo(20))], lists))
    assert.deepEqual([prints.way, prints.labels[0], prints.labels.at(-1)], ['list', '101', '120'])
  }
})

test('false signs are refused', async () => {
  const pages = (sign, numbers = upTo(30)) => book([inside(sign, numbers)])
  const books = {
    'numbered paragraphs': book([upTo(200).map((n) => `<p id="p${n}">${prose(n)}</p>`).join('')]),
    'notes that begin again': book(upTo(6).map(() => inside((n) => `<a id="page${n}"></a>`, upTo(9)))),
    'few signs': pages((n) => `<a id="page${n}"></a>`, upTo(5)),
    'years': pages((n) => `<a id="page${1900 + n * 11}"></a>`),
    'the pages of a scan, counted from the first picture': pages((n) => `<a id="page${String(n).padStart(4, '0')}"></a>`),
    'pages that a converter counted': pages((n) => `<a id="p${n}"></a>`),
    'words between two signs': book([upTo(40).map((n) => `<p>the <a id="page${n}"></a>rain</p>`).join('')]),
    'nothing': book([upTo(30).map((n) => `<p>${prose(n)}</p>`).join('')]),
  }
  for (const [name, one] of Object.entries(books)) assert.equal(await printsOf(one), null, name)
})

test('the index of the book can refute its signs', async () => {
  const index = (by) => upTo(12).map((n) => `<p><a href="c1.xhtml#page${n}">${n + by}</a> rain</p>`).join('')
  const made = (by) => printsOf(book([inside((n) => `<a id="page${n}"></a>`, upTo(20)), index(by)]))
  assert.equal(await made(12), null)
  assert.equal((await made(0)).labels.length, 20)
})

test('a number that a browser hides leaves the text, and the words around it stay', async () => {
  const sign = (n) => `<span epub:type="pagebreak" id="page${n}" aria-labelledby="pg${n}"></span><span id="pg${n}" hidden="hidden">${n}</span>`
  const one = book([inside(sign, upTo(12))])
  const prints = await printsOf(one)
  const bare = (text) => text.replace(SIGNS, '').replace(/<[^>]*>/g, '').replace(/\s+/g, ' ')
  assert.equal(prints.taken, 12)
  assert.equal(bare(textWith(prints)), bare((await one.text('OPS/c1.xhtml')).replace(/hidden">\d+</g, 'hidden"><')))
  assert.equal(wordAfter(prints, '3'), prose(4).split(' ')[0])
})

test('a page that begins inside a word begins at the next word', async () => {
  const prints = await printsOf(book([upTo(12).map((n) => `<p>${prose(n)} har<a id="page${n}"></a>bour rain ${prose(n)}</p>`).join('')]))
  assert.equal(wordAfter(prints, '5'), 'rain')
})

test('a picture page that was moved gives its number to no other page', async () => {
  const sign = (n) => `<a id="page${n}"></a>`
  const prints = await printsOf(book([inside(sign, upTo(12)) + `${sign(9)}<figure><img src="a.png"/></figure>` + inside(sign, upTo(24, 13))]))
  assert.deepEqual(prints.labels, upTo(24).map(String))
})

test('a page before a heading belongs to the heading', async () => {
  const sign = (n) => `<span epub:type="pagebreak" title="${n}"></span>`
  const prints = await printsOf(book(upTo(12).map((n) => `${sign(n)}<h1>Tides</h1><p>${prose(n)}</p>`)))
  assert.equal(wordAfter(prints, '4'), 'Tides</h1><p>the'.replace('the', prose(4).split(' ')[0]))
})

function zipOf(files) {
  const [parts, list] = [[], []]
  const bytes = (size, value) => { const out = new Uint8Array(size); new DataView(out.buffer)[size === 2 ? 'setUint16' : 'setUint32'](0, value, true); return out }
  const join = (all) => Uint8Array.from(all.flatMap((part) => [...part]))
  let at = 0
  for (const [name, text] of Object.entries(files)) {
    const [title, data] = [name, text].map((one) => new TextEncoder().encode(one))
    const head = join([bytes(4, 0x04034b50), bytes(2, 20), bytes(2, 0), bytes(2, 0), bytes(4, 0), bytes(4, 0), bytes(4, data.length), bytes(4, data.length), bytes(2, title.length), bytes(2, 0), title, data])
    list.push(join([bytes(4, 0x02014b50), bytes(2, 20), bytes(2, 20), bytes(2, 0), bytes(2, 0), bytes(4, 0), bytes(4, 0), bytes(4, data.length), bytes(4, data.length), bytes(2, title.length), bytes(2, 0), bytes(2, 0), bytes(2, 0), bytes(2, 0), bytes(4, 0), bytes(4, at), title]))
    parts.push(head)
    at += head.length
  }
  const directory = join(list)
  return join([...parts, directory, bytes(4, 0x06054b50), bytes(2, 0), bytes(2, 0), bytes(2, list.length), bytes(2, list.length), bytes(4, directory.length), bytes(4, at), bytes(2, 0)])
}

function readZip(bytes) {
  const view = new DataView(bytes.buffer)
  let at = view.getUint32(bytes.length - 6, true)
  const found = {}
  for (let k = view.getUint16(bytes.length - 12, true); k > 0; k -= 1) {
    const [size, length, from] = [view.getUint32(at + 20, true), view.getUint16(at + 28, true), view.getUint32(at + 42, true)]
    const start = from + 30 + view.getUint16(from + 26, true) + view.getUint16(from + 28, true)
    found[new TextDecoder().decode(bytes.subarray(at + 46, at + 46 + length))] = new TextDecoder().decode(bytes.subarray(start, start + size))
    at += 46 + length
  }
  return found
}

test('a changed file goes into the archive, and the others stay', () => {
  const files = { mimetype: 'application/epub+zip', 'OPS/a.xhtml': 'the rain', 'OPS/é.xhtml': 'the quay' }
  const made = repack(zipOf(files), new Map([['OPS/é.xhtml', 'the quay \u{100000}lay']]))
  assert.deepEqual(readZip(made), { ...files, 'OPS/é.xhtml': 'the quay \u{100000}lay' })
})

test('a printed number leads to the page on which it begins', () => {
  const labels = ['', '', 'vii', 'viii–ix', '1–2', '2–3', '3', '3–6', '8']
  assert.deepEqual(['vii', 'IX', '1', '2', '3', '5', '7', '8', '99', 'x'].map((name) => pageWith(labels, name)), [3, 4, 5, 5, 6, 8, 8, 9, 9, 4])
  assert.equal(pageWith([...labels].reverse(), '3', true), 4)
  assert.equal(pageWith(labels, 'rain'), null)
  const meta = { text: { prints: 1 }, nums: { labels } }
  assert.deepEqual([new Numbers(meta).page('5'), new Numbers({ ...meta, text: {} }).page('5')], [8, 'theirs'])
})

test('the names of the pages come with the book', () => {
  const made = {}
  number(made, { map: { prints: { labels: ['1', '2'] } } })
  assert.deepEqual(made.nums, { v: 1, labels: ['1', '2'] })
  number(made, null)
  assert.deepEqual(made.nums.labels, ['1', '2'])
})

test('a book with an older record is first set as before', async () => {
  const setter = new window.Worker('https://library.example/reader/js/type/worker.js')
  assert.match(setter.address, /\/setter\.js$/)
  setter.postMessage({ key: 'key' })
  await asBefore(new Blob(['x']), () => setter.postMessage({ key: 'key' }))
  setter.postMessage({ pictured: 1 })
  assert.deepEqual(sent, [{ key: 'key', withPrints: true }, { key: 'key', withPrints: false }, { pictured: 1 }])
  assert.equal(new window.Worker('https://library.example/reader/vendor/pdf.worker.mjs').address, 'https://library.example/reader/vendor/pdf.worker.mjs')
})

test('picked words get the page on which they stand, also inside a line', () => {
  const prints = { labels: ['104–106'], begins: [[1, 0.4, 0.5, '105'], [1, 0.8, 0, '106']] }
  const at = (v, u) => printedAt(prints, 1, v, u)
  assert.deepEqual([at(0.2, 0.9), at(0.401, 0.3), at(0.401, 0.6), at(0.42, 0.1), at(0.8, 0.1)], ['104', '104', '105', '105', '106'])
  assert.equal(printedFrom(prints, 1, { v: 0.4, u: 0.1 }, { v: 0.9, u: 0.2 }), '104–106')
  assert.equal(printedFrom(prints, 1, { v: 0.5, u: 0.1 }, { v: 0.6, u: 0.2 }), '105')
  assert.equal(whole(['the har-', 'bour in 1980-', '1990']), 'the harbour in 1980- 1990')
  assert.equal(inner('the “quiet” quay'), 'the ‘quiet’ quay')
})
