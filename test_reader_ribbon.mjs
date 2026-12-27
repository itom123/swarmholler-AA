import { test } from 'node:test'
import assert from 'node:assert/strict'
import { lay, NOTCH, ON, OUT, ribbon, shade, shadow, surface, tiltOf, upright, WIDE } from './babel/reader/ribbon.js'

const [WIDTH, HEIGHT] = [15, 22.6]
const TOP = HEIGHT / 2
const HAIR = 1e-4
const stations = Array.from({ length: 45 }, (_, k) => (k / 44) ** 1.3)
const levels = Array.from({ length: 33 }, (_, k) => k / 32)
const SHAPES = {
  flat: () => 0,
  'round at the spine': (u) => 1.4 * Math.sqrt(Math.max(0, u)) * (1 - 0.6 * u),
  hollow: (u) => 6 * (u - 0.5) ** 2,
}

function page(rise, way = 1) {
  const [P, N] = [[], []]
  for (const v of levels) {
    for (const u of stations) {
      const slope = (rise(u + HAIR) - rise(u - HAIR)) / (2 * HAIR * WIDTH)
      const size = Math.hypot(1, slope)
      P.push(way * u * WIDTH, (v - 0.5) * HEIGHT, rise(u))
      N.push(-slope / size, 0, way / size)
    }
  }
  return { P, N }
}

const on = (leaf, u, side = 1) => surface(leaf, { stations, levels, wide: WIDTH, high: HEIGHT, u, side })
const points = (list) => Array.from({ length: list.length / 3 }, (_, k) => list.slice(3 * k, 3 * k + 3))
const apart = (a, b) => Math.hypot(...a.map((value, k) => value - b[k]))

function laid(put, how = {}) {
  const [position, normal] = [new Float64Array(3 * ribbon.count), new Float64Array(3 * ribbon.count)]
  lay(put, { lift: 0, tilt: 0, side: 1, up: 1, ...how }, position, normal)
  return { position: points(position), normal: points(normal) }
}

function heightOver({ P }, [x, y, z], way = 1) {
  const u = (way * x) / WIDTH
  const i = Math.max(0, stations.findLastIndex((station) => station <= u))
  const next = Math.min(stations.length - 1, i + 1)
  const share = (u - stations[i]) / (stations[next] - stations[i] || 1)
  assert.ok(y < TOP + 1)
  return z - (P[3 * i + 2] + (P[3 * next + 2] - P[3 * i + 2]) * share)
}

for (const [name, rise] of Object.entries(SHAPES)) {
  for (const [side, way] of [['right', 1], ['left', -1]]) {
    test(`the ribbon lies on a page that is ${name}, on the ${side}, and the page never cuts it`, () => {
      const leaf = page(rise, way)
      for (const u of [0.3, 0.45, 0.6, 0.75, 0.88]) {
        const { position } = laid(on(leaf, u, way), { tilt: tiltOf(u), side: way })
        const lower = position.slice(0, position.length / 2).filter(([, y]) => y < TOP - 0.02)
        assert.ok(lower.length > 80)
        const heights = lower.map((point) => heightOver(leaf, point, way))
        assert.ok(Math.min(...heights) > 0.008, `${u}: ${Math.min(...heights)}`)
        assert.ok(Math.max(...heights) < 0.03, `${u}: ${Math.max(...heights)}`)
      }
    })
  }
}

test('its lower end has two points and a notch, and its upper end is folded', () => {
  const { position } = laid(on(page(SHAPES.flat), 0.5))
  const across = ribbon.index[2] - ribbon.index[1]
  const end = position.slice(0, across).map(([, y]) => y - TOP)
  assert.ok(Math.abs(end[0] + ON) < HAIR && Math.abs(end.at(-1) + ON) < HAIR)
  assert.ok(Math.abs(end[(across - 1) / 2] + ON - NOTCH) < HAIR)
  assert.ok(Math.abs(Math.max(...position.map(([, y]) => y - TOP)) - OUT) < HAIR)
  assert.ok(Math.abs(position[across - 1][0] - position[0][0] - WIDE) < HAIR)
})

test('light falls on the side that the reader sees', () => {
  for (const [way, side] of [[1, 1], [-1, -1]]) {
    const { normal } = laid(on(page(SHAPES.flat, way), 0.5, side), { side })
    for (const [, , z] of normal.slice(0, 13 * 9)) assert.ok(z > 0.99)
    for (const one of normal) assert.ok(Math.abs(Math.hypot(...one) - 1) < HAIR)
  }
})

test('a ribbon between closed pages shows nothing below their edge', () => {
  for (const lift of [0, 0.3, 0.55]) {
    const { position } = laid(upright(lift), { lift, tilt: 0.03 })
    assert.ok(Math.min(...position.map(([, y]) => y + lift)) >= 0)
    assert.ok(Math.max(...position.map(([, y]) => y)) > OUT - 0.05)
  }
})

test('a ribbon that is lifted moves up on its page and stays on it', () => {
  const put = on(page(SHAPES.hollow), 0.6)
  const [before, after] = [laid(put), laid(put, { lift: 0.3 })]
  assert.ok(Math.abs(after.position[0][1] - before.position[0][1] - 0.3) < HAIR)
  assert.ok(heightOver(page(SHAPES.hollow), after.position[0]) < 0.03)
})

test('the shadow lies between the page and the ribbon, and goes away while the page stands', () => {
  const leaf = page(SHAPES.flat)
  const cast = (up) => {
    const [position, uv, strength] = [3, 2, 3].map((size) => new Float64Array(size * shadow.count))
    shade(on(leaf, 0.5), { lift: 0, tilt: 0, up, way: 1 }, position, uv, strength)
    return { position: points(position), strength: points(strength).map(([value]) => value) }
  }
  const { position, strength } = cast(1)
  const lower = position.filter(([, y]) => y < TOP - 0.02)
  assert.ok(lower.every(([, , z]) => z > 0 && z < 0.016))
  assert.ok(strength.every((value) => value === 1))
  const standing = cast(0)
  assert.ok(standing.position.every(([, y], k) => (y > TOP + 0.02 ? standing.strength[k] === 0 : true)))
})

test('two ribbons are never laid quite alike, and none is crooked', () => {
  const tilts = Array.from({ length: 40 }, (_, k) => tiltOf(0.3 + 0.0145 * k))
  assert.ok(new Set(tilts.map((tilt) => tilt.toFixed(4))).size > 30)
  assert.ok(tilts.every((tilt) => Math.abs(tilt) <= 0.035))
  assert.ok(apart([0, 0, 0], upright(0)(0, -1, 0)) === 0)
})
