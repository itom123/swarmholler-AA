import { readEpub } from '/js/type/epub.js'
import { setScenes } from '/js/type/scenes.js'

const DRAWN = { w: 800, h: 600 }

async function whole(name) {
  const parts = []
  for (let k = 0; ; k += 1) {
    const part = await (await fetch(`/${name}/${k}`)).arrayBuffer()
    if (!part.byteLength) return new Uint8Array(await new Blob(parts).arrayBuffer())
    parts.push(part)
  }
}

function sizeInHead(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (bytes.length > 24 && bytes[0] === 0x89 && bytes[1] === 0x50) return { w: view.getUint32(16), h: view.getUint32(20) }
  if (bytes.length > 10 && bytes[0] === 0x47 && bytes[1] === 0x49) return { w: view.getUint16(6, true), h: view.getUint16(8, true) }
  if (bytes[0] !== 0xff || bytes[1] !== 0xd8) return null
  for (let k = 2; k + 9 < bytes.length && bytes[k] === 0xff; k += 2 + view.getUint16(k + 2)) {
    if (bytes[k + 1] >= 0xc0 && bytes[k + 1] <= 0xc2) return { w: view.getUint16(k + 7), h: view.getUint16(k + 5) }
  }
  return null
}

async function picture(bytes, type) {
  const said = sizeInHead(bytes)
  if (said) return said
  if (/svg/.test(type)) return DRAWN
  const image = await createImageBitmap(new Blob([bytes], { type }))
  return { w: image.width, h: image.height }
}

const textOf = (runs) => (runs ?? []).map((run) => (run.br ? ' ' : run.t ?? '')).join('')

window.readStory = async (name) => {
  setScenes(await (await fetch('/assets/type/scenes.txt')).text())
  const book = await whole(name)
  let story
  try {
    story = await readEpub(book, { picture })
  } catch (trouble) {
    return { trouble: String(trouble?.message ?? trouble) }
  }
  const blocks = [...story.blocks, ...[...story.notes.values()].flat()]
  const text = blocks.flatMap(({ runs, cap, rows }) => [textOf(runs), textOf(cap), ...(rows ?? []).flat().map((cell) => textOf(cell.runs))])
  const pictures = blocks.flatMap(({ k, key, runs }) => [...(k === 'img' ? [key] : []), ...(runs ?? []).filter(({ im }) => im).map(({ im }) => im)])
  return { blocks: blocks.length, text: [...text, ...story.rights, story.title, story.subtitle, story.author].filter(Boolean).join(' '), pictures }
}
