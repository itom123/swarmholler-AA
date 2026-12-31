import { test } from 'node:test'
import assert from 'node:assert/strict'
import { chosen, countsOf, finderOf, running, saidBy } from './babel/reader/names.js'
import { dropOf, lineOf } from './babel/reader/nameline.js'

const item = (id, name, kind = 'person', more = {}) => ({ id, name, also: [], kind, ...more })
const PEOPLE = [
  item('ada', 'Ada Verrell', 'person', { also: ['Mrs. Verrell', 'Ada'] }), item('tom', 'Tom Pike'), item('jean', 'Jean-Luc de la Tour'),
  item('lamp', 'Lamplighter', 'group'), item('house', 'Harbour House', 'place'), item('drift', 'drift', 'term'), item('sons', 'Sons of the Sea', 'work'),
]
const spots = (items, text, how) => finderOf(items, how).find(text).map(({ id, a, b }) => [id, text.slice(a, b)])

test('a name is found in each form that a book prints', () => {
  const text = 'ADA VERRELL met Tom Pike. Pike, Tom, went; Mrs. Verrell and Pike stayed. The Lamplighters came to Harbour House.'
  assert.deepEqual(spots(PEOPLE, text), [['ada', 'ADA VERRELL'], ['tom', 'Tom Pike'], ['tom', 'Pike, Tom'], ['ada', 'Mrs. Verrell'], ['tom', 'Pike'], ['lamp', 'Lamplighters'], ['house', 'Harbour House']])
})

test('a name inside another word is not that name, and small letters are not a person', () => {
  assert.deepEqual(spots(PEOPLE, 'Adamant Pikeman, a pike, an ada, the Tompike'), [])
  assert.deepEqual(spots(PEOPLE, 'Drift was all, a drift of snow, adrift'), [['drift', 'Drift'], ['drift', 'drift']])
})

test('a name goes on over the end of a line, a cut word and other signs', () => {
  assert.deepEqual(spots(PEOPLE, 'Ada Ver-\nrell and Tom\nPike'), [['ada', 'Ada Ver-\nrell'], ['tom', 'Tom\nPike']])
  assert.deepEqual(spots(PEOPLE, 'Jean‐Luc de la Tour, Jean Luc de la Tour'), [['jean', 'Jean‐Luc de la Tour'], ['jean', 'Jean Luc de la Tour']])
  assert.deepEqual(spots([item('s', 'Ségur')], 'Segur, SÉGUR, Se\u0301gur'), [['s', 'Segur'], ['s', 'SÉGUR'], ['s', 'Se\u0301gur']])
})

test('a family name that two people have belongs to the one who was there last', () => {
  const sisters = [item('jane', 'Jane Hill', 'person', { also: ['Miss Hill'] }), item('lizzy', 'Lizzy Hill', 'person', { also: ['Miss Hill'] })]
  assert.deepEqual(spots(sisters, 'Hill came.'), [])
  assert.deepEqual(spots(sisters, 'Lizzy Hill came. Miss Hill sat. Jane Hill came. Miss Hill sat.').map(([id]) => id), ['lizzy', 'lizzy', 'jane', 'jane'])
})

test('Korean, Chinese, Japanese, Arabic and Russian names are found with what the language adds', () => {
  const said = (id, name, more = {}) => item(id, 'Ada Verrell', 'person', { said: { name, also: more } })
  const find = (language, one, text) => spots([one], text, { language, isSaid: true }).map(([, own]) => own)
  assert.deepEqual(find('ko', said('a', '에이다 버렐', { Ada: '에이다' }), '에이다는 웃었다. 에이다 버렐이 왔다.'), ['에이다', '에이다 버렐'])
  assert.deepEqual(find('zh-Hans', said('a', '艾达·维雷尔', { Ada: '艾达' }), '艾达笑了。艾达・维雷尔来了。'), ['艾达', '艾达・维雷尔'])
  assert.deepEqual(find('ja', said('a', 'エイダ'), 'エイダは笑った。'), ['エイダ'])
  assert.deepEqual(find('ar', said('a', 'آدا'), 'قالت آدا، وآدا ضحكت'), ['آدا', 'آدا'])
  assert.deepEqual(find('ru', said('a', 'Ада Веррелл', { Ada: 'Ада' }), 'Ады не было. Аде сказали.'), ['Ады', 'Аде'])
})

test('a card says the name in the language of the page', () => {
  const one = item('a', 'Ada', 'person', { said: { name: '에이다' } })
  assert.deepEqual([saidBy(one, true), saidBy(one, false), saidBy(item('b', 'Tom'), true)], ['에이다', 'Ada', 'Tom'])
})

test('the running text keeps the place of each letter', () => {
  const text = 'a  b-\nc \u200bÉd'
  const { plain, at } = running(text)
  assert.equal(plain, 'a bc Ed')
  assert.deepEqual([...plain].map((_, k) => text[at[k]]), ['a', ' ', 'b', 'c', ' ', 'É', 'd'])
})

test('a page shows each name once, the new ones first, and only the kinds that are wanted', () => {
  const found = finderOf(PEOPLE).find('Ada met Tom Pike. Ada left Harbour House. Drift, drift.')
  const ids = (how) => chosen(found, { kinds: new Set(['person', 'place', 'term']), ...how }).map(({ id }) => id)
  assert.deepEqual(ids({}), ['ada', 'tom', 'house', 'drift'])
  assert.deepEqual(ids({ mentions: 'all' }), ['ada', 'tom', 'ada', 'house', 'drift', 'drift'])
  assert.deepEqual(ids({ kinds: new Set(['place']) }), ['house'])
  assert.deepEqual(ids({ most: { term: 0, name: 1 }, isNew: (id) => id === 'house' }), ['house'])
})

test('mentions are counted on each page', () => {
  assert.deepEqual(countsOf(PEOPLE[0], ['Ada met Mrs. Verrell.', null, 'Nobody.', 'ADA VERRELL']), [2, 0, 0, 1])
})

test('each kind has its own line, and the line stays below the letters of its script', () => {
  assert.deepEqual(['person', 'place', 'group'].map(lineOf).filter((one, k, all) => all.indexOf(one) === k).length, 1)
  assert.equal(new Set(['person', 'work', 'term'].map(lineOf)).size, 3)
  assert.ok(dropOf({ isWide: true }) !== dropOf({}))
})
