import { test } from 'node:test'
import assert from 'node:assert/strict'
import { blocksOf, chain, cutAt, inOrder, isReadable, languageOf, moveLines, pieceOf, sentencesIn, sharesOf } from './babel/reader/flow.js'
import { HIGH, page } from './tools/made_up_page.mjs'

const texts = (rows, how) => blocksOf(page(rows, how)).map(({ text }) => text)
const LONG = ['The harbour was quiet that evening and the boats lay', 'side by side along the wall, while the water moved a', 'little under them and the lamps were lit one by one.']
const NEXT = ['Nobody came down to the quay before the bell of the', 'church had rung, and then the whole town seemed to', 'stand there and to wait for the first ship to come.']

test('sentences end where a reader would end them', () => {
  const cut = (text) => sentencesIn(text).map(([from, to]) => text.slice(from, to))
  assert.deepEqual(cut('It was late. He left. Why?'), ['It was late.', 'He left.', 'Why?'])
  assert.deepEqual(cut('Dr. Smith met J. K. Brown at 3.5 km, cf. Fig. 4. He left.'), ['Dr. Smith met J. K. Brown at 3.5 km, cf. Fig. 4.', 'He left.'])
  assert.deepEqual(cut('“It is late.” She left.12 Then rain came.'), ['“It is late.”', 'She left.12', 'Then rain came.'])
  assert.deepEqual(cut('天黑了。他走了！“谁？”'), ['天黑了。', '他走了！', '“谁？”'])
  assert.deepEqual(cut(''), [])
})

test('lines become paragraphs, by the space above them or by their first line', () => {
  assert.deepEqual(texts([...LONG, ...NEXT.map((text, k) => ({ text, base: 0.22 + 0.022 * k }))]), [LONG.join(' '), NEXT.join(' ')])
  const [first, ...rest] = NEXT
  assert.deepEqual(texts([...LONG, { text: first, x0: 0.14 }, ...rest]), [LONG.join(' '), NEXT.join(' ')])
})

test('two columns are read one after the other', () => {
  const side = (rows, x0, x1) => rows.map((text, k) => ({ text, x0, x1, base: 0.12 + 0.022 * k }))
  assert.deepEqual(texts([...side(LONG, 0.08, 0.47), ...side(NEXT, 0.53, 0.92)]), [LONG.join(' '), NEXT.join(' ')])
})

test('a word that was cut at the end of a line is one word again', () => {
  assert.equal(texts(['The harbour was quiet that evening and the har-', 'bour lay still.'])[0], 'The harbour was quiet that evening and the harbour lay still.')
})

test('a heading, running text and a footnote are told apart', () => {
  const note = { h: 0.011 }
  const blocks = blocksOf(page([{ text: 'The Harbour', x0: 0.35, x1: 0.65, h: 0.026, base: 0.1 }, ...LONG.map((text, k) => ({ text, base: 0.18 + 0.022 * k })), ...NEXT.map((text, k) => ({ text, base: 0.246 + 0.022 * k })), { ...note, text: '1. See the older book about this harbour and its lamps.', base: 0.9 }]))
  assert.deepEqual(blocks.map(({ kind }) => kind), ['head', 'body', 'note'])
})

test('page numbers, formulas, code and unreadable scans stay as they are', () => {
  for (const text of ['12', 'x = 3 + 4y - 2(z)', '~~ |] *7 #$ ;; 0q', 'for (let i = 0; i < n; i += 1) { a[i] = b[i] }']) assert.deepEqual(texts([{ text, base: 0.5, x1: 0.4 }]), [], text)
  assert.equal(isReadable('A sentence that everybody can read.'), true)
})

test('years in brackets do not make a line of a book list program code', () => {
  assert.equal(isReadable('Lund, P. (1923[1871^75]) Lamps and Boats, ed. A. Berg and'), true)
  assert.equal(isReadable('grid(1923)[1871] = lamps[boats] + wall(town)'), false)
})

test('a number alone in the last line of an entry stays with the full line above it', () => {
  const rows = [...LONG, ...NEXT, 'Lund, P. (1923) The Lamps of the Northern Harbour, and', { text: 'of the boats that came back, told again in Berg (ed.)', x0: 0.13 }, { text: '1931.', x0: 0.13, x1: 0.2 }]
  assert.match(texts(rows).at(-1), /in Berg \(ed\.\) 1931\.$/)
})

