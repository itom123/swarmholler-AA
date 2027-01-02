import { apart, between, lengthOf, resampled, sizeOf, turnAt } from './curves.js'

const LOOSE = { size: 0.02, bend: 0.075, gap: 0.3, off: 0.17 }
const STRICT = { size: 0.06, bend: 0.018, gap: 0.16, off: 0.085 }
const LEVEL = 4 * (Math.PI / 180)
const RULED = 15 * (Math.PI / 180)
const UPRIGHT = 9 * (Math.PI / 180)
const SQUARE = 18 * (Math.PI / 180)
const ROUND = 0.86
const EVEN = 0.9
const FLAT = 0.011
const LOOP = 72
const TAIL = 0.28
const ONE_TURN = [1.5 * Math.PI, 2.6 * Math.PI]
const EPSILON = 0.06
const SIDE = 9
const STILL = 0.012
const NEAR = 2
const EDGE = 0.6
const MOST_EDGES = 2
const MOST_LEFT = 0.24
const WAVE = { tops: 3, high: 0.005, flat: 0.02, uneven: 0.4, points: 240, dots: 12 }

const minus = (a, b) => [a[0] - b[0], a[1] - b[1]]
const plus = (a, b) => [a[0] + b[0], a[1] + b[1]]
const turned = ([x, y], angle) => [x * Math.cos(angle) - y * Math.sin(angle), x * Math.sin(angle) + y * Math.cos(angle)]
const angleOf = ([x, y]) => Math.atan2(y, x)
const rootMean = (list) => Math.sqrt(list.reduce((sum, value) => sum + value * value, 0) / list.length)
const nearest = (angle, step) => Math.round(angle / step) * step
const levelled = (angle, within, step = Math.PI / 2) => (Math.abs(angle - nearest(angle, step)) < within ? nearest(angle, step) : angle)

function offLine(point, a, b) {
  const [along, to] = [minus(b, a), minus(point, a)]
  return Math.abs(along[0] * to[1] - along[1] * to[0]) / (Math.hypot(...along) || 1)
}

const lineAt = (from, way, angle) => ({ kind: 'line', from, to: plus(from, turned([Math.hypot(...way), 0], angle)) })

export function lineTo(from, to) {
  const way = minus(to, from)
  return lineAt(from, way, levelled(angleOf(way), LEVEL))
}

export function ruled(from, to) {
  const way = minus(to, from)
  return lineAt(from.slice(0, 2), way, nearest(angleOf(way), RULED))
}

function lineIn(points, { bend }) {
  const [from, to] = [points[0], points.at(-1)]
  const chord = apart(from, to)
  if (chord < lengthOf(points) * (1 - 2 * bend)) return null
  if (Math.max(...points.map((point) => offLine(point, from, to))) > bend * chord) return null
  const line = lineTo(from, to)
  const lift = minus(between(from, to, 0.5), between(line.from, line.to, 0.5))
  return { ...line, from: plus(line.from, lift), to: plus(line.to, lift) }
}

const meanOf = (list) => list.reduce((sum, value) => sum + value, 0) / list.length
const spreadOf = (list) => rootMean(list.map((value) => value - meanOf(list))) / Math.abs(meanOf(list))

function topsOf(flat, least) {
  const tops = []
  let [low, high, way] = [flat[0], flat[0], 0]
  for (const point of flat) {
    if (point[1] > high[1]) high = point
    if (point[1] < low[1]) low = point
    if (way <= 0 && point[1] - low[1] > least) {
      if (way) tops.push(low)
      way = 1
      high = point
    } else if (way >= 0 && high[1] - point[1] > least) {
      if (way) tops.push(high)
      way = -1
      low = point
    }
    if (way > 0) low = point
    if (way < 0) high = point
  }
  return tops
}

