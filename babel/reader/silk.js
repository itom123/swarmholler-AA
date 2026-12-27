import * as THREE from 'three'
import { LV } from '../js/airleaf.js'
import { makeSkin } from '../js/binding.js'
import { STATIONS } from '../js/block.js'
import { FLAG } from '../js/markers.js'
import { HEAD, lay, LONG, NOTCH, ON, OUT, ribbon, shade, shadow, surface, tiltOf, upright, WIDE } from './ribbon.js'

const SILK = { deep: [0.56, 0.06, 0.11], lit: [0.84, 0.2, 0.25] }
const ROOM = OUT / 3
const WEAVE = { size: 64, tile: 0.36, ribs: 8, threads: 16, slope: 0.62, relief: 0.5, tone: 0.5, rough: 0.62, gloss: 0.32, sheen: 0.12 }
const PRINT = { width: 64, height: 256, seam: 0.055, line: 0.014 }
const DARK = 0.36
const SOFT = 0.075

const byte = (value) => Math.round(255 * Math.min(1, Math.max(0, value)))
const bump = (value, middle, width) => Math.exp(-(((value - middle) / width) ** 2))

function picture(width, height, paint) {
  const data = new Uint8Array(width * height * 4)
  for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) data.set(paint((x + 0.5) / width, (y + 0.5) / height).map(byte), (y * width + x) * 4)
  const made = new THREE.DataTexture(data, width, height)
  Object.assign(made, { minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: true, anisotropy: 4, needsUpdate: true })
  return made
}

function woven() {
  const { size, ribs, threads, slope } = WEAVE
  const made = picture(size, size, (x, y) => {
    const [rib, thread] = [2 * Math.PI * ribs * y, 2 * Math.PI * threads * (x + (Math.floor(ribs * y) % 2) / (2 * threads))]
    const high = 0.5 + 0.5 * Math.sin(rib)
    return [0.5 + 0.12 * Math.cos(thread), 0.5 + 0.5 * slope * Math.cos(rib), 0.4 + 0.16 * high + 0.03 * Math.sin(thread), high]
  })
  return Object.assign(made, { wrapS: THREE.RepeatWrapping, wrapT: THREE.RepeatWrapping })
}

const mix = (a, b, t) => a.map((value, k) => value + (b[k] - value) * t)

function printed() {
  const made = picture(PRINT.width, PRINT.height, (x, y) => {
    const edge = Math.min(x, 1 - x) * WIDE
    const along = (y - HEAD) * LONG
    const free = Math.min(along, LONG - ON - along) / OUT
    const sheen = 0.42 + 0.34 * bump(free, 0.5, 0.26) + 0.2 * bump(along, -0.3, 0.2) - 0.3 * bump(free, 0, 0.13) - 0.14 * bump(edge, 0, 0.1) + 0.1 * bump(x, 0.4, 0.2)
    const seam = 1 - 0.16 * bump(edge, PRINT.seam, PRINT.line)
    return [...mix(SILK.deep, SILK.lit, sheen).map((value) => value * seam), 0]
  })
  return Object.assign(made, { colorSpace: THREE.SRGBColorSpace })
}

function silk() {
  const made = makeSkin({ map: printed(), face: [WIDE, LONG], byThePage: true })
  const { skin, tile, feel, more } = made.uniforms
  skin.value = woven()
  tile.value = WEAVE.tile
  feel.value.set(WEAVE.relief, WEAVE.tone, WEAVE.rough, WEAVE.gloss)
  more.value.x = WEAVE.sheen
  made.side = THREE.DoubleSide
  return made
}