test('letters with spaces between them are one word', () => {
  assert.deepEqual(texts([{ text: 'S I X T E E N', x0: 0.4, x1: 0.6, base: 0.05 }, ...LONG]).slice(0, 1), ['SIXTEEN'])
})

test('words that are printed twice to look bold are read once', () => {
  const twice = { text: '6.15 A Few Last Notes', x1: 0.5, base: 0.4, h: 0.024 }
  assert.deepEqual(texts([twice, twice, ...LONG.map((text, k) => ({ text, base: 0.5 + 0.022 * k }))]), [twice.text, LONG.join(' ')])
  const [start, end] = [{ text: 'This is where harbours', x0: 0.1, x1: 0.32, base: 0.4 }, { text: 'harbours come in and stay.', x0: 0.24, x1: 0.5, base: 0.4 }]
  assert.deepEqual(texts([start, end]), ['This is where harbours come in and stay.'])
})

test('a page whose whole text is in the file twice is read once, and a line that comes again lower stays', () => {
  const rows = [...LONG, ...NEXT, LONG[0]].map((text, k) => ({ text, base: 0.12 + 0.022 * k + (k > 2 ? 0.03 : 0) + (k > 5 ? 0.03 : 0) }))
  const once = [LONG.join(' '), NEXT.join(' '), LONG[0]]
  assert.deepEqual(texts(rows), once)
  assert.deepEqual(texts([...rows, ...rows]), once)
  assert.deepEqual(texts([...rows, ...rows, { text: 'A short word at the foot of the page.', x1: 0.5, base: 0.8 }]).length, once.length + 1)
})

test('a page that has only some of its lines twice keeps them', () => {
  const rows = [...LONG, ...NEXT].map((text, k) => ({ text, base: 0.12 + 0.022 * k + (k > 2 ? 0.03 : 0) }))
  assert.deepEqual(texts([...rows, ...rows.slice(0, 3)]), [LONG.join(' '), NEXT.join(' '), LONG.join(' ')])
})

test('the small number of a note becomes a raised number', () => {
  assert.match(texts(['The harbour was quiet that evening.12 The boats lay', 'side by side along the wall.'])[0], /evening\.¹² The boats/)
  const base = 0.4
  assert.equal(texts([{ text: 'The harbour was quiet’', x1: 0.5, base }, { text: '24 ', x0: 0.5, x1: 0.53, base: base - 0.5 * HIGH }, { text: 'and the boats lay still', x0: 0.53, x1: 0.9, base }])[0], 'The harbour was quiet’²⁴ and the boats lay still')
  assert.match(texts(['It happened in the year of 1604 and in no other year', 'that we know of.'])[0], /1604/)
})

test('a sentence that goes on over the page is one sentence', () => {
  const [one] = blocksOf(page(['The harbour was quiet that evening and the boats lay', 'side by side along the wall, while the water moved a']))
  const [two] = blocksOf(page(['little under them. The lamps were lit one by one and', 'nobody came.']))
  const [first] = chain([one], null, [two])
  const [last] = chain([two], [one], null)
  assert.equal(first.whole, last.whole)
  assert.deepEqual(pieceOf(first), pieceOf(last))
  assert.deepEqual([first.from, last.to], [0, last.whole.length])
  const said = ['港口很安静，船只靠墙并排停着，水在船下轻轻晃动。', '灯一盏盏亮了，没有人来。']
  const [before, after] = [sharesOf(first, said), sharesOf(last, said)]
  assert.equal(before.map(({ text }) => text).join('') + after.map(({ text }) => text).join(''), said.join(''))
  assert.deepEqual([before.at(-1).runsOn, after[0].isOpen], [true, true])
})

test('sentences that the translation joins stay one place on the page', () => {
  const [block] = chain(blocksOf(page(['It was late. He left the house. Nobody saw him go.'])), null, null)
  const shares = sharesOf(block, ['Il était tard et il quitta la maison.', '', 'Personne ne le vit.'])
  assert.deepEqual(shares.map(({ text, span }) => [text, block.whole.slice(...span)]), [['Il était tard et il quitta la maison.', 'It was late. He left the house.'], ['Personne ne le vit.', 'Nobody saw him go.']])
})

