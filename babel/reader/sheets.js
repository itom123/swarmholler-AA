import * as THREE from 'three'
import { LV } from '../js/airleaf.js'
import { makeSkin } from '../js/binding.js'
import { NARC, STATIONS } from '../js/block.js'
import { lightUniforms } from '../js/bookmats.js'
import { PAST, TALL } from './film.js'

const TAIL = 9
const FREE = 12
const CLEAR = 0.014
const NEAR = 0.02
const CURL = [0.06, 0.24]
const TWIST = 0.09
const SKEW = 0.022
const UNEVEN = 0.06
const PRINT = { width: 128, height: 32, ramp: 1.7, body: [0.06, 0.48, 0.7], onDark: 0.3, round: 0.07 }
const CAST = { wide: 0.6, past: 0.6, sink: 0.03, dark: 0.36 }
const BODY = 'gl_FragColor = vec4(folioOut(c), opacity);'

const clamp = (value, low, high) => Math.min(high, Math.max(low, value))
const ease = (t) => t * t * (3 - 2 * t)
const mixed = (from, to, share) => from + (to - from) * share

export function chanceOf(text) {
  let all = 2166136261
  for (let k = 0; k < text.length; k += 1) all = Math.imul(all ^ text.charCodeAt(k), 16777619)
  return [0, 8, 16, 24].map((by) => ((all >>> by) & 255) / 255)
}

const densityAt = (u) => (u < 0.5 ? mixed(PRINT.body[0], PRINT.body[1], ease(2 * u)) : mixed(PRINT.body[1], PRINT.body[2], ease(2 * u - 1)))

function printed() {
  const { width, height, round } = PRINT
  const data = new Uint8Array(4 * width * height)
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const [u, v] = [x / (width - 1), (y + 0.5) / height]
      const [end, side] = [2 * (1 - u) * PAST, Math.min(v, 1 - v) * TALL]
      const far = Math.hypot(Math.max(0, round - end), Math.max(0, round - side))
      const rim = 1 - 0.16 * Math.exp(-((side / 0.022) ** 2)) - 0.16 * Math.exp(-((end / 0.022) ** 2))
      const gleam = 1 + 0.07 * Math.exp(-(((v - 0.86) / 0.06) ** 2))
      data.set([...Array(3).fill(Math.round(255 * clamp(0.93 * rim * gleam, 0, 1))), Math.round(255 * densityAt(u) * clamp((round - far) / 0.02 + 0.5, 0, 1))], 4 * (y * width + x))
    }
  }
  return Object.assign(new THREE.DataTexture(data, width, height), { colorSpace: THREE.SRGBColorSpace, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, needsUpdate: true })
}

function body() {
  const made = makeSkin({ map: printed(), tinted: true, face: [PAST, TALL], rough: 0.3, gloss: 1.5, opacity: 0.999, byThePage: true })
  made.uniforms.onDark = lightUniforms.dusk
  if (made.fragmentShader.includes(BODY)) made.fragmentShader = `uniform float onDark;\n${made.fragmentShader.replace(BODY, `gl_FragColor = vec4(folioOut(c), mix(a.a, max(a.a, ${PRINT.onDark} * smoothstep(0.0, 0.05, a.a)), onDark));`)}`
  else made.uniforms.opacity.value = PRINT.body[1]
  return Object.assign(made, { side: THREE.DoubleSide, transparent: true, depthWrite: false })
}

