const HIGH = 900
const CELL = 24
const TILTS = { most: 0.045, coarse: 0.005, fine: 0.00125, least: 0.0016 }
const MOST_POINTS = 60_000
const SOLID = 0.82
const REACH = 1.35
const NEAR = 0.34
const DRAWN = 0.012
const GROWN = 0.25
const GROWTH = [0, ...[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].flatMap((k) => [0.005 * k, -0.005 * k])]

const clamp = (value, least, most) => Math.min(most, Math.max(least, value))

export function inkMap({ data, width, height }, most = HIGH) {
  const step = Math.max(1, height / most)
  const [wide, high] = [Math.floor(width / step), Math.floor(height / step)]
  const light = new Uint8Array(wide * high)
  const reach = Math.max(1, Math.floor(step))
  for (let y = 0; y < high; y += 1) for (let x = 0; x < wide; x += 1) {
    const [left, top] = [Math.floor(x * step), Math.floor(y * step)]
    let dark = 255
    for (let v = top; v < Math.min(height, top + reach); v += 1) for (let u = left; u < Math.min(width, left + reach); u += 1) {
      const at = 4 * (v * width + u)
      const value = (77 * data[at] + 150 * data[at + 1] + 29 * data[at + 2]) >> 8
      if (value < dark) dark = value
    }
    light[y * wide + x] = dark
  }
  const [cols, rows] = [Math.ceil(wide / CELL), Math.ceil(high / CELL)]
  const paper = new Uint8Array(cols * rows)
  const counts = new Uint16Array(256)
  for (let row = 0; row < rows; row += 1) for (let col = 0; col < cols; col += 1) {
    counts.fill(0)
    let all = 0
    for (let y = row * CELL; y < Math.min(high, (row + 1) * CELL); y += 1) for (let x = col * CELL; x < Math.min(wide, (col + 1) * CELL); x += 1) { counts[light[y * wide + x]] += 1; all += 1 }
    let [value, over] = [255, 0]
    while (value > 0 && (over += counts[value]) < 0.25 * all) value -= 1
    paper[row * cols + col] = value
  }
  const usual = [...paper].sort((one, other) => one - other)[paper.length >> 1]
  const ink = new Uint8Array(wide * high)
  for (let y = 0; y < high; y += 1) for (let x = 0; x < wide; x += 1) {
    const ground = Math.max(paper[Math.floor(y / CELL) * cols + Math.floor(x / CELL)], 0.75 * usual)
    if (light[y * wide + x] < 0.72 * ground) ink[y * wide + x] = 1
  }
  return { ink, wide, high }
}

function pointsIn({ ink, wide, high }, lines) {
  const left = Math.max(0.02, Math.min(...lines.map(({ x0 }) => x0)) - 0.02) * wide
  const right = Math.min(0.98, Math.max(...lines.map(({ x1 }) => x1)) + 0.02) * wide
  const top = Math.max(0.01, Math.min(...lines.map(({ y0 }) => y0)) - 0.03) * high
  const foot = Math.min(0.99, Math.max(...lines.map(({ y1 }) => y1)) + 0.03) * high
  const points = []
  for (let y = Math.floor(top / CELL) * CELL; y < foot; y += CELL) for (let x = Math.floor(left / CELL) * CELL; x < right; x += CELL) {
    const own = []
    for (let v = y; v < Math.min(high, y + CELL); v += 1) for (let u = x; u < Math.min(wide, x + CELL); u += 1) if (ink[v * wide + u]) own.push(u, v)
    if (own.length < 2 * SOLID * CELL * CELL) points.push(...own)
  }
  const skip = Math.max(1, Math.ceil(points.length / 2 / MOST_POINTS))
  return skip === 1 ? points : points.filter((_, k) => (k >> 1) % skip === 0)
}

export function tiltOf(map, lines) {
  const long = lines.filter(({ a, b, down, turned }) => !down && !turned && b - a > 20)
  if (long.length < 4) return 0
  const points = pointsIn(map, long)
  if (points.length < 2000) return 0
  const { wide, high } = map
  const rows = new Float32Array(high + 200)
  const score = (tilt) => {
    rows.fill(0)
    for (let k = 0; k < points.length; k += 2) rows[Math.round(points[k + 1] - tilt * (points[k] - wide / 2)) + 100] += 1
    let sum = 0
    for (let y = 1; y < rows.length; y += 1) sum += (rows[y] - rows[y - 1]) ** 2
    return sum
  }
  let best = { tilt: 0, score: 1.04 * score(0) }
  const look = (tilt) => { const found = score(tilt); if (found > best.score) best = { tilt, score: found } }
  for (let tilt = -TILTS.most; tilt <= TILTS.most + 1e-9; tilt += TILTS.coarse) look(tilt)
  const middle = best.tilt
  for (let tilt = middle - TILTS.coarse; tilt <= middle + TILTS.coarse + 1e-9; tilt += TILTS.fine) look(tilt)
  return Math.abs(best.tilt) < TILTS.least ? 0 : best.tilt
}

const shiftsOf = (tilt, width, whole, from) => {
  const parts = []
  for (let x = 0; x < width; x += 1) {
    const by = Math.round(tilt * (from + x - whole / 2))
    if (parts.at(-1)?.by === by) parts.at(-1).x1 = x + 1
    else parts.push({ by, x0: x, x1: x + 1 })
  }
  return parts
}