test('a cut falls between two words', () => {
  assert.equal('one two, three four'.slice(0, cutAt('one two, three four', 0.5)).trim(), 'one two,')
  assert.deepEqual([cutAt('one', 0), cutAt('one', 1)], [0, 3])
})

test('the language of a page is known from its small words', () => {
  assert.equal(languageOf(LONG.join(' ') + NEXT.join(' ')), 'en')
  assert.equal(languageOf('Le port était calme ce soir et les bateaux étaient le long du mur. Il ne se passa rien dans la ville et les gens de la rue sont partis.'), 'fr')
  assert.equal(languageOf('港口那天晚上很安静，船只靠墙并排停着，没有人来。'), 'zh')
  assert.equal(languageOf('その夜、港は静かで、船は壁に沿って並んでいた。'), 'ja')
  assert.equal(languageOf('12 34'), null)
})

test('a row whose right half was read first is put in order', () => {
  const rows = [...LONG, { text: 'and nobody came to the boats', x0: 0.52, x1: 0.9, base: 0.186 }, { text: 'It was already very late,', x0: 0.1, x1: 0.48, base: 0.189 }, ...NEXT.map((text, k) => ({ text, base: 0.21 + 0.022 * k }))]
  const words = page(rows)
  const made = inOrder(words)
  assert.equal(blocksOf(made).map(({ text }) => text).join(' '), [...LONG, 'It was already very late, and nobody came to the boats', ...NEXT].join(' '))
  const spot = made.str.indexOf('already')
  assert.equal(made.xs[spot], words.xs[words.str.indexOf('already')])
  assert.equal(inOrder(page(LONG)).lines.length, 3)
  const columns = page([...LONG.map((text) => ({ text, x0: 0.53, x1: 0.92 })), ...NEXT.map((text, k) => ({ text, x0: 0.08, x1: 0.47, base: 0.12 + 0.022 * k }))])
  assert.equal(inOrder(columns), columns)
})

test('a row whose right half was read first is put in order, also if the two halves lie a little over each other', () => {
  const rows = [...LONG, { text: 'and nobody came to the boats', x0: 0.49, x1: 0.9, base: 0.186 }, { text: 'It was already very late,', x0: 0.1, x1: 0.52, base: 0.187 }, ...NEXT.map((text, k) => ({ text, base: 0.21 + 0.022 * k }))]
  assert.equal(blocksOf(inOrder(page(rows))).map(({ text }) => text).join(' '), [...LONG, 'It was already very late, and nobody came to the boats', ...NEXT].join(' '))
})

test('a sign alone inside a row belongs to that row and does not start a paragraph', () => {
  const rows = [...LONG.slice(0, 2), { text: ',', x0: 0.5, x1: 0.506, base: 0.143 }, LONG[2]].map((row, k) => (typeof row === 'string' ? { text: row, base: 0.12 + 0.022 * (k > 2 ? 2 : k) } : row))
  const blocks = blocksOf(page(rows))
  assert.deepEqual(blocks.map(({ lines }) => lines.length), [3])
})

test('a row in pieces moves onto its ink with its longest piece', () => {
  const words = page([{ text: '. ', x0: 0.1, x1: 0.106, base: 0.12 }, { text: 'The harbour was quiet that evening', x0: 0.11, x1: 0.6, base: 0.12 }])
  const blocks = blocksOf(words)
  const [speck, row] = words.lines
  const base = blocks[0].lines[0].base
  moveLines(blocks, words, new Map([[speck, 0], [row, 0.005]]))
  assert.deepEqual([blocks.length, blocks[0].lines.length], [1, 1])
  assert.ok(Math.abs(blocks[0].lines[0].base - base - 0.005) < 1e-9)
})

