const SPEED_HZ = 1
const [SHAKY_HZ, STEADY_HZ] = [9, 1.4]
const [SHAKY_GAIN, STEADY_GAIN] = [70, 26]
const APART = 0.0015
const STEP = 0.004
const CORNER = 0.9
const REACH = 3
const SMALL = 0.03
const [SHARE, WIDEST] = [0.09, 0.02]

export const apart = ([ax, ay], [bx, by]) => Math.hypot(bx - ax, by - ay)
export const between = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
export const lengthOf = (points) => points.reduce((sum, point, k) => (k ? sum + apart(points[k - 1], point) : 0), 0)

export function sizeOf(points) {
  const [xs, ys] = [0, 1].map((k) => points.map((point) => point[k]))
  return Math.hypot(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys))
}

const share = (hz, seconds) => 1 / (1 + 1 / (2 * Math.PI * hz * seconds))

export class Steady {
  constructor(first, strength) {
    this.at = this.raw = first
    this.speed = [0, 0]
    this.low = SHAKY_HZ * (STEADY_HZ / SHAKY_HZ) ** strength
    this.gain = SHAKY_GAIN * (STEADY_GAIN / SHAKY_GAIN) ** strength
    this.isOff = !strength
  }

  next(point, seconds) {
    if (this.isOff) return (this.at = point)
    const calm = share(SPEED_HZ, seconds)
    this.speed = this.speed.map((was, k) => was + ((point[k] - this.raw[k]) / seconds - was) * calm)
    this.raw = point
    const hz = this.low + this.gain * Math.hypot(...this.speed)
    return (this.at = between(this.at, point, share(hz, seconds)))
  }
}

export function thinned(points) {
  const kept = [points[0]]
  for (const point of points) if (apart(kept.at(-1), point) >= APART) kept.push(point)
  if (kept.length > 1 && kept.at(-1) !== points.at(-1)) kept[kept.length - 1] = points.at(-1)
  return kept
}

export function resampled(points, count) {
  const step = lengthOf(points) / (count - 1)
  const made = [points[0]]
  let [k, from, left] = [1, points[0], step]
  while (made.length < count - 1 && k < points.length) {
    const far = apart(from, points[k])
    if (far < left) {
      left -= far
      from = points[k]
      k += 1
    } else {
      from = between(from, points[k], left / far)
      made.push(from)
      left = step
    }
  }
  while (made.length < count) made.push(points.at(-1))
  return made
}

export function turnAt(points, k, reach = REACH) {
  const [before, here, after] = [points[Math.max(0, k - reach)], points[k], points[Math.min(points.length - 1, k + reach)]]
  const angle = Math.atan2(after[1] - here[1], after[0] - here[0]) - Math.atan2(here[1] - before[1], here[0] - before[0])
  return Math.atan2(Math.sin(angle), Math.cos(angle))
}

function cornersOf(points) {
  const turns = points.map((_, k) => (k < REACH || k >= points.length - REACH ? 0 : Math.abs(turnAt(points, k))))
  return turns.flatMap((turn, k) => (turn > CORNER && turn === Math.max(...turns.slice(Math.max(0, k - REACH), k + REACH + 1)) ? [k] : []))
}

function blurred(points, width) {
  const last = points.length - 1
  const reach = Math.min(last, Math.ceil(3 * width))
  const weights = Array.from({ length: reach + 1 }, (_, k) => Math.exp(-(k * k) / (2 * width * width)))
  const beyond = (k) => {
    if (k >= 0 && k <= last) return points[k]
    const [end, mirror] = k < 0 ? [points[0], points[-k]] : [points[last], points[2 * last - k]]
    return [2 * end[0] - mirror[0], 2 * end[1] - mirror[1]]
  }
  return points.map((_, k) => {
    let [x, y, all] = [0, 0, 0]
    for (let by = -reach; by <= reach; by += 1) {
      const [weight, point] = [weights[Math.abs(by)], beyond(k + by)]
      x += weight * point[0]
      y += weight * point[1]
      all += weight
    }
    return [x / all, y / all]
  })
}

function flowing(points, width) {
  if (points.length < 4) return points
  const once = blurred(points, width)
  const twice = blurred(once, width)
  return once.map(([x, y], k) => [2 * x - twice[k][0], 2 * y - twice[k][1]])
}

export function settled(points, strength) {
  const size = sizeOf(points)
  if (!strength || size < SMALL) return points
  const even = resampled(points, Math.max(8, Math.round(lengthOf(points) / STEP) + 1))
  const width = (Math.min(WIDEST, SHARE * size) * Math.min(1, 0.4 + strength)) / STEP
  const stops = [0, ...cornersOf(even), even.length - 1]
  return stops.slice(1).flatMap((stop, k) => flowing(even.slice(stops[k], stop + 1), width).slice(k ? 1 : 0))
}
