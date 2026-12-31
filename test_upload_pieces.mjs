import { test } from 'node:test'
import assert from 'node:assert/strict'

const { PAUSES_MS, sendInPieces } = await import(new URL('./babel/frontend/src/library/upload-pieces.ts', import.meta.url))

const WISHES = { kind: 'book', filename: 'made-up.pdf', visibility: 'private' }
const file = (size) => new Blob([Uint8Array.from({ length: size }, (_, place) => place % 251)])

function library({ piece = 4, trouble = () => null } = {}) {
  const kept = []
  const asked = []
  const carry = async (method, path, body, onSent) => {
    asked.push(`${method} ${path.replace('/api/v2/items/uploads', '')}`)
    const wrong = trouble(asked.length, method, path)
    if (wrong && !wrong.after) return wrong
    let reply
    if (path.endsWith('/uploads')) reply = { status: 201, data: { id: 'one', received: 0, piece } }
    else if (path.endsWith('/finish')) reply = { status: 201, data: { item: { size: kept.length } } }
    else {
      const bytes = new Uint8Array(await body.arrayBuffer())
      onSent?.(bytes.length)
      if (Number(path.split('at=')[1]) === kept.length) kept.push(...bytes)
      reply = { status: 200, data: { received: kept.length } }
    }
    return wrong?.after ? wrong : reply
  }
  return { asked, kept, carry }
}

const pauses = () => { const taken = []; return { taken, pause: async (ms) => { taken.push(ms) } } }

test('a file goes to the library in pieces and arrives whole', async () => {
  const { asked, kept, carry } = library()
  const shares = []
  const reply = await sendInPieces(file(10), WISHES, carry, (share) => shares.push(share))
  assert.deepEqual(asked, ['POST ', 'PUT /one?at=0', 'PUT /one?at=4', 'PUT /one?at=8', 'POST /one/finish'])
  assert.deepEqual(reply, { status: 201, data: { item: { size: 10 } } })
  assert.deepEqual(kept, Array.from({ length: 10 }, (_, place) => place))
  assert.deepEqual([...shares].sort((a, b) => a - b), shares)
  assert.equal(shares.at(-1), 1)
})

test('no answer, a busy library and a restart are only a pause', async () => {
  for (const status of [0, 408, 429, 500, 502, 503, 524]) {
    const { kept, carry } = library({ trouble: (turn) => (turn % 2 ? { status, data: null } : null) })
    const { taken, pause } = pauses()
    assert.equal((await sendInPieces(file(10), WISHES, carry, undefined, pause)).status, 201, status)
    assert.equal(kept.length, 10)
    assert.deepEqual(taken, Array(5).fill(PAUSES_MS[0]))
  }
})

test('a piece whose answer was lost is not stored twice', async () => {
  const { kept, carry } = library({ trouble: (turn) => (turn === 3 ? { status: 0, data: null, after: true } : null) })
  const { pause } = pauses()
  assert.equal((await sendInPieces(file(10), WISHES, carry, undefined, pause)).status, 201)
  assert.deepEqual(kept, Array.from({ length: 10 }, (_, place) => place))
})

test('a refusal ends the upload at once, and a library that stays away ends it later', async () => {
  for (const [turn, status] of [[1, 413], [2, 404], [3, 403], [5, 409]]) {
    const refusal = { status, data: { error: 'made-up' } }
    const { asked, carry } = library({ trouble: (now) => (now === turn ? refusal : null) })
    assert.deepEqual(await sendInPieces(file(10), WISHES, carry), refusal)
    assert.equal(asked.length, turn)
  }
  const { asked, carry } = library({ trouble: () => ({ status: 0, data: null }) })
  const { taken, pause } = pauses()
  assert.equal((await sendInPieces(file(10), WISHES, carry, undefined, pause)).status, 0)
  assert.deepEqual(taken, PAUSES_MS)
  assert.equal(asked.length, PAUSES_MS.length + 1)
})
