import * as THREE from 'three'
import { MARKER_COLORS } from '../js/ink.js'
import { PAST } from './film.js'
import { edgeOf, Films } from './sheets.js'
import { changes, nameOf, peel, runsIn, runsInHand, touch } from './strips.js'

const PULL = 0.42
const SPEED = 15
const PAD = { touch: 15, mouse: 5 }
const TOP = 0.05
const [GAP, EDGE] = [10, 8]
const ORDER = { shut: 2, open: 2.4 }
const USUAL = MARKER_COLORS[0].ui
const BIN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 7h15M9.5 7V4.8h5V7M6.6 7l.8 12.2h9.2L17.4 7M10.2 10.6v5M13.8 10.6v5"/></svg>'

const toneOf = ({ c }) => MARKER_COLORS.find(({ rgb }) => String(rgb) === String(c))?.ui ?? USUAL
const clamp = (value, low, high) => Math.min(high, Math.max(low, value))
const _p = new THREE.Vector3()

export function connect(app) {
  const { reader, ui } = app
  const piles = { shut: null, open: null }
  const seen = { shut: '', open: '' }
  const pulls = new Map()
  const edge = { point: new THREE.Vector3(), out: new THREE.Vector3(), up: new THREE.Vector3(), face: new THREE.Vector3() }
  let tabs = []
  let shown = { shut: [], open: [] }
  let known = -1
  let owner = null

  function gather() {
    if (known === changes() && owner === reader.ink) return
    known = changes()
    owner = reader.ink
    const { Hp } = reader.d
    tabs = [...runsIn(reader.ink), ...runsInHand()].map((run) => {
      const { page, at, y0, y1, strokes, films, tab } = run
      const isFront = !!reader.sideWith(page)
      const k = reader.leafWith(page)
      return { key: `film ${page} ${at}`, seed: `${page} ${(y0 * 1000).toFixed()} ${run.c}`, page, k, isFront, strokes, films, tab, v: 1 - (y0 + y1) / 2, high: (y1 - y0) * Hp, tone: toneOf(run), spread: isFront ? k : k + 1, label: reader.pageName(page), name: nameOf(run), isFilm: true }
    })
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

  function inBlock(tab, left) {
    const { d, model: { shape }, fan } = reader
    if (fan && tab.k >= fan.kMin && tab.k <= fan.kMax) return false
    const side = tab.k < left ? 1 : 0
    const all = side ? (fan ? shape.hL / (d.tp / d.leaves) : left) : fan ? shape.hR / (d.tp / d.leaves) : d.leaves - left
    const from = side ? (tab.k + 0.5) / Math.max(all, 0.5) : (d.leaves - tab.k - 0.5) / Math.max(all, 0.5)
    const at = shape.at(side, Math.min(from, 1 - TOP / Math.max(0.06, shape.side[side].h)), d.Wp)
    edge.point.set(at.x, (tab.v - 0.5) * d.Hp, at.z)
    edge.out.set(Math.cos(at.a), 0, Math.sin(at.a))
    edge.up.set(0, 1, 0)
    edge.face.crossVectors(edge.out, edge.up).multiplyScalar(tab.isFront ? 1 : -1).normalize()
    return true
  }

  function lay(films, tab, left) {
    const { d } = reader
    const leaf = reader.leafOf.get(tab.k)
    if (leaf) edgeOf(leaf, tab.v, tab.isFront ? 1 : -1, edge)
    else if (!inBlock(tab, left)) return null
    let long = PAST
    for (const film of leaf ? tab.films : [tab.tab]) {
      const [from, to] = tab.isFront ? [film.x0, film.x1] : [1 - film.x1, 1 - film.x0]
      const isTab = film === tab.tab
      const out = films.lay({ leaf, edge, side: tab.isFront ? 1 : -1, tone: tab.tone, size: { wide: d.Wp, high: d.Hp }, from: clamp(from, 0, 1), to: isTab ? 1 : clamp(to, 0, 1), v0: 1 - film.y1, v1: 1 - film.y0, isTab, key: tab.seed, pull: pulls.get(tab.key) ?? 0 })
      if (isTab) long = out
    }
    return [[0, -1], [0, 1], [long, -1], [long, 1]].map(([along, way]) => edge.point.clone().addScaledVector(edge.out, along).addScaledVector(edge.up, (way * tab.high) / 2))
  }

  function draw(name, list, left) {
    const isOnTop = ({ k }) => (k < left ? k : 2 * reader.d.leaves - k)
    shown[name] = []
    if (!list.length && !piles[name]) return
    const films = (piles[name] ??= new Films(ORDER[name]))
    films.clear()
    for (const tab of [...list].sort((a, b) => isOnTop(a) - isOnTop(b))) {
      const corners = lay(films, tab, left)
      if (corners) shown[name].push({ ...tab, corners })
    }
    films.send(reader.model.group)
  }

  function clear() {
    for (const name of ['shut', 'open']) {
      piles[name]?.drop()
      piles[name] = null
      seen[name] = ''
    }
    pulls.clear()
    tabs = []
    shown = { shut: [], open: [] }
    known = -1
    owner = null
  }

  function stateOf(left) {
    const { leafOf, model, fan } = reader
    const open = new Set(tabs.filter(({ k }) => leafOf.has(k)).map(({ k }) => k))
    const leaves = [...open].map((k) => leafOf.get(k).key && `${k}:${leafOf.get(k).key}`)
    const common = `${known} ${[...open].join()}`
    return { shut: `${common} ${left} ${model.shape.key} ${fan ? `${fan.kMin} ${fan.kMax}` : ''}`, open: leaves.every(Boolean) ? `${common} ${leaves.join()}` : '' }
  }

  const update = reader.updateMarkers.bind(reader)
  const dispose = reader.disposeMarkers.bind(reader)
  reader.updateMarkers = (dt, left) => {
    const isBusy = update(dt, left)
    if (!reader.ink) return isBusy
    gather()
    const isMoving = pull(dt)
    if (!tabs.length && !piles.shut && !piles.open) return isBusy
    const now = stateOf(left)
    for (const name of ['shut', 'open']) {
      if (now[name] && now[name] === seen[name] && !isMoving) continue
      draw(name, tabs.filter(({ k }) => reader.leafOf.has(k) === (name === 'open')), left)
      seen[name] = now[name]
    }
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

  const allShown = () => [...shown.shut, ...shown.open]
  const tabBoxes = () => allShown().map((flag) => ({ flag, box: boxOf(flag) }))
  const pickFlag = reader.pickFlag.bind(reader)
  const flagBox = reader.flagBox.bind(reader)
  const hitEdge = reader.hitEdge.bind(reader)

  function pickTab(x, y) {
    if (!tabs.length || reader.phase !== 'reading' || reader.fan || reader.hitPage(x, y)) return null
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
    const tab = allShown().find((one) => one.key === key)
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

  reader.eraseTab = (x, y) => {
    const tab = pickTab(x, y)
    if (tab) takeOff(tab)
    return !!tab
  }
  reader.filmTabs = () => {
    gather()
    return tabs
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
