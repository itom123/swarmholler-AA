import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parcels, wording } from './babel/reader/wording.js'

const piece = (...text) => ({ kind: 'body', text })
const how = (more = {}) => ({ book: 'a book', to: 'fr', ahead: false, isWanted: () => true, ...more })
const desk = (...answers) => {
  const [asked, pauses, told] = [[], [], []]
  const made = wording({
    ask: async (question) => {
      asked.push(question)
      const answer = answers.shift() ?? { texts: Object.fromEntries(question.pieces.map(({ text }, k) => [k, text.map((one) => `[${one}]`)])), waiting: [], trouble: null }
      if (answer instanceof Error) throw answer
      return answer
    },
    pause: async (ms) => { pauses.push(ms) }, say: (message, trouble) => told.push(trouble),
  })
  return { ...made, asked, pauses, told }
}
const failure = (more) => Object.assign(new Error('failed'), more)

test('a text that is here is not asked again', async () => {
  const { bring, of, asked } = desk()
  assert.equal(await bring([piece('One.'), piece('One.'), piece('Two.')], how()), true)
  assert.deepEqual([asked.length, asked[0].pieces.length], [1, 2])
  assert.deepEqual(of('fr', piece('Two.')), ['[Two.]'])
  assert.equal(of('de', piece('Two.')), null)
  await bring([piece('Two.')], how())
  assert.equal(asked.length, 1)
  await bring([piece('Two.')], how({ fresh: true }))
  assert.equal(asked[1].fresh, true)
})

test('a page from before the names is asked again, and shows its old words until the new ones are here', async () => {
  const { bring, of, asked } = desk({ texts: { 0: ['[Old.]'] }, waiting: [], trouble: null }, { texts: {}, waiting: [0], trouble: null }, { texts: { 0: ['[New.]'] }, waiting: [], trouble: null })
  await bring([piece('One.')], how())
  const again = bring([piece('One.')], how({ late: true, ahead: true }))
  assert.deepEqual(of('fr', piece('One.')), ['[Old.]'])
  assert.equal(await again, true)
  assert.deepEqual([asked.map(({ late }) => late), of('fr', piece('One.'))], [[undefined, true, undefined], ['[New.]']])
})

test('each question tells where in the book it is', async () => {
  const { bring, asked } = desk({ texts: { 0: ['[One.]'] }, waiting: [1], trouble: null })
  await bring([piece('One.'), piece('Two.')], how({ at: 0.4 }))
  assert.deepEqual(asked.map(({ at }) => at), [0.4, 0.4])
})

test('what still waits is asked again', async () => {
  const { bring, of, asked } = desk({ texts: { 0: ['[One.]'] }, waiting: [1], trouble: null })
  assert.equal(await bring([piece('One.'), piece('Two.')], how()), true)
  assert.deepEqual(asked[1].pieces, [piece('Two.')])
  assert.deepEqual(of('fr', piece('Two.')), ['[Two.]'])
})

test('a lost connection is tried again, a refusal is not', async () => {
  const lost = desk(failure({}), failure({ status: 502 }))
  assert.equal(await lost.bring([piece('One.')], how()), true)
  assert.deepEqual([lost.asked.length, lost.pauses.length], [3, 2])
  await assert.rejects(desk(failure({ status: 404 })).bring([piece('One.')], how()))
  await assert.rejects(desk(failure({ status: 503, code: 'disabled' })).bring([piece('One.')], how()))
})

test('the end of the day stops it, and a busy hour only slows it', async () => {
  const over = desk({ texts: {}, waiting: [0], trouble: 'limit', message: '' })
  assert.equal(await over.bring([piece('One.')], how()), false)
  assert.deepEqual([over.asked.length, over.told], [1, ['limit']])
  const busy = desk({ texts: {}, waiting: [0], trouble: 'busy', message: '' })
  assert.equal(await busy.bring([piece('One.')], how()), true)
  assert.deepEqual(busy.told, ['busy'])
})

test('a closed book asks for nothing more', async () => {
  let isOpen = true
  const { bring, asked } = desk({ texts: {}, waiting: [0], trouble: null })
  await bring([piece('One.')], how({ isWanted: () => { const now = isOpen; isOpen = false; return now } }))
  assert.equal(asked.length, 1)
})

test('a very full page goes in parcels that the server takes', () => {
  const many = Array.from({ length: 320 }, (_, k) => piece(`${k}`))
  assert.deepEqual(parcels(many).map(({ length }) => length), [150, 150, 20])
  const long = Array.from({ length: 5 }, () => piece('x'.repeat(15_000)))
  assert.deepEqual(parcels(long).map(({ length }) => length), [2, 2, 1])
  assert.deepEqual(parcels([]), [])
})
