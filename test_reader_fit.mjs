import { test } from 'node:test'
import assert from 'node:assert/strict'
import { blocksOf, chain, sharesOf } from './babel/reader/flow.js'
import { breakLines, placeLine, regionsOf, setPage, tokensOf } from './babel/reader/fit.js'
import { movedTo, sentenceAt, wordsIn } from './babel/reader/placed.js'
import { page } from './tools/made_up_page.mjs'

const measure = (text, isWide) => (isWide ? 1 : 0.5 * [...text].length)
const lay = (text, to, wide, how = {}) => {
  const tokens = tokensOf([{ text, k: 0 }], { to, measure })
  return breakLines(tokens, wide, { measure, ...how }).map((line) => placeLine(line, wide, { isSet: !line.isLast }))
}
const said = ({ boxes }) => boxes.map(({ text }) => text).join('')
const near = (a, b, far = 1e-6) => Math.abs(a - b) < far

const ENGLISH = ['The harbour was quiet that evening and the boats lay', 'side by side along the wall, while the water moved a', 'little under them and the lamps were lit one by one.', 'Nobody came.']
const CHINESE = '那天晚上港口很安静，船只靠墙并排停着，水在船下轻轻晃动，灯一盏一盏地亮了。没有人来。'
const setting = (rows, text, to, more = {}) => {
  const [W, H] = [660, 1000]
  const words = page(rows)
  const blocks = chain(blocksOf(words), null, null).map((block) => ({ ...block, style: 'a', font: { id: 'times' } }))
  for (const block of blocks) block.said = { block, shares: sharesOf(block, block.sentences.length === 1 ? [text] : text) }
  return { W, H, words, blocks, ...setPage(blocks, { W, H, to, size: 1, layout: 'place', words, others: [], hyphens: null, ruler: () => measure, ...more }) }
}

test('a line starts with no closing sign and ends with no opening sign', () => {
  const lines = lay('港口很安静，船只（两艘）靠墙停着：“谁来了？”没有人回答，《灯》亮了。'.repeat(3), 'zh-Hans', 9).map(said)
  assert.ok(lines.length > 5)
  for (const line of lines) {
    assert.doesNotMatch(line, /^[，。：？！）》”]/)
    assert.doesNotMatch(line, /[（《“]$/)
  }
})

test('every full line reaches the edge of the column, in Chinese and in French', () => {
  for (const [text, to, wide] of [[CHINESE.repeat(3), 'zh-Hans', 14], ['Le port était calme ce soir et les bateaux dormaient le long du mur pendant que la mer bougeait un peu. '.repeat(3), 'fr', 24]]) {
    const lines = lay(text, to, wide)
    for (const { x0, x1 } of lines.slice(0, -1)) assert.ok(near(x0, 0, 0.6) && near(x1, wide, 0.6), `${to} ${x0} ${x1}`)
  }
})

test('a Chinese dash is one line, and the dot in a name takes little room', () => {
  const [line] = lay('他说——戴维·华莱士来了', 'zh-Hans', 30)
  const [dash, dot] = ['——', '·'].map((sign) => line.boxes.find(({ text }) => text === sign))
  assert.deepEqual([dash.w, dash.isWide, dot.w], [2, true, 0.5])
  for (const line of lay('他说——戴维来了——又走了——'.repeat(3), 'zh-Hans', 6).map(said)) assert.doesNotMatch(line, /^—/)
})

test('nothing is lost and nothing is added', () => {
  const plain = (text) => text.replace(/\s/g, '')
  assert.equal(plain(lay(CHINESE, 'zh-Hans', 7).map(said).join('')), plain(CHINESE))
  const french = 'Il dit : « Le port est calme ! » et partit vers la mer aujourd’hui.'
  assert.equal(plain(lay(french, 'fr', 12).map(said).join('')), plain(french))
})

test('Thai breaks between its words, and a line without spaces stays close', () => {
  const lines = lay('เรือจอดเรียงรายอยู่ข้างกำแพงท่าเรือที่เงียบสงบในคืนนั้นน้ำขึ้นช้าๆและไม่มีใครมา'.repeat(3), 'th', 11)
  assert.ok(lines.length > 5)
  for (const line of lines) {
    assert.doesNotMatch(said(line), /^[ๆฯ]/)
    line.boxes.slice(1).forEach(({ x }, k) => assert.ok(x - line.boxes[k].x - line.boxes[k].w < 0.15, said(line)))
  }
})