test('a crooked row in pieces moves with the piece that gave it its height, not with a longer one', () => {
  const words = page([{ text: 'The old', x0: 0.1, x1: 0.2, base: 0.12 }, { text: 'town', x0: 0.21, x1: 0.27, base: 0.124 }, { text: 'harbours', x0: 0.28, x1: 0.4, base: 0.128 }])
  const blocks = blocksOf(words)
  assert.deepEqual(blocks.map(({ lines }) => lines.length), [1])
  const { base } = blocks[0].lines[0]
  const own = words.lines.find((line) => line.base === base)
  moveLines(blocks, words, new Map(words.lines.map((line) => [line, 0.12 - line.base])))
  assert.notEqual(own.b - own.a, Math.max(...words.lines.map(({ a, b }) => b - a)))
  assert.ok(Math.abs(blocks[0].lines[0].base - 0.12) < 1e-9)
})

test('each part of a sentence in pieces gets words, also if two cuts are near the same comma', () => {
  const parts = ['the harbour was quiet that evening and the boats lay there by the', 'old wall of', 'the town while the water moved a little under them and nobody came'].map((text, k) => blocksOf(page([{ text, x0: k === 1 ? 0.55 : 0.1, x1: k === 1 ? 0.95 : 0.9, base: 0.5 - 0.1 * k }]))[0])
  const wide = parts.map((block) => ({ ...block, column: { left: block.x0, right: block.x1 } }))
  const made = chain(wide, null, null)
  const said = ['港口那天晚上很安静船只靠墙并排停，水在船下轻轻晃动没有人来到这里']
  const shares = made.map((block) => sharesOf(block, said))
  assert.equal(made[0].whole, parts.map(({ text }) => text).join(' '))
  assert.ok(shares.every((own) => own.length === 1))
  assert.equal(shares.flat().map(({ text }) => text).join(''), said[0])
})

test('a single line far from the left edge of the column keeps its own left edge', () => {
  const blocks = blocksOf(page([...LONG, { text: 'and the small boats', x0: 0.6, x1: 0.8, base: 0.25 }]))
  const { column, indent } = blocks.at(-1)
  assert.ok(Math.abs(column.left - 0.6) < 0.001)
  assert.equal(indent, 0)
  const near = blocksOf(page([...LONG, { text: 'and the small boats', x0: 0.14, x1: 0.4, base: 0.25 }])).at(-1)
  assert.ok(Math.abs(near.column.left - 0.1) < 0.001)
})

test('a number after a sentence is raised only if a note of the page has it', () => {
  const body = ['The harbour was quiet that evening. 64 The boats lay', 'side by side along the wall. 12 ships were counted there', 'on that day, and nobody could tell where they came', 'from, or how long they would remain in the harbour.']
  const note = { text: '64. See the older book about this harbour and its lamps.', h: 0.011, base: 0.9 }
  assert.match(texts([...body, note])[0], /evening\. ⁶⁴ The boats .* wall\. 12 ships/)
  assert.match(texts(body)[0], /evening\. 64 The/)
})

const POEM = ['The lamps went out along the bay,', 'And no one came to light them;', 'The boats had nothing more to say.', 'Did ever anybody', 'Hear how the water went away', 'And how the stones lay quiet?']
const verse = (rows, base = 0.12) => rows.map((text, k) => ({ text, x1: 0.1 + 0.0125 * text.length, base: base + 0.022 * k }))

test('many short lines of talk are paragraphs, and a list of books hangs from its first lines', () => {
  const talk = Array.from({ length: 5 }, (_, k) => [{ text: `“Did you see the ${k} boats?”`, x0: 0.13, x1: 0.4 }, { text: '“I saw them.”', x0: 0.13, x1: 0.3 }, { text: '“Where were they?”', x0: 0.13, x1: 0.35 }]).flat()
  const told = [{ text: 'She looked at the harbour for a long time and did not say what', x0: 0.13, x1: 0.89 }, 'she thought about it, because the light was going and there was', { text: 'nobody on the wall.', x0: 0.1, x1: 0.3 }]
  assert.deepEqual(blocksOf(page([...talk, ...told])).map(({ lines }) => lines.length), [...talk.map(() => 1), 3])
  const book = (name) => [`${name}, Ada. The harbour in winter and what was said about it by`, { text: 'the people who lived on the wall for many years, with a list', x0: 0.13 }, { text: 'of the boats that came back.', x0: 0.13, x1: 0.5 }]
  assert.deepEqual(blocksOf(page(['Berg', 'Ferrand', 'Lund', 'Varga'].flatMap(book))).map(({ lines }) => lines.length), [3, 3, 3, 3])
})