function waveIn(points) {
  const [from, to] = [points[0], points.at(-1)]
  const [chord, angle] = [apart(from, to), angleOf(minus(to, from))]
  const flat = resampled(points, WAVE.points).map((point) => turned(minus(point, from), -angle))
  const tops = topsOf(flat, Math.max(WAVE.high, WAVE.flat * chord))
  if (tops.length < WAVE.tops) return null
  const [steps, falls] = [0, 1].map((axis) => tops.slice(1).map((top, k) => Math.abs(top[axis] - tops[k][axis])))
  const isOnward = tops.every((top, k) => !k || top[0] > tops[k - 1][0])
  if (!isOnward || Math.max(spreadOf(steps), spreadOf(falls)) > WAVE.uneven) return null
  const middle = (tops.length - 1) / 2
  const step = tops.reduce((sum, [x], k) => sum + (k - middle) * x, 0) / tops.reduce((sum, _, k) => sum + (k - middle) ** 2, 0)
  const centre = meanOf(tops.map(([x]) => x))
  const level = meanOf(tops.slice(1).map(([, y], k) => (y + tops[k][1]) / 2))
  const high = (meanOf(falls) / 2) * Math.sign(tops[0][1] - tops[1][1])
  const [way, lift] = [levelled(angle, LEVEL), turned([0, level], angle)]
  return { kind: 'wave', from: plus(from, lift), long: chord, angle: way, first: centre - middle * step, step, high }
}

function loopIn(points, { gap }) {
  const tail = Math.floor(points.length * TAIL)
  let best = null
  for (let i = 0; i <= tail; i += 1) {
    for (let j = points.length - 1 - tail; j < points.length; j += 1) {
      const far = apart(points[i], points[j])
      const cost = far + 0.12 * (lengthOf(points.slice(0, i + 1)) + lengthOf(points.slice(j)))
      if (!best || cost < best.cost) best = { i, j, far, cost }
    }
  }
  const loop = points.slice(best.i, best.j + 1)
  if (loop.length < points.length * (1 - MOST_LEFT)) return null
  return best.far <= gap * sizeOf(loop) ? resampled([...loop, loop[0]], LOOP + 1).slice(0, -1) : null
}

const turnsOf = (loop, reach) => {
  const ring = [...loop.slice(-reach), ...loop, ...loop.slice(0, reach)]
  return loop.map((_, k) => turnAt(ring, k + reach, reach))
}

function turnsOnce(loop) {
  const all = Math.abs(turnsOf(loop, 1).reduce((sum, turn) => sum + turn, 0))
  return all > ONE_TURN[0] && all < ONE_TURN[1]
}

function edgesOf(loop) {
  const turns = turnsOf(loop, NEAR).map(Math.abs)
  return turns.filter((turn, k) => turn > EDGE && turns.every((other, i) => other <= turn || Math.min(Math.abs(i - k), loop.length - Math.abs(i - k)) > NEAR)).length
}

function ellipseOf(loop) {
  let [area, x, y, xx, xy, yy] = [0, 0, 0, 0, 0, 0]
  loop.forEach(([ax, ay], k) => {
    const [bx, by] = loop[(k + 1) % loop.length]
    const cross = ax * by - bx * ay
    area += cross / 2
    x += ((ax + bx) * cross) / 6
    y += ((ay + by) * cross) / 6
    xx += ((ax * ax + ax * bx + bx * bx) * cross) / 12
    yy += ((ay * ay + ay * by + by * by) * cross) / 12
    xy += ((ax * by + 2 * ax * ay + 2 * bx * by + bx * ay) * cross) / 24
  })
  if (Math.abs(area) < 1e-7) return null
  const centre = [x / area, y / area]
  const [a, b, c] = [xx / area - centre[0] ** 2, xy / area - centre[0] * centre[1], yy / area - centre[1] ** 2]
  const [middle, spread] = [(a + c) / 2, Math.hypot((a - c) / 2, b)]
  if (middle <= spread) return null
  return { kind: 'ellipse', centre, wide: 2 * Math.sqrt(middle + spread), high: 2 * Math.sqrt(middle - spread), angle: Math.atan2(2 * b, a - c) / 2 }
}

const offEllipse = ({ centre, wide, high, angle }) => (point) => {
  const [x, y] = turned(minus(point, centre), -angle)
  return Math.abs((x / wide) ** 2 + (y / high) ** 2 - 1) / (2 * Math.hypot(x / wide ** 2, y / high ** 2) || 1)
}

function tidyEllipse(ellipse) {
  const { wide, high } = ellipse
  if (high / wide > ROUND) return { ...ellipse, wide: Math.sqrt(wide * high), high: Math.sqrt(wide * high), angle: 0 }
  return { ...ellipse, angle: levelled(ellipse.angle, UPRIGHT) }
}