const tint = () => new THREE.ShaderMaterial({
  uniforms: { onDark: lightUniforms.dusk },
  vertexShader: `attribute vec3 color;
attribute vec4 spot;
varying vec3 tone;
varying vec4 at;
void main() { tone = pow(color, vec3(0.4545)); at = spot; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: `uniform float onDark;
varying vec3 tone;
varying vec4 at;
void main() {
  float half1 = ${(TALL / 2).toFixed(3)};
  float side = half1 * (1.0 - abs(at.y));
  float end = min(at.x, at.z);
  float round1 = ${PRINT.round.toFixed(3)};
  float far = length(max(vec2(0.0), round1 - vec2(at.z, side)));
  float cover = 1.0 - smoothstep(round1 - 0.01, round1 + 0.01, far);
  float fine = max(0.016, 1.1 * fwidth(at.y) * half1);
  float rim = 1.0 - smoothstep(0.0, fine, min(side, end));
  vec3 through = mix(vec3(1.0), tone, mix(0.4, 0.6, smoothstep(0.0, 0.5, at.w)) * (1.0 - 0.6 * onDark)) * (1.0 - (at.y < 0.0 ? 0.2 : 0.07) * rim);
  gl_FragColor = vec4(mix(vec3(1.0), through, cover), 1.0);
}`,
  side: THREE.DoubleSide,
  transparent: true,
  depthWrite: false,
  blending: THREE.CustomBlending,
  blendSrc: THREE.ZeroFactor,
  blendDst: THREE.SrcColorFactor,
  blendSrcAlpha: THREE.ZeroFactor,
  blendDstAlpha: THREE.OneFactor,
})

const cast = () => new THREE.ShaderMaterial({
  uniforms: { dark: { value: CAST.dark } },
  vertexShader: `attribute vec4 spot;
varying vec4 at;
void main() { at = spot; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: `varying vec4 at;
uniform float dark;
void main() {
  float along = clamp(at.x / ${PAST.toFixed(2)}, 0.0, 1.0);
  float soft = mix(0.03, 0.2, along);
  float across = abs(at.y + mix(0.015, 0.2, along)) - ${(TALL / 2).toFixed(3)};
  float under = mix(0.45, 1.0, smoothstep(-0.05, 0.03, abs(at.y) - ${(TALL / 2).toFixed(3)}));
  float past = at.x - at.z - 0.06;
  float wide = 1.0 - smoothstep(-soft, soft, across);
  float long1 = 1.0 - smoothstep(-0.2, 0.2, past);
  gl_FragColor = vec4(0.0, 0.0, 0.0, dark * at.w * under * mix(0.9, 0.6, along) * wide * long1 * smoothstep(0.0, 0.03, at.x));
}`,
  side: THREE.DoubleSide,
  transparent: true,
  depthWrite: false,
})

let looks = null
const materials = () => (looks ??= { body: body(), tint: tint(), cast: cast() })

class Stock {
  constructor(sizes) {
    this.sizes = Object.entries(sizes)
    this.shape = new THREE.BufferGeometry()
    this.room = 0
    this.clear()
  }

  clear() {
    this.points = 0
    this.faces = []
  }

  grow(points) {
    if (points <= this.room) return
    this.room = Math.ceil(points * 1.6)
    for (const [name, size] of this.sizes) {
      const array = new Float32Array(this.room * size)
      const old = this.shape.attributes[name]
      if (old) array.set(old.array)
      this.shape.setAttribute(name, new THREE.BufferAttribute(array, size).setUsage(THREE.DynamicDrawUsage))
    }
    this.isNew = true
  }

  strip(rows, width, write) {
    const first = this.points
    this.grow(first + rows * width)
    const { attributes } = this.shape
    for (let r = 0; r < rows; r += 1) {
      for (let c = 0; c < width; c += 1) write(r, c, first + r * width + c, attributes)
      for (let c = 0; r && c < width - 1; c += 1) {
        const at = first + (r - 1) * width + c
        this.faces.push(at, at + width, at + 1, at + 1, at + width, at + width + 1)
      }
    }
    this.points += rows * width
  }

  send() {
    const { shape, faces } = this
    if (this.isNew) shape.dispose()
    this.isNew = false
    for (const attribute of Object.values(shape.attributes)) attribute.needsUpdate = true
    if (!shape.index || shape.index.count < faces.length) shape.setIndex(new THREE.BufferAttribute(new Uint32Array(Math.ceil(faces.length * 1.6)), 1))
    shape.index.array.set(faces)
    shape.index.needsUpdate = true
    shape.setDrawRange(0, faces.length)
  }
}

const place = () => ({ point: new THREE.Vector3(), out: new THREE.Vector3(), up: new THREE.Vector3(), face: new THREE.Vector3() })
const [_a, _b, _c, _n] = Array.from({ length: 4 }, () => new THREE.Vector3())
const _tone = new THREE.Color()
const ACROSS = NARC + 1

function rowsAt(v) {
  let j = 0
  while (j < LV.length - 2 && LV[j + 1] < v) j += 1
  return [j, clamp((v - LV[j]) / (LV[j + 1] - LV[j]), 0, 1)]
}

function onLeaf(list, station, v, out) {
  let i = 0
  while (i < NARC - 1 && STATIONS[i + 1] < station) i += 1
  const along = clamp((station - STATIONS[i]) / (STATIONS[i + 1] - STATIONS[i]), 0, 1)
  const [j, share] = rowsAt(v)
  const read = (row, to) => to.fromArray(list, 3 * (row * ACROSS + i)).lerp(_c.fromArray(list, 3 * (row * ACROSS + i + 1)), along)
  return read(j, out).lerp(read(j + 1, _b), share)
}

export function edgeOf({ P }, v, side, to = place()) {
  const [j, share] = rowsAt(v)
  const read = (row, column, out) => out.fromArray(P, 3 * (row * ACROSS + column))
  let i = NARC - 1
  while (i > 0 && STATIONS[NARC] - STATIONS[i] < NEAR) i -= 1
  to.point.copy(read(j, NARC, _a)).lerp(read(j + 1, NARC, _b), share)
  to.up.copy(_b).sub(_a).normalize()
  to.out.copy(read(j, i, _a)).lerp(read(j + 1, i, _b), share)
  to.out.subVectors(to.point, to.out).normalize()
  to.face.crossVectors(to.out, to.up).multiplyScalar(side).normalize()
  return to
}

function stationsFor(from, to, wide) {
  const ramp = [1, 0.75, 0.5, 0.25].map((share) => 1 - (share * PRINT.ramp) / wide)
  const between = [...STATIONS, ...(to === 1 ? ramp : [])].sort((a, b) => a - b).filter((station) => station > from && station < to)
  return [from, ...between.filter((station, k) => station - (between[k - 1] ?? from) > 0.002 && to - station > 0.002), to]
}

export class Films {
  constructor(order) {
    this.film = new Stock({ position: 3, normal: 3, uv: 2, color: 3, spot: 4 })
    this.dark = new Stock({ position: 3, spot: 4 })
    const { body: plastic, tint: colour, cast: shade } = materials()
    this.meshes = [[this.dark, shade], [this.film, colour], [this.film, plastic]].map(([{ shape }, material], k) => Object.assign(new THREE.Mesh(shape, material), { frustumCulled: false, renderOrder: order + k / 10 }))
  }

  clear() {
    this.film.clear()
    this.dark.clear()
  }

  send(group) {
    this.film.send()
    this.dark.send()
    for (const mesh of this.meshes) {
      mesh.visible = mesh.geometry.index.count > 0 && mesh.geometry.drawRange.count > 0
      if (mesh.parent !== group) group.add(mesh)
    }
  }

  drop() {
    for (const mesh of this.meshes) {
      mesh.removeFromParent()
      mesh.geometry.dispose()
    }
  }

  lay({ leaf, edge, side, tone, size: { wide, high }, from, to, v0, v1, isTab, key, pull = 0 }) {
    const [curl, twist, skew, more] = chanceOf(key)
    const isFree = isTab && to === 1
    const lean = isFree && from > 0.5 ? SKEW * (2 * skew - 1) : 0
    const long = PAST * (1 + UNEVEN * (2 * more - 1)) + pull
    const rise = mixed(...CURL, curl)
    const turn = TWIST * (2 * twist - 1)
    const tall = (v1 - v0) * high
    const onPage = leaf ? stationsFor(from, to, wide) : []
    const free = isFree ? Array.from({ length: TAIL + 1 }, (_, k) => (long * k) / TAIL).slice(leaf ? 1 : 0) : []
    const rows = onPage.length + free.length
    const end = isFree ? long : (to - 1) * wide
    const start = leaf ? (from - 1) * wide : -CUTOFF
    _tone.set(tone)
    this.film.strip(rows, 2, (r, c, at, { position, normal, uv, color, spot }) => {
      const way = c ? side : -side
      const isOn = r < onPage.length
      const s = isOn ? (onPage[r] - 1) * wide : free[r - onPage.length]
      if (isOn) {
        const v = clamp((c === (side > 0 ? 1 : 0) ? v1 : v0) + (lean * s) / high, 0, 1)
        onLeaf(leaf.P, onPage[r], v, _a)
        onLeaf(leaf.N, onPage[r], v, _n).multiplyScalar(side).normalize()
        _a.addScaledVector(_n, CLEAR)
      } else {
        const t = s / long
        const slope = (2 * rise * t) / long + (way * turn) / long / 2
        _a.copy(edge.point).addScaledVector(edge.out, s).addScaledVector(edge.up, (way * tall) / 2 + lean * s).addScaledVector(edge.face, CLEAR + rise * t * t + (way * turn * t) / 2)
        _n.copy(edge.face).addScaledVector(edge.out, -slope).addScaledVector(edge.up, (-turn * t) / tall).normalize()
      }
      _a.toArray(position.array, 3 * at)
      _n.toArray(normal.array, 3 * at)
      const u = s > 0 ? 0.5 + (0.5 * s) / long : 0.5 * clamp(1 + s / PRINT.ramp, 0, 1)
      uv.array.set([u, (way + 1) / 2], 2 * at)
      color.array.set([_tone.r, _tone.g, _tone.b], 3 * at)
      spot.array.set([s - start, way, end - s, u], 4 * at)
    })
    if (isFree) this.shade(edge, { long, tall })
    return long
  }

  shade({ point, out, up, face }, { long, tall }) {
    const flat = ease(clamp((Math.abs(face.z) - 0.4) / 0.4, 0, 1))
    const reach = long + CAST.past
    this.dark.strip(FREE + 1, 2, (r, c, at, { position, spot }) => {
      const s = (reach * r) / FREE
      const across = c ? tall / 2 + 0.06 : -tall / 2 - CAST.wide
      _a.copy(point).addScaledVector(out, s).addScaledVector(up, across).addScaledVector(face, -CAST.sink * Math.sign(face.z || 1) * Math.min(1, s / 0.2))
      _a.toArray(position.array, 3 * at)
      spot.array.set([s, across, long, flat], 4 * at)
    })
  }
}

const CUTOFF = 9