test('a poem stays one poem with its own lines', () => {
  const [prose, poem] = blocksOf(page([...LONG, ...verse(POEM, 0.24)]))
  assert.deepEqual([prose.kind, poem.kind, poem.lines.length], ['body', 'verse', 6])
  const [, own] = chain([prose, poem], null, null)
  assert.deepEqual(pieceOf(own).text, POEM)
  assert.deepEqual(blocksOf(page([...LONG, ...verse(POEM.map((text) => text.toLowerCase()), 0.24)])).map(({ kind }) => kind), ['body', 'verse'])
  const ragged = ['the harbour was quiet that evening and the boats lay', 'side by side along the wall while the water moved', 'a little under them and somebody lit the lamps one', 'by one until the whole of the wall was bright and', 'warm and nobody came to look at it']
  assert.deepEqual(blocksOf(page([...LONG, ...ragged.map((text, k) => ({ text, x1: 0.1 + 0.0148 * text.length, base: 0.24 + 0.022 * k }))])).map(({ kind }) => kind).includes('verse'), false)
})

test('a wide space inside a verse takes no letter from the verses after it', () => {
  const rows = POEM.map((text, k) => (k === 1 ? text.replace('came to', 'came  to') : text))
  const poem = chain(blocksOf(page([...LONG, ...verse(rows, 0.24)]))).at(-1)
  assert.equal(poem.kind, 'verse')
  assert.deepEqual(pieceOf(poem).text, POEM)
})

test('lines that end early on purpose stay lines, and a question with a year is a sentence', () => {
  const rows = ['to the harbour', 'six boats and a lamp', 'then the old wall', 'two men who wait', 'and the stone']
  const list = rows.map((text) => ({ text, x0: 0.1, x1: 0.1 + 0.011 * text.length }))
  const told = ['She read the list to him twice, and he looked at the wall as if', 'he had never seen it before in all the years that he had lived', 'on the hill above the town, and nobody had told him about the', 'six men and the lamp that was still there.']
  const blocks = blocksOf(page([...told, ...list.map((row, k) => ({ ...row, base: 0.25 + 0.022 * k })), { text: '“Why 1344?”', x0: 0.13, x1: 0.3, base: 0.42 }]))
  assert.deepEqual(blocks.map(({ kind, lines }) => [kind, lines.length]), [['body', 4], ['verse', 5], ['body', 1]])
})

test('short answers in a talk are no poem', () => {
  const talk = ['“Are you there?”', '“I am here.”', '“Is it late?”', '“It is not late.”', '“Then go.”', '“I will.”']
  assert.ok(blocksOf(page([...LONG, ...verse(talk, 0.24)])).every(({ kind }) => kind !== 'verse'))
})

test('a line of a table of contents knows its dots and its number', () => {
  const [entry] = blocksOf(page([{ text: 'The Harbour .......... 41', base: 0.3 }]))
  const [line] = entry.lines
  const step = 0.8 / 'The Harbour .......... 41'.length
  assert.deepEqual([entry.text, entry.isEntry], ['The Harbour', true])
  assert.ok(Math.abs(line.leader.step - step) < 1e-6 && Math.abs(line.leader.x0 - (0.1 + 12 * step)) < 1e-6)
  assert.ok(Math.abs(line.until - (0.1 + 23 * step)) < 1e-6)
  const [plain] = blocksOf(page([{ text: 'The Harbour      41', base: 0.3 }]))
  assert.equal(plain.lines[0].leader, undefined)
  assert.ok(plain.lines[0].until > 0.5)
})

test('a line whose words stand far apart is one line, and columns stay columns', () => {
  const lines = [
    'My visits to the harbour office in the town were spread', 'over five days in the summer of that year and those five', 'long days of quiet reading and careful writing have now', 'become a part of the story that I tell about the place',
    'close to the sea where the lamps were lit one by one and', 'nobody came down to the quay before the bell had rung', 'and the whole town seemed to stand there and to wait for', 'the first ship to come in with the news from the islands',
  ]
  const apart = (text, k) => {
    const words = text.split(' ')
    const wide = 0.58 / words.join('').length
    const gap = 0.22 / (words.length - 1)
    let x = 0.1
    return words.map((word) => { const row = { text: word, x0: x, x1: x + word.length * wide, base: 0.12 + 0.02 * k }; x = row.x1 + gap; return row })
  }
  assert.deepEqual(texts(lines.flatMap(apart)), [lines.join(' ')])
  const table = lines.flatMap((text, k) => text.split(' ').slice(0, 4).map((word, n) => ({ text: `${word}ing`, x0: 0.1 + 0.2 * n, x1: 0.25 + 0.2 * n, base: 0.12 + 0.03 * k })))
  assert.ok(texts([{ text: lines[0], base: 0.06 }, ...table]).every((text) => !text.includes('visitsing toing')))
})

