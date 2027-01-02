export const TICK = 0.004
const PAUSE = 0.03
const SPAN = 6
const SLOW = 0.25
const [AHEAD, SEEN] = [0.014, 8]
const APART = 0.0015
const STEP = 0.004
const REACH = 3

export const apart = ([ax, ay], [bx, by]) => Math.hypot(bx - ax, by - ay)
export const between = (a, b, t) => a.map((value, axis) => value + (b[axis] - value) * t)
export const lengthOf = (points) => points.reduce((sum, point, k) => (k ? sum + apart(points[k - 1], point) : 0), 0)

export function sizeOf(points) {
  const [xs, ys] = [0, 1].map((k) => points.map((point) => point[k]))
  return Math.hypot(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys))
}

function bell(seconds) {
  const width = seconds / TICK
  const reach = Math.ceil(3 * Math.SQRT2 * width)
  const side = (wide) => {
    const weights = Array.from({ length: reach + 1 }, (_, k) => Math.exp(-(k * k) / (2 * wide * wide)))
    const all = 2 * weights.reduce((sum, weight) => sum + weight, 0) - weights[0]
    return weights.map((weight) => weight / all)
  }
  const [once, twice] = [side(width), side(Math.SQRT2 * width)]
  return once.map((weight, k) => 2 * weight - twice[k])
}

export class Trail {
  constructor(first, at, { quick, slow }) {
    this.raw = [first]
    this.even = [[...first, 0]]
    this.tip = first
    this.from = this.now = at
    this.sure = 0
    this.weights = quick ? [bell(quick), bell(slow)] : null
    this.reach = quick ? Math.max(...this.weights.map((list) => list.length)) - 1 + SPAN : SPAN
  }

  add(point, at) {
    const { tip } = this
    const begins = at - this.now > PAUSE ? at - PAUSE : this.now
    for (let next = this.from + this.raw.length * TICK; next <= at; next += TICK) this.raw.push(between(tip, point, Math.max(0, (next - begins) / (at - begins || 1))))
    this.tip = point
    this.now = Math.max(this.now, at)
  }

  at(k, axis) {
    const last = this.raw.length
    if (k < 0) return 2 * this.raw[0][axis] - this.at(-k, axis)
    if (k > last) return 2 * this.tip[axis] - this.at(2 * last - k, axis)
    return k === last ? this.tip[axis] : this.raw[k][axis]
  }

  mean(k, axis, weights) {
    let sum = weights[0] * this.at(k, axis)
    for (let by = 1; by < weights.length; by += 1) sum += weights[by] * (this.at(k - by, axis) + this.at(k + by, axis))
    return sum
  }

  speedAt(k) {
    return Math.hypot(this.at(k + SPAN, 0) - this.at(k - SPAN, 0), this.at(k + SPAN, 1) - this.at(k - SPAN, 1)) / (2 * SPAN * TICK)
  }

  ahead() {
    const last = this.raw.length
    const middle = SEEN / 2
    let all = 0
    const way = [0, 0]
    for (let k = 0; k <= SEEN; k += 1) {
      all += (k - middle) ** 2
      for (const axis of [0, 1]) way[axis] += (k - middle) * this.at(last - SEEN + k, axis)
    }
    const [x, y] = way.map((sum) => (sum / all / TICK) * AHEAD)
    return Math.hypot(x, y) < STEP / 8 ? [] : [0.5, 1].map((share) => [this.tip[0] + x * share, this.tip[1] + y * share])
  }

  follow() {
    const last = this.raw.length
    this.even.length = this.sure
    for (let k = this.sure; k <= last; k += 1) {
      const speed = this.speedAt(k)
      const calm = 1 / (1 + (speed / SLOW) ** 2)
      const made = this.tip.map((_, axis) => {
        if (!this.weights) return this.at(k, axis)
        const [quick, slow] = this.weights
        const steady = this.mean(k, axis, slow)
        return axis > 1 ? steady : steady + (this.mean(k, axis, quick) - steady) * (1 - calm)
      })
      this.even.push([...made, speed])
    }
    this.sure = Math.max(this.sure, last - this.reach)
    return this.even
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
