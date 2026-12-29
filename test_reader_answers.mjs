import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { Stalled, report, until, within } from './tools/reader_answers.mjs'

const never = () => new Promise(() => {})
const quick = { ms: 40, every: 1, describe: async () => 'The page says: made up' }

test('an answer in time passes through, and so does an error', async () => {
  assert.equal(await within(1000, 'the page', Promise.resolve(7)), 7)
  await assert.rejects(within(1000, 'the page', Promise.reject(new Error('made up'))), (failure) => !(failure instanceof Stalled) && failure.message === 'made up')
})

test('no answer ends with a clear message', async () => {
  await assert.rejects(within(20, 'the page (Page.captureScreenshot)', never()), (failure) => failure instanceof Stalled && failure.message === 'the page (Page.captureScreenshot) did not answer in 0.02 s')
})

test('a look at a page is repeated after an error, but not after a stall', async () => {
  let looks = 0
  assert.equal(await until('the book', async () => { looks += 1; if (looks < 3) throw new Error('not yet'); return 'open' }, { ...quick, ms: 5000 }), 'open')
  looks = 0
  await assert.rejects(until('the book', () => { looks += 1; return within(10, 'the page', never()) }, { ...quick, ms: 5000 }), (failure) => failure instanceof Stalled && failure.message.startsWith('the book: the page did not answer'))
  assert.equal(looks, 1)
})

test('a page that answers but does not come to the wanted state fails without a stall', async () => {
  await assert.rejects(until('the book', async () => false, quick), (failure) => !(failure instanceof Stalled) && failure.message === 'the book did not happen in 0.04 s (false). The page says: made up')
})

test('a page that cannot tell its state any more is a stall', async () => {
  await assert.rejects(until('the book', async () => false, { ...quick, describe: () => within(10, 'the page', never()) }), (failure) => failure instanceof Stalled && failure.message.includes('the book did not happen') && failure.message.includes('did not answer'))
})

test('a stall ends the run, and a plain failure does not', async () => {
  const lines = []
  const { counts, check, run } = report((line) => lines.push(line))
  await run([
    () => check('a plain failure', async () => { throw new Error('made up') }),
    () => check('the check after it', async () => []),
    () => check('a stalled page', () => within(10, 'the page', never())),
    () => check('the check after the stall', async () => []),
  ])
  assert.deepEqual(counts, { number: 3, failures: 2 })
  assert.deepEqual(lines.slice(0, 3), ['not ok 1 - a plain failure: made up', 'ok 2 - the check after it', 'not ok 3 - a stalled page: the page did not answer in 0.01 s'])
  assert.match(lines[3], /^# stopped before the end/)
})

test('a stall between two checks is a failure too', async () => {
  const { counts, run } = report(() => {})
  await run([() => within(10, 'the page', never())])
  assert.deepEqual(counts, { number: 1, failures: 1 })
})

test('each command to Chrome has a time limit', () => {
  const code = readFileSync(new URL('./tools/reader_check.mjs', import.meta.url), 'utf8')
  assert.match(code, /const send = .*=> within\(SLOW_MS, /)
  assert.equal(code.match(/line\.send\(/g).length, 1)
})