const listed = (names, long) => {
  const told = 'Keeper of the lamps on the northern wall,'
  const rows = names.flatMap((name, k) => {
    const base = 0.12 + 0.045 * k
    const cells = k === long ? [{ text: `${name} ${told}`, x0: 0.1, x1: 0.8, base }] : [{ text: name, x0: 0.1, x1: 0.1 + 0.009 * name.length, base }, { text: told, x0: 0.37, x1: 0.8, base }]
    return [...cells, { text: 'and of the boats', x0: 0.37, x1: 0.55, base: base + 0.02 }]
  })
  const words = page(rows)
  const { a, b } = words.lines.find(({ x0, x1 }) => x0 === 0.1 && x1 === 0.8)
  const start = a + names[long].length + 1
  for (let i = a; i < b; i += 1) {
    const edge = (at) => (i < start ? 0.1 + 0.009 * (at - a) : 0.37 + (0.43 * (at - start)) / told.length)
    Object.assign(words.xs, { [i]: edge(i) })
    Object.assign(words.xe, { [i]: edge(i + 1) })
  }
  return words
}

test('a row that the engine joins over two columns is cut where the other rows start their second column', () => {
  const names = ['Berg, Ada', 'Ferrand, Emil', 'Harbourmaster, Leonora', 'Lund, Petra', 'Varga, Tomas']
  const told = 'Keeper of the lamps on the northern wall, and of the boats'
  assert.deepEqual(blocksOf(listed(names, 2)).map(({ text }) => text), names.flatMap((name) => [name, told]))
  assert.ok(blocksOf(listed(names.slice(0, 3), 2)).some(({ text }) => text.includes('Leonora Keeper')))
})

test('the number of a page above a text is not a part of it', () => {
  assert.deepEqual(texts([{ text: '131', x0: 0.1, x1: 0.14, base: 0.095 }, ...LONG]), [LONG.join(' ')])
})

const withMark = (rows, marks, x0 = 0.89) => {
  const words = page(rows.map((text, k) => ({ text: marks[k] ? `${text} ${marks[k]}` : text, x1: 0.84 })))
  words.lines.forEach((line, k) => {
    if (!marks[k]) return
    const long = rows[k].length
    const edge = (i) => (i <= long ? 0.1 + (0.74 * i) / long : x0 + 0.01 * (i - long - 1))
    for (let i = 0; i < line.b - line.a; i += 1) [words.xs[line.a + i], words.xe[line.a + i]] = [edge(i), edge(i + 1)]
    line.x1 = words.xe[line.b - 1]
  })
  return words
}

test('a letter in the margin is no part of the text, as a number there, and the column ends before both', () => {
  const rows = [...LONG, ...NEXT]
  const [block] = blocksOf(withMark(rows, { 1: 'b', 4: '310' }))
  assert.equal(block.text, rows.join(' '))
  assert.ok(block.x1 < 0.85 && block.column.right < 0.85)
  assert.match(blocksOf(withMark(rows, { 1: 'I' }, 0.855))[0].text, /moved a I little/)
})

test('a number that starts a paragraph stays in it if the next line starts below the number', () => {
  const inset = [...LONG, ...NEXT, ...LONG].map((text, k) => ({ text, x0: 0.16, base: 0.1 + 0.022 * k }))
  const under = (x0, h = HIGH) => ['31. The lamps on the wall were lit again that evening', 'and nobody in the town could say who had done it.'].map((text, k) => ({ text, x0: k ? x0 : 0.1, base: 0.36 + 0.022 * k, h }))
  const told = (rows) => texts([...inset, ...rows]).join(' ')
  assert.match(told(under(0.1)), /31\. The lamps/)
  assert.doesNotMatch(told(under(0.16)), /31\./)
  assert.doesNotMatch(told(under(0.1, 0.012)), /31\./)
})