export function straightened({ data, width, height }, tilt, { whole = width, from = 0, lead = 0 } = {}) {
  const high = height + 2 * lead
  const made = new Uint8ClampedArray(4 * width * high)
  const parts = shiftsOf(tilt, width, whole, from)
  for (let y = 0; y < high; y += 1) for (const { by, x0, x1 } of parts) {
    const at = 4 * clamp(y - lead + by, 0, height - 1) * width
    made.set(data.subarray(at + 4 * x0, at + 4 * x1), 4 * (y * width + x0))
  }
  return { data: made, width, height: high }
}

export function turnedBack(made, { data, width, height }, tilt, { whole = width, from = 0, lead = 0 } = {}) {
  const parts = shiftsOf(tilt, width, whole, from)
  for (let y = 0; y < height; y += 1) for (const { by, x0, x1 } of parts) {
    const at = 4 * (y + lead - by) * width
    if (at >= 0 && at < made.length) data.set(made.subarray(at + 4 * x0, at + 4 * x1), 4 * (y * width + x0))
  }
}

export const leadOf = (tilt, whole) => (tilt ? Math.ceil(Math.abs(tilt) * whole * 0.5) + 2 : 0)

function sumsOf({ ink, wide, high }, tilt) {
  const sums = new Uint32Array((wide + 1) * (high + 1))
  const by = Int32Array.from({ length: wide }, (_, x) => Math.round(tilt * (x - wide / 2)))
  for (let y = 0; y < high; y += 1) {
    let row = 0
    for (let x = 0; x < wide; x += 1) {
      const from = y + by[x]
      if (from >= 0 && from < high) row += ink[from * wide + x]
      sums[(y + 1) * (wide + 1) + x + 1] = sums[y * (wide + 1) + x + 1] + row
    }
  }
  return (x0, y0, x1, y1) => {
    const [a, b] = [clamp(Math.round(x0), 0, wide), clamp(Math.round(x1), 0, wide)]
    const [c, d] = [clamp(Math.round(y0), 0, high), clamp(Math.round(y1), 0, high)]
    if (b <= a || d <= c) return 0
    const w = wide + 1
    return (sums[d * w + b] - sums[c * w + b] - sums[d * w + a] + sums[c * w + a]) / ((b - a) * (d - c))
  }
}

export function offsetsOf(map, lines, tilt) {
  const { wide, high } = map
  const inkIn = sumsOf(map, tilt)
  const flat = lines.filter(({ down, turned, a, b }) => !down && !turned && b - a > 1)
  if (!flat.length) return new Map()
  const steps = flat.slice(1).map(({ base }, k) => base - flat[k].base).filter((step) => step > 0.004 && step < 0.08).sort((a, b) => a - b)
  const pitch = high * (steps[steps.length >> 1] ?? 1.25 * flat[0].h)
  const [left, right] = [Math.min(...flat.map(({ x0 }) => x0)) * wide, Math.max(...flat.map(({ x1 }) => x1)) * wide]
  const rows = flat.map((line) => {
    const h = clamp(line.h * high, 4, 0.92 * pitch)
    const level = flat.filter((other) => other !== line && Math.abs(other.base - line.base) < 0.4 * line.h)
    const before = Math.max(left, ...level.filter(({ x1 }) => x1 <= line.x0 + 0.01).map(({ x1 }) => x1 * wide))
    const after = Math.min(right, ...level.filter(({ x0 }) => x0 >= line.x1 - 0.01).map(({ x0 }) => x0 * wide))
    return { line, h, x0: line.x0 * wide, x1: line.x1 * wide, before, after, base: line.base * high }
  })
  const fits = ({ h, x0, x1, before, after, base }, by) => {
    const foot = base + by
    const on = inkIn(x0, foot - 0.4 * h, x1, foot)
    const under = inkIn(x0, foot + 0.07 * h, x1, foot + 0.24 * h)
    const over = inkIn(x0, foot - 0.94 * h, x1, foot - 0.76 * h)
    const beside = (x1 + h < after - h ? inkIn(x1 + h, foot - 0.4 * h, after, foot) * Math.min(1, (after - x1) / (6 * h)) : 0) + (x0 - h > before + h ? inkIn(before, foot - 0.4 * h, x0 - h, foot) * Math.min(1, (x0 - before) / (6 * h)) : 0)
    return on - 0.85 * under - 0.25 * over - 0.6 * beside
  }
  const all = rows.reduce((sum, { x0, x1 }) => sum + x1 - x0, 0)
  const middle = high / 2
  const moved = ({ by, grow }, base) => by + grow * (base - middle)
  const scoreOf = (how) => rows.reduce((sum, row) => sum + (row.x1 - row.x0) * fits(row, moved(how, row.base)), 0) / all - DRAWN * Math.abs(how.by / pitch) - GROWN * Math.abs(how.grow)
  let whole = { by: 0, grow: 0, score: -Infinity }
  const look = (by, grow) => {
    const score = scoreOf({ by, grow })
    if (score > whole.score) whole = { by, grow, score }
  }
  for (const grow of rows.length > 7 ? GROWTH : [0]) for (let by = -Math.round(REACH * pitch); by <= REACH * pitch; by += 1) look(by, grow)
  const found = new Map()
  for (const row of rows) {
    const usual = moved(whole, row.base)
    let best = { by: usual, score: -Infinity }
    for (let by = Math.round(usual - NEAR * pitch); by <= usual + NEAR * pitch; by += 1) {
      const score = fits(row, by) - 0.35 * ((by - usual) / pitch) ** 2
      if (score > best.score) best = { by, score }
    }
    if (best.score < 0.02) best.by = usual
    found.set(row.line, best.by / high)
  }
  return found
}
