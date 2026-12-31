import assert from 'node:assert/strict'
import test from 'node:test'
import { isSuspicious, numbersOf } from './babel/reader/measure.js'

const block = (text, kind = 'body', h = 0.1) => ({ text, kind, h, lines: [] })
const line = (owner, x0, x1, y, size) => {
  const value = { block: owner, x0, x1, y, size }
  owner.lines.push(value)
  return value
}

test('measures touching, giant, tiny, outside, left and lost paragraphs', () => {
  const long = block('a'.repeat(70))
  const small = block('b'.repeat(10))
  const lost = block('c'.repeat(10))
  const head = block('heading', 'head')
  const lines = [
    line(long, 10, 40, 20, 10),
    line(long, 30, 50, 22, 10),
    line(long, 10, 40, 40, 20),
    line(small, 10, 20, 60, 4),
    line(head, 10, 20, 80, 4),
  ]
  const sheet = { W: 100, H: 100, lines: [...lines, { x0: -2, x1: 8, y: 90, size: 10, block: head }], left: [small] }
  const numbers = numbersOf(sheet, [long, small, lost, head])
  assert.deepEqual(numbers, { lines: 6, touching: 1, giant: 1, tiny: 1, outside: 1, left: 0.10309278350515463, lost: 1 })
  assert.equal(isSuspicious(numbers), true)
})

test('a clean page is not suspicious', () => {
  const owner = block('a'.repeat(80))
  const made = line(owner, 10, 60, 30, 10)
  const sheet = { W: 100, H: 100, lines: [made], left: [] }
  assert.deepEqual(numbersOf(sheet, [owner]), { lines: 1, touching: 0, giant: 0, tiny: 0, outside: 0, left: 0, lost: 0 })
  assert.equal(isSuspicious(numbersOf(sheet, [owner])), false)
})

test('a set line over print that stays on the page is touching', () => {
  const owner = block('a'.repeat(80))
  const made = line(owner, 10, 60, 30, 10)
  const print = (base, x0 = 0.2, x1 = 0.5) => ({ base, h: 0.1, x0, x1 })
  const touching = (others) => numbersOf({ W: 100, H: 100, lines: [made], left: [], others }, [owner]).touching
  assert.equal(touching([print(0.28)]), 1)
  assert.equal(touching([print(0.45)]), 0)
  assert.equal(touching([print(0.28, 0.7, 0.9)]), 0)
  assert.equal(touching([{ base: 0.28, x0: 0.2, x1: 0.5 }]), 0)
})
