export const HIGH = 0.016
export function page(rows, { place = 0.66, step = 0.022, down } = {}) {
  let str = ''
  const [xs, xe, lines] = [[], [], []]
  rows.forEach((row, k) => {
    const { text, x0 = 0.1, x1 = 0.9, base = 0.12 + k * step, h = HIGH } = typeof row === 'string' ? { text: row } : row
    const a = str.length
    const wide = (x1 - x0) / text.length
    for (let i = 0; i < text.length; i += 1) { xs.push(x0 + i * wide); xe.push(x0 + (i + 1) * wide) }
    str += `${text}\n`
    xs.push(x1); xe.push(x1)
    lines.push({ a, b: a + text.length, x0, x1, base, h, y0: base - 0.75 * h, y1: base + 0.25 * h })
  })
  return { str, xs, xe, lines, place, ...(down ? { down } : {}) }
}