test('a French sign stays with its word', () => {
  for (const wide of [6, 8, 10, 12, 14]) for (const line of lay('Vraiment ? Oui ! Il dit : « Le port est calme » ; puis rien.', 'fr', wide).map(said)) assert.doesNotMatch(line, /^[?!:;»]|«$/)
})

test('the number of a note never starts a line', () => {
  for (let wide = 5; wide < 16; wide += 1) for (const line of lay('港口很安静。¹² 船只靠墙停着。²⁴ 没有人来，灯亮了。⁶ 完。', 'zh-Hans', wide).map(said)) assert.doesNotMatch(line, /^[⁰¹²³⁴-⁹]/)
})

test('the translation stands in the lines of the original', () => {
  const { lines, blocks, W, H } = setting(ENGLISH, [CHINESE.slice(0, -5), CHINESE.slice(-5)], 'zh-Hans')
  const [{ x0, x1, y0, y1 }] = blocks
  assert.ok(lines.length > 1)
  for (const line of lines) assert.ok(line.x0 >= x0 * W - 1 && line.x1 <= x1 * W + 1 && line.y > y0 * H && line.y < y1 * H + 1)
  assert.ok(near(lines[0].y, blocks[0].lines[0].base * H, 0.5))
})

test('a long translation gets smaller letters, and all paragraphs the same', () => {
  const rows = [...ENGLISH, ...ENGLISH.map((text, k) => ({ text, base: 0.3 + 0.022 * k }))]
  const short = setting(rows, [CHINESE.slice(0, 20), '没有人来。'], 'zh-Hans')
  const [one, two] = [short.lines.find(({ block }) => block === short.blocks[0]).size, short.lines.find(({ block }) => block === short.blocks[1]).size]
  assert.ok(near(one, two, 0.7), `${one} ${two}`)
  const long = setting(ENGLISH, [CHINESE.repeat(4), '没有人来。'], 'zh-Hans')
  assert.ok(long.lines[0].size < one)
})

test('Arabic runs from the right', () => {
  const { lines, W, blocks } = setting(ENGLISH, ['كان الميناء هادئا في ذلك المساء وكانت القوارب راسية بجانب الجدار', 'لم يأت أحد.'], 'ar')
  assert.ok(near(lines[0].x1, blocks[0].x1 * W, 1.5))
  assert.ok(lines[0].boxes[0].x > lines[0].boxes.at(-1).x)
})

test('a place on the translation leads to its sentence, and back', () => {
  const sheet = setting(ENGLISH, [CHINESE.slice(0, -5), CHINESE.slice(-5)], 'zh-Hans')
  const last = sheet.lines.at(-1)
  const found = sentenceAt(sheet, (last.x1 - 2) / sheet.W, last.y / sheet.H)
  assert.equal(found.text, 'Nobody came.')
  const line = sheet.words.lines[3]
  const boxes = movedTo({ read: { words: sheet.words }, placed: sheet }, { x0: line.x0, x1: line.x1, y0: line.y0, y1: line.y1 })
  assert.equal(boxes.length, 1)
  assert.ok(near(boxes[0].base * sheet.H, last.y, 0.5))
  assert.equal(sentenceAt(sheet, 0.5, 0.95), null)
})

test('paragraphs of another kind or size are set apart', () => {
  const block = (more) => ({ kind: 'body', style: 'a', h: 0.016, x0: 0.1, x1: 0.9, y0: 0.1, lines: [{ base: 0.12 }, { base: 0.142 }], ...more })
  const below = { y0: 0.15, lines: [{ base: 0.164 }, { base: 0.186 }] }
  assert.equal(regionsOf([block(), block(below)]).length, 1)
  for (const other of [{ h: 0.02 }, { kind: 'note' }, { style: 'b' }, { inset: 0.05 }]) assert.equal(regionsOf([block(), block({ ...below, ...other })]).length, 2)
})

test('words are found by their ink when the scan gives wrong places', () => {
  const [wide, high] = [200, 10]
  const ink = new Uint8Array(wide * high)
  const real = [[4, 60], [72, 90], [102, 190]]
  for (const [from, to] of real) for (let x = from; x < to; x += 1) if (x % 6) ink[5 * wide + x] = 255
  const found = wordsIn({ wide, high, ink, px: 20 }, [[0, 50], [55, 80], [85, 199]], 20, ['harbou', 'at', 'evenings'])
  found.forEach(([from, to], k) => assert.ok(Math.abs(from - real[k][0]) < 3 && Math.abs(to - real[k][1]) < 3, JSON.stringify(found)))
})
