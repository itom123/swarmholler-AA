import * as THREE from 'three'
import { LV } from '../js/airleaf.js'
import { makeSkin } from '../js/binding.js'
import { NARC, STATIONS } from '../js/block.js'
import { MARKER_COLORS } from '../js/ink.js'
import { PAST } from './film.js'
import { changes, nameOf, peel, runsIn, runsInHand, touch } from './strips.js'

const ALONG = 5
const PULL = 0.42
const SPEED = 15
const DROOP = 0.07
const CLEAR = 0.012
const NEAR = 0.02
const SHADE = { more: 0.16, down: 0.05, behind: 0.05, dark: 0.3, soft: 0.13 }
const PAD = { touch: 13, mouse: 5 }
const TOP = 0.05
const [GAP, EDGE] = [10, 8]
const PRINT = { width: 64, height: 32 }
const USUAL = MARKER_COLORS[0].ui
const BIN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 7h15M9.5 7V4.8h5V7M6.6 7l.8 12.2h9.2L17.4 7M10.2 10.6v5M13.8 10.6v5"/></svg>'

const toneOf = ({ c }) => MARKER_COLORS.find(({ rgb }) => String(rgb) === String(c))?.ui ?? USUAL
const clamp = (value, low, high) => Math.min(high, Math.max(low, value))

function plastic() {
  const { width, height } = PRINT
  const data = new Uint8Array(4 * width * height)
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const [u, v] = [(x + 0.5) / width, (y + 0.5) / height]
      const rim = Math.min(v, 1 - v) < 0.06 || u > 0.985 ? 0.86 : 1
      const shine = 0.88 + 0.12 * Math.exp(-(((v - 0.68) / 0.16) ** 2)) - 0.1 * Math.exp(-((u / 0.09) ** 2))
      data.set([...Array(3).fill(Math.round(255 * clamp(rim * shine, 0, 1))), 0], 4 * (y * width + x))
    }
  }
  return Object.assign(new THREE.DataTexture(data, width, height), { colorSpace: THREE.SRGBColorSpace, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: true, needsUpdate: true })
}

const film = () => Object.assign(makeSkin({ map: plastic(), tinted: true, face: [PAST, 0.4], rough: 0.34, gloss: 0.5, opacity: 0.93, byThePage: true }), { side: THREE.DoubleSide, depthWrite: true })

