export const WIDE = 0.72
export const OUT = 1.2
export const ON = 0.56
export const NOTCH = 0.24
export const MARGIN = 0.3

const LAID = 0.016
const SHADE = 0.007
const BEHIND = { least: 0.03, most: 0.14 }
const SLIP = 0.05
const LOOP = 0.05
const LEAN = 0.16
const BOW = 0.045
const TILT = 0.035
const TUCK = 0.03
const NEAR = 0.02
const COLUMNS = 12
const STEPS = { page: 9, front: 10, fold: 6, back: 7 }
const SHADOW = { columns: 12, page: 8, free: 8 }

const TOP = OUT - LOOP
const ease = (t) => t * t * (3 - 2 * t)
const gap = (a) => LAID + (LOOP - LAID) * ease(Math.min(1, Math.max(0, a / TOP)))
const steps = (count, job) => Array.from({ length: count }, (_, k) => job(k))

const PATH = [
  ...steps(STEPS.page, (k) => ({ share: 1 - k / STEPS.page, a: 0, off: LAID })),
  ...steps(STEPS.front, (k) => (TOP * k) / STEPS.front).map((a) => ({ share: 0, a, off: gap(a) })),
  ...steps(STEPS.fold, (k) => (Math.PI * k) / STEPS.fold).map((turn) => ({ share: 0, a: TOP + LOOP * Math.sin(turn), off: LOOP * Math.cos(turn) })),
  ...steps(STEPS.back, (k) => TOP * (1 - k / STEPS.back)).map((a) => ({ share: 0, a, off: -gap(a) })),
  { share: 0, a: -TUCK, off: -LAID },
]
const FROM_END = PATH.reduce((all, { share, a, off }, k) => {
  const before = PATH[k - 1]
  return [...all, k ? all[k - 1] + Math.hypot(a - ON * share - (before.a - ON * before.share), off - before.off) : 0]
}, [])

export const LONG = FROM_END.at(-1)
export const HEAD = ON / LONG

const endAt = (w) => -ON + NOTCH * (1 - Math.abs(w))
export const tiltOf = (u) => TILT * (2 * ((u * 13.7) % 1) - 1)

function between(marks, last, value) {
  let k = 0
  while (k < last - 1 && marks[k + 1] < value) k += 1
  return [k, Math.min(1, Math.max(0, (value - marks[k]) / (marks[k + 1] - marks[k])))]
}

export function surface({ P, N }, { stations, levels, wide, high, u, side }) {
  const across = stations.length
  const lastRow = levels.length - 1
  const read = (from, i, fi, j, fj) => [0, 1, 2].map((axis) => {
    const at = (row, column) => from[(row * across + column) * 3 + axis]
    const [low, up] = [j, j + 1].map((row) => at(row, i) + (at(row, i + 1) - at(row, i)) * fi)
    return low + (up - low) * fj
  })
  return (x, a, off) => {
    const [i, fi] = between(stations, across - 1, u + x / wide)
    const [j, fj] = between(levels, lastRow, Math.min(1, 1 + a / high))
    const point = read(P, i, fi, j, fj)
    const normal = read(N, i, fi, j, fj)
    const size = side / (Math.hypot(...normal) || 1)
    if (a <= 0) return point.map((value, axis) => value + normal[axis] * size * off)
    const [k, fk] = between(levels, lastRow, 1 - NEAR)
    const along = read(P, i, fi, k, fk).map((value, axis) => point[axis] - value)
    const length = Math.hypot(...along) || 1
    return point.map((value, axis) => value + (along[axis] / length) * a + normal[axis] * size * off)
  }
}

export const upright = (lift) => (x, a, off) => [x, Math.max(0, a) - lift, off]

function turned(x, a, tilt) {
  const [cos, sin] = [Math.cos(tilt), Math.sin(tilt)]
  return [x * cos - a * sin, x * sin + a * cos]
}

function grid(rows, columns, apart = 0) {
  const index = []
  for (let r = 1; r < rows; r += 1) {
    if (r === apart) continue
    for (let c = 1; c < columns; c += 1) {
      const at = r * columns + c
      index.push(at - columns - 1, at - columns, at, at - columns - 1, at, at - 1)
    }
  }
  return index
}

const COUNT = COLUMNS + 1
const wideAt = (c) => (2 * c) / COLUMNS - 1

export const ribbon = {
  count: PATH.length * COUNT,
  index: grid(PATH.length, COUNT),
  uv: PATH.flatMap((_, r) => steps(COUNT, (c) => [c / COLUMNS, FROM_END[r] / LONG])).flat(),
}

export function lay(put, { lift, tilt, side, up }, position, normal) {
  PATH.forEach(({ share, a, off }, r) => {
    for (let c = 0; c < COUNT; c += 1) {
      const w = wideAt(c)
      const [x, along] = turned((w * WIDE) / 2, a + share * endAt(w) + lift, tilt)
      const free = Math.max(0, along) / OUT
      position.set(put(x, along, off + up * (LEAN * free * free + BOW * w * w * Math.min(1, free))), (r * COUNT + c) * 3)
    }
  })
  const at = (r, c, axis) => position[(r * COUNT + c) * 3 + axis]
  for (let r = 0; r < PATH.length; r += 1) {
    const [down, up] = [Math.max(0, r - 1), Math.min(PATH.length - 1, r + 1)]
    for (let c = 0; c < COUNT; c += 1) {
      const [left, right] = [Math.max(0, c - 1), Math.min(COLUMNS, c + 1)]
      const [ax, ay, az] = [0, 1, 2].map((axis) => at(r, right, axis) - at(r, left, axis))
      const [bx, by, bz] = [0, 1, 2].map((axis) => at(up, c, axis) - at(down, c, axis))
      const cross = [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx]
      const size = side / (Math.hypot(...cross) || 1)
      normal.set(cross.map((value) => value * size), (r * COUNT + c) * 3)
    }
  }
}

const FALLS = [
  ...steps(SHADOW.page + 1, (k) => ({ a: -(ON + MARGIN) * (1 - k / SHADOW.page), isFree: false })),
  ...steps(SHADOW.free + 1, (k) => ({ a: ((OUT + MARGIN) * k) / SHADOW.free, isFree: true })),
]

export const shadow = { count: FALLS.length * (SHADOW.columns + 1), index: grid(FALLS.length, SHADOW.columns + 1, SHADOW.page + 1) }

export function shade(put, { lift, tilt, up, way }, position, uv, strength) {
  const flat = ease(Math.min(1, Math.max(0, (Math.abs(up) - 0.5) / 0.4)))
  FALLS.forEach(({ a, isFree }, r) => {
    const height = isFree ? a + lift * (a / (OUT + MARGIN)) : a
    const free = Math.max(0, height) / OUT
    const off = isFree ? -Math.sign(up || 1) * (BEHIND.least + (BEHIND.most - BEHIND.least) * free) : SHADE
    for (let c = 0; c <= SHADOW.columns; c += 1) {
      const x = ((2 * c) / SHADOW.columns - 1) * (WIDE / 2 + MARGIN)
      const at = r * (SHADOW.columns + 1) + c
      const [across, along] = turned(x, height, -tilt)
      position.set(put(x, height, off), at * 3)
      uv.set([across - way * SLIP * free, along - lift], at * 2)
      strength.set([isFree ? flat : 1, 0, 0], at * 3)
    }
  })
}