const cast = () => new THREE.ShaderMaterial({
  uniforms: { cut: { value: new THREE.Vector4(WIDE / 2, ON, NOTCH, SOFT) }, dark: { value: DARK }, top: { value: OUT } },
  vertexShader: `varying vec2 at;
varying float strong;
void main() { at = uv; strong = normal.x; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: `varying vec2 at;
varying float strong;
uniform vec4 cut;
uniform float dark;
uniform float top;
void main() {
  float free = clamp(at.y / top, 0.0, 1.0);
  float soft = cut.w * (1.0 + 1.6 * free);
  vec2 p = at + vec2(0.0, 0.4 * soft);
  float end = cut.z * (1.0 - min(1.0, abs(p.x) / cut.x)) - cut.y;
  float far = max(max(abs(p.x) - cut.x, p.y - top), end - p.y);
  gl_FragColor = vec4(0.0, 0.0, 0.0, strong * dark * (1.0 - 0.45 * free) * (1.0 - smoothstep(-soft, soft, far)));
}`,
  transparent: true,
  depthWrite: false,
  side: THREE.DoubleSide,
})

const unseen = new THREE.MeshBasicMaterial({ visible: false })
let looks = null
const materials = () => (looks ??= { silk: silk(), shadow: cast() })

function sheet({ count, index, uv }, material, order) {
  const shape = new THREE.BufferGeometry()
  for (const [name, size] of [['position', 3], ['normal', 3], ['uv', 2]]) shape.setAttribute(name, new THREE.BufferAttribute(new Float32Array(count * size), size))
  if (uv) shape.attributes.uv.array.set(uv)
  const faces = { 1: index, '-1': index.map((_, k) => index[k - (k % 3) + 2 - (k % 3)]) }
  shape.setIndex([...faces[1]])
  const mesh = Object.assign(new THREE.Mesh(shape, material), { frustumCulled: false, matrixAutoUpdate: false, renderOrder: order })
  return { mesh, faces, facing: 1 }
}

function face(one, side) {
  if (one.facing === side) return
  one.facing = side
  one.mesh.geometry.index.array.set(one.faces[side])
  one.mesh.geometry.index.needsUpdate = true
}

function dress(handle) {
  const { silk: cloth, shadow: dark } = materials()
  const made = { ribbon: sheet(ribbon, cloth, handle.renderOrder), shadow: sheet(shadow, dark, handle.renderOrder - 1), seen: '' }
  handle.material = unseen
  handle.add(made.shadow.mesh, made.ribbon.mesh)
  handle.userData.ribbon = made
}

function strip(handle) {
  const { ribbon: cloth, shadow: dark } = handle.userData.ribbon ?? {}
  for (const one of [cloth, dark]) one?.mesh.geometry.dispose()
}

function follow(handle, leaf, { Wp, Hp }) {
  const { ribbon: made, flag, lift } = handle.userData
  const { elements } = handle.matrix
  const up = Math.min(1, Math.max(-1, 1.4 * elements[10]))
  const seen = leaf && !leaf.key ? '' : [leaf?.k, leaf?.key, lift, up.toFixed(3)].join(' ')
  const { mesh } = made.ribbon
  if (leaf) mesh.matrix.copy(handle.matrix).invert()
  else mesh.matrix.identity()
  made.shadow.mesh.matrix.copy(mesh.matrix)
  mesh.matrixWorldNeedsUpdate = made.shadow.mesh.matrixWorldNeedsUpdate = true
  if (seen && seen === made.seen) return
  made.seen = seen
  const side = leaf && !flag.front ? -1 : 1
  const put = leaf ? surface(leaf, { stations: STATIONS, levels: LV, wide: Wp, high: Hp, u: flag.u, side }) : upright(lift)
  const how = { lift, side, up, way: Math.sign(elements[0]), tilt: tiltOf(flag.u) }
  const { position, normal } = mesh.geometry.attributes
  lay(put, how, position.array, normal.array)
  position.needsUpdate = normal.needsUpdate = true
  face(made.ribbon, side)
  const under = made.shadow.mesh.geometry.attributes
  shade(put, how, under.position.array, under.uv.array, under.normal.array)
  for (const name of ['position', 'uv', 'normal']) under[name].needsUpdate = true
}

export function bindInSilk({ reader }) {
  Object.assign(FLAG, { W: WIDE, H: OUT, STUCK: ROOM })
  const [sync, update, dispose] = ['syncFlags', 'updateMarkers', 'disposeMarkers'].map((name) => reader[name].bind(reader))
  const clear = (before, kept) => { for (const handle of before) if (!kept.has(handle)) strip(handle) }
  const handles = () => new Set(reader.flagMeshes?.values())
  reader.syncFlags = () => {
    const before = handles()
    sync()
    const now = handles()
    clear(before, now)
    for (const handle of now) if (!handle.userData.ribbon) dress(handle)
  }
  reader.disposeMarkers = () => {
    clear(handles(), new Set())
    dispose()
  }
  reader.updateMarkers = (...frame) => {
    const isBusy = update(...frame)
    for (const handle of handles()) if (handle.visible && handle.parent) follow(handle, reader.leafOf.get(handle.userData.flag.k), reader.d)
    return isBusy
  }
}