function farthest(points, from, to) {
  let best = { off: 0, k: -1 }
  for (let k = from + 1; k < to; k += 1) {
    const off = offLine(points[k], points[from], points[to])
    if (off > best.off) best = { off, k }
  }
  return best
}

function cornersBetween(points, from, to, epsilon) {
  const { off, k } = farthest(points, from, to)
  return off > epsilon ? [...cornersBetween(points, from, k, epsilon), k, ...cornersBetween(points, k, to, epsilon)] : []
}

function sideOf(points) {
  const inner = points.slice(Math.floor(points.length * 0.15), Math.ceil(points.length * 0.85))
  const middle = inner.reduce(plus, [0, 0]).map((sum) => sum / inner.length)
  const [xx, xy, yy] = inner.reduce(([a, b, c], point) => {
    const [x, y] = minus(point, middle)
    return [a + x * x, b + x * y, c + y * y]
  }, [0, 0, 0])
  return { middle, angle: Math.atan2(2 * xy, xx - yy) / 2 }
}

function crossing(one, other) {
  const [a, b] = [one, other].map(({ angle }) => [Math.cos(angle), Math.sin(angle)])
  const cross = a[0] * b[1] - a[1] * b[0]
  if (Math.abs(cross) < 0.2) return null
  const way = minus(other.middle, one.middle)
  const along = (way[0] * b[1] - way[1] * b[0]) / cross
  return plus(one.middle, [a[0] * along, a[1] * along])
}

function polygonOf(loop) {
  const size = sizeOf(loop)
  const start = loop.reduce((best, point, k) => (apart(point, loop[0]) > apart(loop[best], loop[0]) ? k : best), 0)
  const ring = [...loop.slice(start), ...loop.slice(0, start + 1)]
  const far = ring.reduce((best, point, k) => (apart(point, ring[0]) > apart(ring[best], ring[0]) ? k : best), 0)
  const all = [0, ...cornersBetween(ring, 0, far, EPSILON * size), far, ...cornersBetween(ring, far, ring.length - 1, EPSILON * size)]
  if (all.length < 3 || all.length > 4) return null
  const sides = all.map((from, k) => sideOf(k + 1 < all.length ? ring.slice(from, all[k + 1] + 1) : ring.slice(from)))
  const corners = all.map((at, k) => {
    const found = crossing(sides.at(k - 1), sides[k])
    return found && apart(found, ring[at]) < 0.2 * size ? found : ring[at]
  })
  return { kind: 'polygon', corners }
}

const offPolygon = ({ corners }) => (point) => Math.min(...corners.map((a, k) => {
  const b = corners[(k + 1) % corners.length]
  const way = minus(b, a)
  const along = Math.min(1, Math.max(0, (minus(point, a)[0] * way[0] + minus(point, a)[1] * way[1]) / (way[0] ** 2 + way[1] ** 2 || 1)))
  return apart(point, between(a, b, along))
}))

function tidyPolygon(polygon) {
  const { corners } = polygon
  if (corners.length !== 4) return polygon
  const ways = corners.map((corner, k) => minus(corners[(k + 1) % 4], corner))
  const isSquare = ways.every((way, k) => {
    const turn = angleOf(ways[(k + 1) % 4]) - angleOf(way)
    return Math.abs(Math.abs(Math.atan2(Math.sin(turn), Math.cos(turn))) - Math.PI / 2) < SQUARE
  })
  if (!isSquare) return polygon
  const [sin, cos] = ways.reduce(([a, b], way) => [a + Math.hypot(...way) * Math.sin(4 * angleOf(way)), b + Math.hypot(...way) * Math.cos(4 * angleOf(way))], [0, 0])
  const angle = levelled(Math.atan2(sin, cos) / 4, UPRIGHT)
  const flat = corners.map((corner) => turned(corner, -angle))
  const middle = flat.reduce(plus, [0, 0]).map((sum) => sum / 4)
  let half = [0, 1].map((k) => flat.reduce((sum, corner) => sum + Math.abs(corner[k] - middle[k]), 0) / 4)
  if (Math.min(...half) / Math.max(...half) > EVEN) half = [0, 1].map(() => (half[0] + half[1]) / 2)
  return { kind: 'polygon', corners: flat.map((corner) => turned(corner.map((value, k) => middle[k] + Math.sign(value - middle[k]) * half[k]), angle)) }
}

