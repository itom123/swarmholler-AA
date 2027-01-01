const WIDE = /[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]/g
const WIDE_ENOUGH = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]/
const WORD = /[^\W_]+|[^\x00-\x7f]+/g
const LEAST = { words: 4, signs: 6 }
const MOST = 1200
const LEAST_LETTERS = 3
const ROOM = { before: 110, after: 150, hit: 76, start: 36, end: 30 }

export const plainLine = (text) => text.replace(/\s+/g, ' ').trim()

export function isLine(text) {
  const signs = text.match(WIDE)?.length ?? 0
  const words = text.replace(WIDE, ' ').match(WORD)?.length ?? 0
  return text.length <= MOST && (signs >= LEAST.signs || words >= LEAST.words)
}

export const isAsked = (text) => text.length <= MOST && (text.length >= LEAST_LETTERS || WIDE_ENOUGH.test(text))

export function piecesOf({ before, hit, after, marks }) {
  const pieces = [[before, false]]
  let at = 0
  for (const [from, to] of marks) {
    pieces.push([hit.slice(at, from), false], [hit.slice(from, to), true])
    at = to
  }
  return [...pieces, [hit.slice(at) + after, false]].filter(([text]) => text)
}

const atWord = (text, from) => { const space = text.indexOf(' '); return space >= 0 && space < from ? text.slice(space + 1) : text }

export function tailOf(text, most) {
  return text.length > most ? `…${atWord(text.slice(-most), most / 2)}` : text
}

export function headOf(text, most) {
  if (text.length <= most) return text
  const cut = text.slice(0, most)
  const space = cut.lastIndexOf(' ')
  return `${(space > most / 2 ? cut.slice(0, space) : cut).replace(/[\s,;:，；：]+$/, '')}…`
}

export function partsOf({ before, hit, after }, isVersion) {
  if (isVersion) return ['', hit, '']
  const short = hit.length > ROOM.hit ? `${headOf(hit, ROOM.start)} ${tailOf(hit, ROOM.end).slice(1)}` : hit
  return [tailOf(before, ROOM.before), short, headOf(after, ROOM.after)]
}

export function openingsOf(line) {
  const words = plainLine(line).split(' ')
  if ((line.match(WIDE)?.length ?? 0) * 2 > line.length) return [line.slice(0, 14), line.slice(0, 7), line.slice(-7)]
  return [words.slice(0, 7), words.slice(0, 4), words.slice(-4)].map((some) => some.join(' '))
}
