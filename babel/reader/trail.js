import { isGone, resolve } from './prints.js'
import { webAddress } from './anchors.js'

const LETTERS = /[\p{L}\p{N}]/gu
const NAME = /^<[\w:.-]+/
const LANGUAGE = /\s(?:xml:)?lang\s*=\s*(?:"[^"]*"|'[^']*')/gi
const SCHEME = /^[a-z][\w+.-]*:|^\/\//i
const NEAR = 4000
const SHORT = { letters: 4, near: 40 }
const FAR = 3000
const OF_A_NOTE = 1000

export const lettersIn = (text) => [...text.normalize('NFC').matchAll(LETTERS)].map(([letter]) => (letter.length > 1 ? '\ufffd' : letter)).join('')

export function tagger(plain) {
  const files = new Map()
  let count = 0
  const tag = (name, file, gone) => {
    const kept = file.texts.filter((text) => !isGone(text, gone))
    const codes = new Map()
    for (const { owner } of kept) if (owner && !codes.has(owner)) codes.set(owner, `z${count += 1}`)
    const texts = file.texts.map((text) => (isGone(text, gone) ? { letters: '' } : { letters: lettersIn(plain(file.source.slice(text.at, text.end))), code: codes.get(text.owner) }))
    files.set(name, { elements: file.elements, texts })
    return [...codes].flatMap(([{ at, inner }, code]) => {
      const written = file.source.slice(at, inner)
      const start = at + NAME.exec(written)[0].length
      const others = [...written.matchAll(LANGUAGE)].map(({ 0: found, index }) => [at + index, at + index + found.length, ''])
      return [[start, start, ` xml:lang="${code}"`], ...others]
    })
  }
  return { files, tag }
}

function lay(files) {
  const owners = new Map()
  const starts = new Map()
  const ends = new Map()
  let all = ''
  for (const [name, { texts }] of files) {
    starts.set(name, texts.map(({ letters, code }) => {
      const at = all.length
      if (letters && code) {
        const own = owners.get(code) ?? { letters: '', parts: [], cursor: 0 }
        own.parts.push({ from: own.letters.length, at, count: letters.length })
        own.letters += letters
        owners.set(code, own)
      }
      all += letters
      return at
    }))
    starts.get(name).push(all.length)
    ends.set(name, all.length)
  }
  return { owners, starts, ends, all }
}

const runsOf = ({ runs, rows }) => runs ?? (rows ?? []).flat().flatMap((cell) => cell.runs)

function piecesOf({ blocks, notes }, { owners, all }) {
  const pieces = []
  const lengths = []
  let cursor = 0
  const put = (letters, code, block, at) => {
    const own = owners.get(code)
    const from = own ? own.letters.indexOf(letters, own.cursor) : -1
    if (from >= 0) {
      own.cursor = from + letters.length
      for (const part of own.parts) {
        const [low, high] = [Math.max(from, part.from), Math.min(own.cursor, part.from + part.count)]
        if (low < high) pieces.push({ from: part.at + low - part.from, count: high - low, block, at: at + low - from })
      }
      cursor = pieces.at(-1).from + pieces.at(-1).count
      return
    }
    const found = all.indexOf(letters, cursor)
    if (found < 0 || found - cursor > (letters.length < SHORT.letters ? SHORT.near : NEAR)) return
    pieces.push({ from: found, count: letters.length, block, at })
    cursor = found + letters.length
  }
  const go = (block, index) => {
    let said = ''
    for (const { t, l } of runsOf(block)) {
      const letters = lettersIn(t ?? '')
      if (letters) put(letters, l, index, said.length)
      said += letters
    }
    return said
  }
  const words = new Map()
  blocks.forEach((block, index) => {
    const said = go(block, index)
    words.set(index, said)
    lengths.push(said.length)
  })
  ;[...notes.values()].forEach((note, k) => note.forEach((block, q) => {
    const index = -(OF_A_NOTE * (k + 1) + q)
    words.set(index, go(block, index))
  }))
  return { pieces: pieces.sort((a, b) => a.from - b.from), words, lengths }
}

function firstFrom(pieces, place) {
  let [low, high] = [0, pieces.length]
  while (low < high) {
    const middle = (low + high) >> 1
    if (pieces[middle].from + pieces[middle].count > place) high = middle
    else low = middle + 1
  }
  return low
}

function spans(pieces, from, to) {
  const found = new Map()
  for (let k = firstFrom(pieces, from); k < pieces.length && pieces[k].from < to; k += 1) {
    const { from: start, count, block, at } = pieces[k]
    const [low, high] = [at + Math.max(0, from - start), at + Math.min(count, to - start)]
    const known = found.get(block)
    found.set(block, known ? [Math.min(known[0], low), Math.max(known[1], high)] : [low, high])
  }
  return found
}

export function trace(story, files) {
  const laid = lay(files)
  const { pieces, words, lengths } = piecesOf(story, laid)
  const names = new Map([...files].map(([name, { elements }]) => {
    const ids = new Map()
    for (const element of elements) for (const id of [element.attributes.id, element.tag === 'a' ? element.attributes.name : undefined]) if (id && !ids.has(id)) ids.set(id, element.first)
    return [name, ids]
  }))
  const placeOf = (name, id) => {
    const place = laid.starts.get(name)[names.get(name).get(id) ?? 0]
    const piece = pieces[firstFrom(pieces, place)]
    if (!piece || piece.from >= laid.ends.get(name) || piece.from - place > FAR) return null
    return [piece.block, piece.at + Math.max(0, place - piece.from)]
  }
  const links = []
  for (const [name, { elements }] of files) {
    for (const { tag, attributes: { href }, first, last } of elements) {
      if (tag !== 'a' || !href || first >= last) continue
      const isOut = SCHEME.test(href.trim())
      const [file, id] = isOut ? [] : resolve(name, href)
      const to = isOut ? webAddress(href) : files.has(file) ? placeOf(file, id) : null
      if (!to) continue
      for (const [block, [from, end]] of spans(pieces, laid.starts.get(name)[first], laid.starts.get(name)[last])) {
        if (isOut || to[0] !== block || Math.abs(to[1] - from) > 1) links.push({ block, at: from, words: words.get(block).slice(from, end), isTable: !!story.blocks[block]?.rows, to })
      }
    }
  }
  return { links, lengths }
}