test('type that is higher than its lines gets a size that fits', () => {
  const [block] = blocksOf(page(LONG.map((text, k) => ({ text, h: 0.03, base: 0.2 + 0.02 * k }))))
  assert.ok(block.h < 0.02 && block.h > 0.014)
})

test('a row of a rough scan that is too wide for its words gets no type that is higher than the step to the next row', () => {
  const rows = [...LONG, ...NEXT, ...LONG.slice(0, 2)].map((text, k) => ({ text, h: k % 2 ? 0.0145 : 0.016, base: 0.2 + 0.019 * k }))
  const last = blocksOf(page([...rows, { text: 'and the quiet harbour.', x0: 0.1, x1: 0.75, h: 0.0145, base: 0.352 }])).at(-1)
  assert.match(last.text, /and the quiet harbour\.$/)
  assert.ok(last.lines.at(-1).h < 0.019 && last.lines.at(-1).h > 0.014)
})

test('a row that a crooked scan gives in pieces does not make its type small', () => {
  const pieces = [
    { text: 'as we say', x0: 0.596, x1: 0.7, base: 0.2103, h: 0.0173 }, { text: 'more exactly, the habits by which we keep a harbour and a lamp', x0: 0.115, x1: 0.755, base: 0.2193, h: 0.0167 },
    { text: 'in the town', x0: 0.161, x1: 0.32, base: 0.2275, h: 0.0167 },
  ]
  assert.ok(blocksOf(page(pieces)).every(({ h }) => h > 0.016))
})

test('a row that a crooked scan gives word by word stays one row to its end', () => {
  const climbing = (text, k) => {
    const wide = 0.8 / text.length
    return [...text.matchAll(/\S+/g)].map(({ 0: word, index }) => ({ text: word, x0: 0.1 + index * wide, x1: 0.1 + (index + word.length) * wide, base: 0.2 + 0.022 * k - 0.018 * index * wide }))
  }
  assert.deepEqual(texts(LONG.flatMap(climbing)), [LONG.join(' ')])
})

test('a table of numbers does not say how large the text is', () => {
  const grid = Array.from({ length: 81 }, (_, k) => ({ text: String(1 + (k % 9)), x0: 0.3 + 0.04 * (k % 9), x1: 0.31 + 0.04 * (k % 9), h: 0.028, base: 0.4 + 0.04 * Math.floor(k / 9) }))
  assert.deepEqual(blocksOf(page([...LONG, ...grid])).map(({ kind }) => kind), ['body'])
})

test('a right column with a straight edge is set from its left, also below a title over both columns', () => {
  const side = (rows, x0, x1, from) => rows.map((text, k) => ({ text, x0, x1, base: from + 0.022 * k }))
  const blocks = blocksOf(page([{ text: 'ON THE CHARACTER OF QUIET HARBOURS AND THEIR LAMPS', x0: 0.2, x1: 0.92, base: 0.05 }, ...side([...LONG, ...NEXT], 0.08, 0.47, 0.12), ...side([...NEXT, ...LONG], 0.53, 0.92, 0.12)]))
  const right = blocks.at(-1)
  assert.equal(right.align, 'left')
  assert.ok(right.column.left > 0.5)
})

test('a small text at the right edge is set from the right only if its right edge is the even one', () => {
  const body = [...LONG, ...NEXT].map((text, k) => ({ text, base: 0.5 + 0.022 * k }))
  const label = (edges) => blocksOf(page([...body, ...edges.map(([x0, x1], k) => ({ text: ['Lamps of the harbour', 'boats along the wall', 'and bells of the town'][k], x0, x1, h: 0.009, base: 0.3 + 0.011 * k }))])).at(-1)
  const ragged = label([[0.7, 0.84], [0.7, 0.89], [0.708, 0.86]])
  assert.equal(ragged.align, 'left')
  assert.ok(ragged.column.left > 0.69)
  assert.equal(label([[0.76, 0.89], [0.7, 0.89], [0.73, 0.89]]).align, 'right')
})

