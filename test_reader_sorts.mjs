import { test } from 'node:test'
import assert from 'node:assert/strict'

const { lend, namesOf, packsIn, sortsFor } = await import('./babel/reader/sorts.js')
const { isSimplified, ownWord, withGap } = await import('./babel/reader/chinese.js')
const { manuscript } = await import('./babel/reader/manuscript.js')

const INDEX = '山水\n漕溪①\n译者'
const code = (sign) => sign.codePointAt(0)
const faceOf = (name, signs) => ({ name, has: (sign) => signs.includes(String.fromCodePoint(sign)) })

function shop() {
  const asked = []
  const lines = INDEX.split('\n')
  return {
    asked,
    packs: async () => packsIn(INDEX),
    open: async (name) => {
      asked.push(name)
      const [kind, n] = name.split('-')
      if (kind === 'kai' && n === '2') throw new Error('no network')
      return faceOf(name, kind === 'noto' ? 'Ж' : lines[Number(n)])
    },
  }
}

function caseOf(han = null) {
  const roman = faceOf('roman', 'abcdefghijklmnopqrstuvwxyz')
  return {
    han, kai: han && new Map(han), spare: [],
    faceFor(sign) { return this.han?.get(sign) ?? [roman, ...this.spare].find((face) => face.has(sign)) ?? null },
  }
}

test('the signs of the title page that no chapter has get their type', async () => {
  const { asked, packs, open } = shop()
  const body = faceOf('song-0', '山水')
  const type = caseOf(new Map([[code('山'), body]]))
  lend(type, await sortsFor('山 漕溪 ① 译', packs, open))
  assert.equal(type.faceFor(code('漕')).name, 'song-1')
  assert.equal(type.kai.get(code('漕')).name, 'kai-1')
  assert.equal(type.faceFor(code('①')).name, 'song-1')
  assert.equal(type.faceFor(code('山')), body)
  assert.equal(type.faceFor(code('译')).name, 'song-2')
  assert.equal(type.kai.get(code('译')).name, 'song-2')
  assert.ok(!asked.includes('noto-r'))
})

test('a book in Latin letters can name a publisher in other letters', async () => {
  const { packs, open } = shop()
  const type = caseOf()
  lend(type, await sortsFor('press 漕溪 Ж', packs, open))
  assert.equal(type.faceFor(code('溪')).name, 'song-1')
  assert.equal(type.faceFor(code('Ж')).name, 'noto-r')
})

test('a book in the brush hand keeps it on the title page', async () => {
  const { packs, open } = shop()
  const type = caseOf(new Map())
  lend(type, await sortsFor('漕', packs, open), true)
  assert.equal(type.faceFor(code('漕')).name, 'kai-1')
})

test('a plain book asks for nothing', async () => {
  const { asked, packs, open } = shop()
  assert.equal(await sortsFor('The “Harbour” — press, 1999 ©', packs, open), null)
  assert.deepEqual(asked, [])
})

test('the names in the package and the words of a short page of rights are looked at', async () => {
  const files = new Map([
    ['META-INF/container.xml', '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>'],
    ['book.opf', `<package><metadata><dc:title>山</dc:title><dc:creator id="a">漕溪</dc:creator><dc:description>Ж</dc:description></metadata><manifest>${[...Array(20).keys()].map((k) => `<item id="i${k}" href="c${k}.xhtml" media-type="application/xhtml+xml"/>`).join('')}</manifest><spine>${[...Array(20).keys()].map((k) => `<itemref idref="i${k}"/>`).join('')}</spine></package>`],
    ...[...Array(20).keys()].map((k) => [`c${k}.xhtml`, `<html><body><p>${k === 14 ? 'ISBN 1 译者' : 'harbour'}</p></body></html>`]),
  ])
  const archive = { names: [...files.keys()], text: async (name) => files.get(name) ?? null }
  assert.equal(await namesOf(archive), '山\n漕溪')
  assert.equal((await manuscript(archive)).aside, 'ISBN 1 译者\n')
})

test('a list of contents keeps the space after the number of a chapter', () => {
  assert.equal(withGap('第一章 山水'), '第一章\u00a0山水')
  assert.equal(withGap('二　山水'), '二\u00a0山水')
  assert.equal(withGap('前 言'), '前 言')
  assert.equal(withGap('Part 1 山'), 'Part 1 山')
})

test('simplified Chinese gets its own words for the contents and the notes', () => {
  const said = (t, lang) => ({ lang, blocks: [{ k: 'img' }, { runs: [{ t }, { br: 1 }] }] })
  assert.ok(isSimplified(said('这个国家', 'zh')))
  assert.ok(!isSimplified(said('這個國家', 'zh')))
  assert.ok(!isSimplified(said('这', 'zh-TW')))
  assert.deepEqual(['目錄', '註', '山'].map(ownWord), ['目录', '注', '山'])
})
