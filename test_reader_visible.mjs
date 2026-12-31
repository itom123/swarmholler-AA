import assert from 'node:assert/strict'
import test from 'node:test'
import { isTypeSeen } from './babel/reader/visible.js'

const OPS = Object.fromEntries(['save', 'restore', 'transform', 'setTextRenderingMode', 'setGState', 'showText', 'showSpacedText', 'nextLineShowText', 'nextLineSetSpacingShowText', 'paintFormXObjectBegin', 'paintFormXObjectEnd', 'paintImageXObject', 'paintInlineImageXObject', 'paintImageMaskXObject'].map((name, k) => [name, k + 1]))
const VIEW = [0, 0, 600, 800]
const page = (...steps) => ({ fnArray: steps.map(([name]) => OPS[name]), argsArray: steps.map(([, ...given]) => given) })
const letters = (text) => ['showText', [...text].map((unicode) => ({ unicode, isSpace: unicode === ' ' }))]
const picture = (w, h) => [['save'], ['transform', w, 0, 0, h, 0, 0], ['paintImageXObject', 'a', 10, 10], ['restore']]
const isSeen = (...steps) => {
  const { fnArray, argsArray } = page(...steps)
  return isTypeSeen({ fnArray, argsArray: argsArray.map((given, k) => (fnArray[k] === OPS.transform ? given : given.length ? given : null)) }, OPS, VIEW)
}

test('letters on the page are type', () => {
  assert.equal(isSeen(letters('a quiet lake')), true)
  assert.equal(isSeen(...picture(600, 800), letters('a title on a painted page')), true)
  assert.equal(isSeen(letters('a caption'), ...picture(200, 100)), true)
})

test('a page is a scan if its letters are unseen, under a picture, or not there', () => {
  assert.equal(isSeen(['setTextRenderingMode', 3], letters('read by a machine'), ...picture(600, 800)), false)
  assert.equal(isSeen(letters('under the picture'), ...picture(590, 790)), false)
  assert.equal(isSeen(['setGState', [['ca', 0]]], letters('clear as glass')), false)
  assert.equal(isSeen(...picture(600, 800)), false)
})

test('a stamp at the foot of a scan does not make it type', () => {
  assert.equal(isSeen(...picture(600, 800), ['save'], ['setTextRenderingMode', 3], letters('a long page that a machine read letter by letter'), ['restore'], letters('kept by a library')), false)
})

test('what a form changes ends with the form', () => {
  assert.equal(isSeen(['paintFormXObjectBegin', [600, 0, 0, 800, 0, 0]], ['paintFormXObjectEnd'], letters('words'), ['paintImageXObject', 'a', 10, 10]), true)
  assert.equal(isSeen(letters('words'), ['paintFormXObjectBegin', [600, 0, 0, 800, 0, 0]], ['paintImageXObject', 'a', 10, 10], ['paintFormXObjectEnd']), false)
})