const cast = () => new THREE.ShaderMaterial({
  uniforms: { dark: { value: SHADE.dark }, soft: { value: SHADE.soft } },
  vertexShader: `attribute vec3 color;
varying vec2 at;
varying vec3 size;
void main() { at = uv; size = color; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: `varying vec2 at;
varying vec3 size;
uniform float dark;
uniform float soft;
void main() {
  float far = max(at.x - size.x, abs(at.y) - size.y);
  gl_FragColor = vec4(0.0, 0.0, 0.0, dark * size.z * (1.0 - smoothstep(-soft, soft, far)) * smoothstep(-0.02, 0.1, at.x));
}`,
  transparent: true,
  depthWrite: false,
  side: THREE.DoubleSide,
})

class Sheet {
  constructor(material, order) {
    this.count = 0
    this.mesh = Object.assign(new THREE.Mesh(new THREE.BufferGeometry(), material), { frustumCulled: false, renderOrder: order, visible: false })
  }

  room(count) {
    const { mesh } = this
    mesh.visible = count > 0
    if (count > this.count) {
      this.count = Math.ceil(count * 1.5)
      mesh.geometry.dispose()
      mesh.geometry = new THREE.BufferGeometry()
      const points = this.count * 2 * (ALONG + 1)
      for (const [name, size] of [['position', 3], ['normal', 3], ['uv', 2], ['color', 3]]) mesh.geometry.setAttribute(name, new THREE.BufferAttribute(new Float32Array(points * size), size).setUsage(THREE.DynamicDrawUsage))
      const index = []
      for (let k = 0; k < this.count; k += 1) {
        for (let i = 0; i < ALONG; i += 1) {
          const at = 2 * (k * (ALONG + 1) + i)
          index.push(at, at + 2, at + 1, at + 1, at + 2, at + 3)
        }
      }
      mesh.geometry.setIndex(index)
    }
    mesh.geometry.setDrawRange(0, count * ALONG * 6)
    for (const attribute of Object.values(mesh.geometry.attributes)) attribute.needsUpdate = true
    return mesh.geometry.attributes
  }

  drop() {
    this.mesh.removeFromParent()
    this.mesh.geometry.dispose()
    this.count = 0
  }
}

const [_e, _t, _u, _n, _p, _q] = Array.from({ length: 6 }, () => new THREE.Vector3())
const _c = new THREE.Color()

function onLeaf({ P }, v) {
  const across = NARC + 1
  let j = 0
  while (j < LV.length - 2 && LV[j + 1] < v) j += 1
  const share = clamp((v - LV[j]) / (LV[j + 1] - LV[j]), 0, 1)
  let i = NARC - 1
  while (i > 0 && STATIONS[NARC] - STATIONS[i] < NEAR) i -= 1
  const read = (row, column, out) => out.fromArray(P, 3 * (row * across + column))
  _e.copy(read(j, NARC, _p)).lerp(read(j + 1, NARC, _q), share)
  _u.copy(_q).sub(_p).normalize()
  _t.copy(read(j, i, _p)).lerp(read(j + 1, i, _q), share)
  _t.subVectors(_e, _t).normalize()
  _n.crossVectors(_t, _u).normalize()
}

export function connect(app) {
  const { reader, ui } = app
  const sheets = { shade: null, film: null }
  const pulls = new Map()
  let tabs = []
  let shown = []
  let seen = ''
  let known = -1
  let owner = null

  function gather() {
    if (known === changes() && owner === reader.ink) return
    known = changes()
    owner = reader.ink
    const { Hp } = reader.d
    const runs = [...runsIn(reader.ink), ...runsInHand()]
    tabs = runs.map((run) => {
      const { page, at, y0, y1, strokes } = run
      const isFront = !!reader.sideWith(page)
      const k = reader.leafWith(page)
      return { key: `film ${page} ${at}`, page, k, isFront, strokes, v: 1 - (y0 + y1) / 2, high: (y1 - y0) * Hp, tone: toneOf(run), spread: isFront ? k : k + 1, label: reader.pageName(page), name: nameOf(run), isFilm: true }
    })
  }

  const stillness = (left) => {
    let text = `${known} ${left} ${reader.model.shape.key}`
    for (const { k } of tabs) {
      const leaf = reader.leafOf.get(k)
      if (leaf && !leaf.key) return ''
      if (leaf) text += ` ${k}:${leaf.key}`
    }
    return text
  }

  function pull(dt) {
    let isMoving = false
    const raised = app.peek?.where === 'reader' ? app.peek.flag.key : null
    for (const { key } of tabs) {
      const want = key === raised ? PULL : 0
      const now = pulls.get(key) ?? 0
      if (now === want) continue
      const next = Math.abs(want - now) < 0.003 || !dt ? want : now + (want - now) * (1 - Math.exp(-dt * SPEED))
      if (next) pulls.set(key, next)
      else pulls.delete(key)
      isMoving = true
    }
    return isMoving
  }

  function stand(tab, left) {
    const { d, model: { shape }, leafOf, fan } = reader
    const leaf = leafOf.get(tab.k)
    if (leaf) onLeaf(leaf, tab.v)
    else {
      if (fan && tab.k >= fan.kMin && tab.k <= fan.kMax) return false
      const side = tab.k < left ? 1 : 0
      const all = side ? (fan ? shape.hL / (d.tp / d.leaves) : left) : fan ? shape.hR / (d.tp / d.leaves) : d.leaves - left
      const from = side ? (tab.k + 0.5) / Math.max(all, 0.5) : (d.leaves - tab.k - 0.5) / Math.max(all, 0.5)
      const at = shape.at(side, Math.min(from, 1 - TOP / Math.max(0.06, shape.side[side].h)), d.Wp)
      _e.set(at.x, (tab.v - 0.5) * d.Hp, at.z)
      _t.set(Math.cos(at.a), 0, Math.sin(at.a))
      _u.set(0, 1, 0)
      _n.crossVectors(_t, _u).normalize()
    }
    return true
  }

  function lay(attributes, k, { high, isFront, tone, key }, isShade) {
    const { position, normal, uv, color } = attributes
    const more = isShade ? SHADE.more : 0
    const out = PAST + (pulls.get(key) ?? 0) + more
    const half = high / 2
    const up = Math.sign(_n.z || 1)
    const flat = clamp((Math.abs(_n.z) - 0.4) / 0.4, 0, 1)
    const side = isFront ? 1 : -1
    if (!isShade) _c.set(tone)
    for (let i = 0; i <= ALONG; i += 1) {
      const along = (out * i) / ALONG
      const bend = -up * DROOP * (along / PAST) ** 2
      for (const [row, edge] of [[0, -up], [1, up]]) {
        const at = 2 * (k * (ALONG + 1) + i) + row
        const across = edge * (half + more)
        const off = isShade ? bend - up * SHADE.behind : bend + side * CLEAR
        _p.copy(_e).addScaledVector(_t, along).addScaledVector(_u, across - (isShade ? SHADE.down : 0)).addScaledVector(_n, off)
        _p.toArray(position.array, 3 * at)
        _q.copy(_n).multiplyScalar(up).toArray(normal.array, 3 * at)
        uv.array.set(isShade ? [along, across] : [along / out, (edge + 1) / 2], 2 * at)
        color.array.set(isShade ? [out - more, half, flat] : [_c.r, _c.g, _c.b], 3 * at)
      }
    }
  }

  function draw(left) {
    const isOnTop = ({ k }) => (k < left ? k : 2 * reader.d.leaves - k)
    shown = []
    const order = [...tabs].sort((a, b) => isOnTop(a) - isOnTop(b))
    sheets.film ??= new Sheet(film(), 3)
    sheets.shade ??= new Sheet(cast(), 2)
    const [plate, shadow] = [sheets.film.room(order.length), sheets.shade.room(order.length)]
    for (const tab of order) {
      if (!stand(tab, left)) continue
      lay(plate, shown.length, tab, false)
      lay(shadow, shown.length, tab, true)
      const reach = PAST + (pulls.get(tab.key) ?? 0)
      const corners = [[0, -1], [0, 1], [reach, -1], [reach, 1]].map(([along, edge]) => _e.clone().addScaledVector(_t, along).addScaledVector(_u, (edge * tab.high) / 2))
      shown.push({ ...tab, corners })
    }
    for (const sheet of [sheets.film, sheets.shade]) {
      sheet.mesh.geometry.setDrawRange(0, shown.length * ALONG * 6)
      if (sheet.mesh.parent !== reader.model.group) reader.model.group.add(sheet.mesh)
    }
  }

  function clear() {
    for (const name of ['film', 'shade']) sheets[name]?.drop()
    Object.assign(sheets, { film: null, shade: null })
    pulls.clear()
    tabs = shown = []
    seen = ''
    known = -1
    owner = null
  }

  const update = reader.updateMarkers.bind(reader)
  const dispose = reader.disposeMarkers.bind(reader)
  reader.updateMarkers = (dt, left) => {
    const isBusy = update(dt, left)
    if (!reader.ink) return isBusy
    gather()
    const isMoving = pull(dt)
    const now = stillness(left)
    if (isMoving || !now || now !== seen) draw(left)
    seen = now
    return isBusy || isMoving
  }
  reader.disposeMarkers = () => {
    clear()
    dispose()
  }

  function boxOf({ corners }) {
    const { width, height, camera } = app
    const { group } = reader.model
    group.updateWorldMatrix(true, false)
    const points = corners.map((corner) => {
      _p.copy(corner).applyMatrix4(group.matrixWorld).project(camera)
      return [((_p.x + 1) / 2) * width, ((1 - _p.y) / 2) * height, _p.z]
    })
    const [xs, ys, zs] = [0, 1, 2].map((axis) => points.map((point) => point[axis]))
    return { l: Math.min(...xs), r: Math.max(...xs), t: Math.min(...ys), b: Math.max(...ys), z: Math.min(...zs) }
  }

  const tabBoxes = () => shown.map((flag) => ({ flag, box: boxOf(flag) }))
  const pickFlag = reader.pickFlag.bind(reader)
  const flagBox = reader.flagBox.bind(reader)
  const hitEdge = reader.hitEdge.bind(reader)

  function pickTab(x, y) {
    if (!shown.length || reader.phase !== 'reading' || reader.fan || reader.hitPage(x, y)) return null
    const pad = app.isTouch ? PAD.touch : PAD.mouse
    let best = null
    for (const { flag, box } of tabBoxes()) {
      const far = Math.hypot(Math.max(0, box.l - x, x - box.r), Math.max(0, box.t - y, y - box.b))
      if (far <= pad && (!best || far < best.far - 0.5 || Math.abs(far - best.far) <= 0.5 && box.z < best.z)) best = { flag, far, z: box.z }
    }
    return best?.flag ?? null
  }

  reader.tabBoxes = tabBoxes
  reader.pickFlag = (x, y) => pickFlag(x, y) ?? pickTab(x, y)
  reader.flagBox = (key) => {
    const flag = app.peek?.flag
    if (flag?.key === key && flag.isFilm) {
      if (isStale(flag)) return null
      if (flag.spot) return above(flag)
    }
    const tab = shown.find((one) => one.key === key)
    return tab ? boxOf(tab) : flagBox(key)
  }
  reader.hitEdge = (x, y, slack) => (pickTab(x, y) ? 0 : hitEdge(x, y, slack))

  const isHere = ({ page }) => Object.values(reader.spreadPages()).includes(page)
  const isStale = (flag) => isHere(flag) !== flag.wasHere || !flag.strokes.every((stroke) => reader.ink.marks.get(flag.page)?.includes(stroke))
  const above = ({ page, spot: { u, y0, y1 } }) => {
    const [head, foot] = [reader.pagePx(page, u, y0), reader.pagePx(page, u, y1)]
    return head && foot && { l: head[0], r: head[0], t: head[1], b: foot[1], isAbove: true }
  }
  reader.offerStrip = ({ page, u, lying }) => {
    gather()
    const tab = tabs.find((one) => one.page === page && one.strokes[0] === lying.strokes[0])
    if (tab) app.flagTap({ entry: reader.entry, flag: { ...tab, spot: { u, y0: lying.y0, y1: lying.y1 } } }, 'reader')
  }
  const takeOff = ({ page, strokes }) => {
    app.clearPeek()
    peel(reader.ink, page, { strokes })
    reader.updateBar()
    touch()
    app.invalidate()
  }

  const goToFlag = app.goToFlag.bind(app)
  app.goToFlag = () => {
    const flag = app.peek?.flag
    if (!flag?.isFilm) return goToFlag()
    if (isHere(flag)) return takeOff(flag)
    app.clearPeek()
    reader.goToPage(flag.page)
  }
  const flagTap = app.flagTap.bind(app)
  app.flagTap = (hit, where) => {
    if (hit.flag.isFilm && isHere(hit.flag) && app.peek?.flag.key === hit.flag.key) return app.clearPeek()
    flagTap(hit, where)
    app.placePeek()
  }

  const showFlagTip = ui.showFlagTip.bind(ui)
  ui.showFlagTip = (flag, go) => {
    showFlagTip(flag, go)
    const tip = document.getElementById('flag-tip')
    tip.toggleAttribute('data-words', !!flag.isFilm)
    if (!flag.isFilm) return
    flag.wasHere = isHere(flag)
    if (!flag.wasHere) {
      const [words] = tip.childNodes
      if (flag.name) words.replaceWith(Object.assign(document.createElement('b'), { textContent: flag.name }))
      return
    }
    tip.innerHTML = `Remove${BIN}`
    tip.setAttribute('aria-label', 'Remove this strip')
    tip.title = 'Remove this strip'
  }

  const placeFlagTip = ui.placeFlagTip.bind(ui)
  ui.placeFlagTip = (box) => {
    const tip = document.getElementById('flag-tip')
    const { offsetWidth: wide, offsetHeight: high } = tip
    const [before, after] = [box.l - GAP - wide, box.r + GAP]
    const isBeside = !box.isAbove && (after + wide < innerWidth - EDGE || before > EDGE)
    if (tip.hidden || isBeside) return placeFlagTip(box)
    const x = clamp((box.l + box.r - wide) / 2, EDGE, innerWidth - EDGE - wide)
    const y = box.t - GAP - high > EDGE ? box.t - GAP - high : box.b + GAP
    tip.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`
    tip.classList.add('on')
  }
}
