const END = 0x06054b50
const ENTRY = 0x02014b50
const utf8 = { from: new TextDecoder(), to: new TextEncoder() }

function record(fields) {
  const bytes = new Uint8Array(fields.reduce((sum, [size]) => sum + size, 0))
  const view = new DataView(bytes.buffer)
  let at = 0
  for (const [size, value] of fields) {
    if (size === 2) view.setUint16(at, value, true)
    else view.setUint32(at, value, true)
    at += size
  }
  return bytes
}

export function repack(archive, changed) {
  const view = new DataView(archive.buffer, archive.byteOffset, archive.byteLength)
  let end = archive.length - 22
  while (end >= 0 && view.getUint32(end, true) !== END) end -= 1
  const [count, start] = [view.getUint16(end + 10, true), view.getUint32(end + 16, true)]
  const parts = [archive.subarray(0, start)]
  const list = []
  let size = start
  for (let at = start, k = 0; k < count && view.getUint32(at, true) === ENTRY; k += 1) {
    const lengths = [28, 30, 32].map((place) => view.getUint16(at + place, true))
    const entry = archive.slice(at, at + 46 + lengths[0] + lengths[1] + lengths[2])
    const name = utf8.from.decode(entry.subarray(46, 46 + lengths[0]))
    at += entry.length
    if (changed.has(name)) {
      const data = utf8.to.encode(changed.get(name))
      const about = new DataView(entry.buffer)
      about.setUint16(10, 0, true)
      about.setUint32(20, data.length, true)
      about.setUint32(24, data.length, true)
      about.setUint32(42, size, true)
      const title = entry.subarray(46, 46 + lengths[0])
      const head = record([[4, 0x04034b50], [2, 20], [2, 0x0800], [2, 0], [4, 0], [4, 0], [4, data.length], [4, data.length], [2, title.length], [2, 0]])
      parts.push(head, title, data)
      size += head.length + title.length + data.length
    }
    list.push(entry)
  }
  const length = list.reduce((sum, entry) => sum + entry.length, 0)
  const last = record([[4, END], [2, 0], [2, 0], [2, list.length], [2, list.length], [4, length], [4, size], [2, 0]])
  const whole = new Uint8Array(size + length + last.length)
  let at = 0
  for (const part of [...parts, ...list, last]) {
    whole.set(part, at)
    at += part.length
  }
  return whole
}
