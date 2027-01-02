import { apart, between, lengthOf, resampled, sizeOf, turnAt } from './curves.js'

const STEP = 0.003
const SMALL = 0.03
const LADDER = [0.012, 0.017, 0.024, 0.034, 0.048, 0.068, 0.096, 0.135]
const TREMBLE = { pen: 0.0015, touch: 0.0021, mouse: 0.0025 }
const SHARE = 0.07
const [WIDE_TURN, SHARP_TURN] = [6, 2]
const [CORNER, SHARP] = [0.8, 0.6]
const [ROUNDED, CUT] = [0.034, 0.0021]
const PINNED = 1e5
const THIRD = [-1, 3, -3, 1]
const USUAL = 0.3
const LEAST = 2.6
const [BEHIND, AHEAD, SEAM] = [0.16, 0.08, 0.012]

const stiffness = (wave) => (wave / (2 * Math.PI * STEP)) ** 6

function solved(points, stiff, held) {
  const count = points.length
  const bands = Array.from({ length: 4 }, () => new Float64Array(count + 3))
  const [main, one, two, three] = bands
  held.forEach((weight, k) => { main[k] = weight })
  for (let k = 0; k + 3 < count; k += 1) for (let i = 0; i < 4; i += 1) for (let j = i; j < 4; j += 1) bands[j - i][k + i] += stiff[k + 1] * THIRD[i] * THIRD[j]
  const [xs, ys] = [0, 1].map((axis) => Float64Array.from({ length: count + 3 }, (_, k) => (k < count ? points[k][axis] * held[k] : 0)))
  for (let k = 0; k < count; k += 1) {
    const all = main[k]
    const [a, b, c] = [one[k] / all, two[k] / all, three[k] / all]
    main[k + 1] -= a * a * all
    main[k + 2] -= b * b * all
    main[k + 3] -= c * c * all
    one[k + 1] -= a * b * all
    one[k + 2] -= b * c * all
    two[k + 1] -= a * c * all
    one[k] = a
    two[k] = b
    three[k] = c
    for (const line of [xs, ys]) {
      line[k + 1] -= a * line[k]
      line[k + 2] -= b * line[k]
      line[k + 3] -= c * line[k]
      line[k] /= all
    }
  }
  for (let k = count - 1; k >= 0; k -= 1) for (const line of [xs, ys]) line[k] -= (k + 1 < count && one[k] * line[k + 1]) + (k + 2 < count && two[k] * line[k + 2]) + (k + 3 < count && three[k] * line[k + 3])
  return points.map((_, k) => [xs[k], ys[k]])
}

function flowing(points, stiff) {
  const held = points.map((_, k) => (k && k < points.length - 1 ? 1 : PINNED))
  const once = solved(points, stiff, held)
  const rest = solved(points.map((point, k) => [point[0] - once[k][0], point[1] - once[k][1]]), stiff, held)
  return once.map(([x, y], k) => [x + rest[k][0], y + rest[k][1]])
}

function around(list, reach) {
  const sums = [0]
  for (const value of list) sums.push(sums.at(-1) + value)
  return list.map((_, k) => {
    const [from, to] = [Math.max(0, k - reach), Math.min(list.length, k + reach + 1)]
    return (sums[to] - sums[from]) / (to - from)
  })
}

const strayed = (points, line, wave) => around(points.map((point, k) => apart(point, line[k]) ** 2), Math.ceil(wave / 2 / STEP)).map((mean) => Math.sqrt(2 * mean))

function faired(points, tremble) {
  if (points.length < 8) return points
  const tries = LADDER.map((wave) => ({ wave, line: flowing(points, Array(points.length).fill(stiffness(wave))) }))
  const whole = strayed(points, tries.at(-1).line, LADDER.at(-1))
  const limits = whole.map((size) => Math.max(tremble / LEAST, Math.min(tremble, SHARE * size)))
  const waves = Array(points.length).fill(Math.log(LADDER[0] / 2))
  const isOpen = Array(points.length).fill(true)
  for (const { wave, line } of tries) {
    strayed(points, line, wave).forEach((off, k) => {
      isOpen[k] &&= off <= limits[k]
      if (isOpen[k]) waves[k] = Math.log(wave)
    })
  }
  return flowing(points, around(around(waves, 5), 5).map((wave) => stiffness(Math.exp(wave))))
}

function cornersOf(points) {
  const line = flowing(points, Array(points.length).fill(stiffness(ROUNDED)))
  const turn = (k, reach) => Math.abs(turnAt(points, k, reach))
  const cut = points.map((point, k) => (k < SHARP_TURN || k >= points.length - SHARP_TURN ? 0 : apart(point, line[k])))
  const isPeak = (k) => cut[k] === Math.max(...cut.slice(Math.max(0, k - WIDE_TURN), k + WIDE_TURN + 1))
  return cut.flatMap((off, k) => (off > CUT && isPeak(k) && turn(k, WIDE_TURN) > CORNER && turn(k, SHARP_TURN) > SHARP * turn(k, WIDE_TURN) ? [k] : []))
}

const trembleOf = (strength, by) => (TREMBLE[by] ?? TREMBLE.touch) * Math.min(2, 0.4 + (0.6 * strength) / USUAL)
const evenly = (points) => resampled(points, Math.max(8, Math.round(lengthOf(points) / STEP) + 1))

function inParts(even, tremble) {
  const stops = [0, ...cornersOf(even), even.length - 1]
  return stops.slice(1).flatMap((stop, k) => faired(even.slice(stops[k], stop + 1), tremble).slice(k ? 1 : 0))
}

export function settled(points, strength, by) {
  return !strength || sizeOf(points) < SMALL ? points : inParts(evenly(points), trembleOf(strength, by))
}

export class Fair {
  constructor(strength, by) {
    this.tremble = strength && trembleOf(strength, by)
    this.line = []
    this.sure = 0
  }

  follow(even, sure) {
    if (!this.tremble) {
      this.sure = sure
      return (this.line = even)
    }
    const { line } = this
    let first = Math.max(0, this.sure - 1)
    for (let back = 0; first > 0 && back < BEHIND; first -= 1) back += apart(even[first], even[first - 1])
    const points = even.slice(first)
    const way = [0]
    for (let k = 1; k < points.length; k += 1) way.push(way[k - 1] + apart(points[k - 1], points[k]))
    const all = way.at(-1)
    const last = this.sure - 1 - first
    const at = all < SMALL ? (k) => points[k] : this.smooth(points, way)
    const seam = last < 0 ? [0, 0] : [0, 1].map((axis) => line[this.sure - 1][axis] - at(last)[axis])
    line.length = this.sure
    for (let k = last + 1; k < points.length; k += 1) {
      const share = last < 0 ? 0 : Math.exp((way[last] - way[k]) / SEAM) * Math.min(1, (all - way[k]) / SEAM)
      const [x, y] = at(k)
      line.push([x + seam[0] * share, y + seam[1] * share, ...points[k].slice(2)])
    }
    while (this.sure < sure && all - way[this.sure - first] > AHEAD) this.sure += 1
    return line
  }

  smooth(points, way) {
    const path = evenly(points)
    const step = way.at(-1) / (path.length - 1)
    const fair = inParts(path, this.tremble)
    return (k) => {
      const spot = Math.min(path.length - 1.000001, way[k] / step)
      const [low, share] = [Math.floor(spot), spot % 1]
      return [0, 1].map((axis) => points[k][axis] + between([fair[low][axis] - path[low][axis]], [fair[low + 1][axis] - path[low + 1][axis]], share)[0])
    }
  }
}
