import { readEpub } from '../js/type/epub.js'
import { plain, unzip } from '../js/type/markup.js'
import { haveScenes, setScenes } from '../js/type/scenes.js'
import { manuscript } from './manuscript.js'
import { repack } from './repack.js'
import { lettersIn, tagger, trace } from './trail.js'

const UNKNOWN = { w: 100, h: 100 }
const STRANGE = 0.01

function sizeOf(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (bytes.length > 24 && bytes[0] === 0x89 && bytes[1] === 0x50) return { w: view.getUint32(16), h: view.getUint32(20) }
  if (bytes.length > 10 && bytes[0] === 0x47 && bytes[1] === 0x49) return { w: view.getUint16(6, true), h: view.getUint16(8, true) }
  if (bytes[0] !== 0xff || bytes[1] !== 0xd8) return UNKNOWN
  for (let k = 2; k + 9 < bytes.length && bytes[k] === 0xff; k += 2 + view.getUint16(k + 2)) if (bytes[k + 1] >= 0xc0 && bytes[k + 1] <= 0xc2) return { w: view.getUint16(k + 7), h: view.getUint16(k + 5) }
  return UNKNOWN
}

const picture = async (bytes) => sizeOf(bytes)
const wordsOf = (blocks) => blocks.map(({ runs = [] }) => lettersIn(runs.map(({ t = '' }) => t).join('')))
const isSame = (one, other) => one.length === other.length && one.filter((words, k) => words !== other[k]).length <= STRANGE * one.length

export async function linksIn(bytes, edition) {
  if (!haveScenes()) await fetch('../assets/type/scenes.txt').then((answer) => answer.text()).then(setScenes, () => {})
  const archive = unzip(bytes)
  const { files, tag } = tagger(plain)
  const set = await manuscript(archive, 0, edition)
  const marked = await manuscript(archive, 0, edition, tag)
  if (!set || !marked) return null
  const [story, own] = [await readEpub(repack(bytes, marked.changed), { picture }), await readEpub(set.changed.size ? repack(bytes, set.changed) : bytes, { picture })]
  const isLike = (part) => isSame(...[story, own].map((one) => wordsOf(part(one))))
  if (!isLike(({ blocks }) => blocks)) return null
  const found = trace(story, files)
  return isLike(({ notes }) => [...notes.values()].flat()) ? found : { ...found, links: found.links.filter(({ block, to }) => block >= 0 && !(to[0] < 0)) }
}

if (typeof document === 'undefined' && typeof self !== 'undefined' && self.postMessage) {
  self.onmessage = async ({ data: { bytes, edition } }) => {
    try { self.postMessage({ found: await linksIn(new Uint8Array(bytes), edition) }) } catch (failure) { self.postMessage({ failed: failure.message }) }
  }
}