export function shapeIn(points, isHeld) {
  const rule = isHeld ? LOOSE : STRICT
  if (points.length < 5 || sizeOf(points) < rule.size) return null
  const wave = isHeld && waveIn(points)
  if (wave) return wave
  const even = resampled(points, LOOP)
  const line = lineIn(even, rule)
  if (line) return line
  const loop = loopIn(even, rule)
  if (!loop || !turnsOnce(loop)) return null
  const [ellipse, polygon] = [ellipseOf(loop), polygonOf(loop)]
  if (!ellipse || ellipse.high < FLAT) return null
  const [round, straight] = [rootMean(loop.map(offEllipse(ellipse))), polygon ? rootMean(loop.map(offPolygon(polygon))) : Infinity]
  const scale = Math.sqrt(ellipse.wide * ellipse.high)
  if (straight < 0.8 * round) return isHeld && straight < rule.off * scale ? tidyPolygon(polygon) : null
  return round < rule.off * scale && (isHeld || edgesOf(loop) <= MOST_EDGES) ? tidyEllipse(ellipse) : null
}

function startingAt(points, first) {
  const start = points.reduce((best, point, k) => (apart(point, first) < apart(points[best], first) ? k : best), 0)
  return [...points.slice(start), ...points.slice(0, start)]
}

const areaOf = (points) => points.reduce((sum, [x, y], k) => { const [nx, ny] = points[(k + 1) % points.length]; return sum + x * ny - nx * y }, 0)

export function drawn(shape, like) {
  if (shape.kind === 'line') return Array.from({ length: SIDE }, (_, k) => between(shape.from, shape.to, k / (SIDE - 1)))
  if (shape.kind === 'wave') {
    const { from, long, angle, first, step, high } = shape
    const count = Math.max(SIDE, Math.round((WAVE.dots * long) / step))
    return Array.from({ length: count + 1 }, (_, k) => {
      const x = (long * k) / count
      return plus(from, turned([x, high * Math.cos((Math.PI * (x - first)) / step)], angle))
    })
  }
  const isBack = areaOf(like) < 0
  if (shape.kind === 'ellipse') {
    const { centre, wide, high, angle } = shape
    const [x, y] = turned(minus(like[0], centre), -angle)
    const from = Math.atan2(y / high, x / wide)
    return Array.from({ length: LOOP + 2 }, (_, k) => {
      const at = from + ((isBack ? -k : k) * 2 * Math.PI) / LOOP
      return plus(centre, turned([wide * Math.cos(at), high * Math.sin(at)], angle))
    })
  }
  const corners = startingAt(areaOf(shape.corners) < 0 === isBack ? shape.corners : shape.corners.toReversed(), like[0])
  return [...corners, corners[0]].flatMap((corner, k, all) => [corner, corner, corner, ...(all[k + 1] ? Array.from({ length: SIDE - 2 }, (_, i) => between(corner, all[k + 1], (i + 1) / (SIDE - 1))) : [])])
}

export function pulled(shape, from, to) {
  const way = minus(to, from)
  const far = Math.hypot(...way)
  if (far < STILL) return shape
  if (shape.kind === 'line') return lineTo(shape.from, to)
  if (shape.kind === 'wave') {
    const line = lineTo(shape.from, to)
    return { ...shape, angle: angleOf(minus(line.to, line.from)), long: Math.max(shape.step, apart(line.from, line.to)) }
  }
  const end = plus(from, way.map((part) => part * (1 - STILL / far)))
  const centre = shape.centre ?? shape.corners.reduce(plus, [0, 0]).map((sum) => sum / shape.corners.length)
  const [before, after] = [minus(from, centre), minus(end, centre)]
  const size = Math.min(6, Math.max(0.15, Math.hypot(...after) / (Math.hypot(...before) || 1)))
  const turn = angleOf(after) - angleOf(before)
  const angle = Math.abs(Math.atan2(Math.sin(turn), Math.cos(turn))) < UPRIGHT ? 0 : turn
  if (shape.kind === 'ellipse') return { ...shape, wide: shape.wide * size, high: shape.high * size, angle: shape.angle + angle }
  return { ...shape, corners: shape.corners.map((corner) => plus(centre, turned(minus(corner, centre).map((part) => part * size), angle))) }
}
