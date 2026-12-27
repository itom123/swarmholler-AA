import { inkSettings, makeStroke, TOOL_KIND } from '../js/ink.js'
import { LONG as FILM } from './film.js'
import { BEFORE, cellOf, hand, painted, REACH } from './hand.js'

const ERASING = 2 | 32
const MOVED = 3
const APART_MS = 3.5
const LAST = 'library.nib'
const DEGREE = Math.PI / 180
const UPRIGHT = Math.PI / 2
const LARGEST = 120
const RESTS_MS = 1400
const [LEAST, THIN] = [2.4, 2.4]
const ERASER = 0.018
const STRIP = { wide: 46, least: 9, most: 26 }

const hasNoCursor = /iPad|Mac/.test(navigator.platform) && navigator.maxTouchPoints > 1
const forceOf = ({ pointerType, pressure }) => (pointerType === 'pen' ? Math.max(0.02, pressure || 0) : null)

function leanOf({ pointerType, altitudeAngle = UPRIGHT, tiltX = 0, tiltY = 0 }) {
  if (pointerType !== 'pen') return null
  if (altitudeAngle !== UPRIGHT) return altitudeAngle
  return tiltX || tiltY ? Math.atan(1 / Math.hypot(Math.tan(tiltX * DEGREE), Math.tan(tiltY * DEGREE))) : null
}

export function samplesOf(event, since) {
  const all = event.getCoalescedEvents?.() ?? []
  if (all.length < 2) return [{ at: event, time: event.timeStamp }]
  const isTimed = all.at(-1).timeStamp - all[0].timeStamp >= 1
  const made = all.map((at, k) => ({ at, time: isTimed ? at.timeStamp : since + ((event.timeStamp - since) * (k + 1)) / all.length }))
  let last = -Infinity
  return made.filter(({ time }, k) => {
    const isWanted = k === made.length - 1 || time - last >= APART_MS
    if (isWanted) last = time
    return isWanted
  })
}

function lastNib() {
  try {
    const name = localStorage.getItem(LAST)
    return TOOL_KIND[name] && name !== FILM ? name : 'pen'
  } catch { return 'pen' }
}

function keep(name) {
  try { localStorage.setItem(LAST, name) } catch { }
}

const lighter = (colour, share) => colour.map((value) => Math.round(value + (255 - value) * share))
const isDark = ([r, g, b]) => 0.3 * r + 0.59 * g + 0.11 * b < 110

function markOf(tool, wide, isNight, settings) {
  if (tool === 'eraser') return { shape: 'ring', across: 2 * ERASER * settings.get('eraser').size * wide, fill: 'rgba(255,255,255,.26)', line: 0.5 }
  const { w, c, tip } = makeStroke(tool, settings)
  if (tip === 'chisel') return { shape: 'edge', across: w * wide, thin: THIN, fill: settings.markerColor(tool).ui, line: 0.18 }
  return { shape: 'dot', across: Math.max(LEAST, w * wide), fill: `rgb(${isNight && isDark(c) ? lighter(c, 0.62) : c})`, line: 0.18 }
}

export function pictureOf(tool, wide, { isAlone = false, isNight = false } = {}, settings = inkSettings) {
  if (tool === FILM) {
    const { w } = makeStroke(FILM, settings)
    const before = STRIP.wide / 2 + 3
    const mark = { shape: 'film', across: STRIP.wide, thin: Math.min(STRIP.most, Math.max(STRIP.least, w * wide)), fill: `${settings.markerColor(FILM).ui}9e`, line: 0.3 }
    return { size: 2 * before, before, mark, cell: null }
  }
  const mark = markOf(tool, wide, isNight, settings)
  if (mark.across > LARGEST) return null
  const half = Math.ceil(mark.across / 2 + 2)
  if (isAlone) return { size: 2 * half, before: half, mark, cell: null }
  const before = Math.max(BEFORE, half)
  return { size: before + Math.max(REACH, half), before, mark, cell: cellOf(tool, settings) }
}

export function holdTheNib(app) {
  const SET = CSS.supports('cursor', 'image-set(url("a") 1x) 0 0, auto') ? 'image-set' : '-webkit-image-set'
  const { reader, canvas } = app
  const down = reader.pointerDown.bind(reader)
  const move = reader.pointerMove.bind(reader)
  const up = reader.pointerUp.bind(reader)
  const setTool = reader.setTool.bind(reader)
  const { style } = document.documentElement
  const nib = document.createElement('div')
  nib.id = 'nib'
  nib.hidden = true
  document.body.append(nib)
  let nibOf = lastNib()
  let wanting = null
  let worn = ''
  let by = 'mouse'
  let image = null
  let isResting = false
  let rest = 0
  let before = 0

  function wear(tool = reader.tool) {
    if (!tool || !reader.isOpen) return
    const wide = reader.d.Wp / reader.worldPerPx(reader.zoomTarget)
    const picture = pictureOf(tool, wide, { isAlone: by === 'pen' || isResting, isNight: app.lighting.dark })
    const scale = Math.min(3, Math.max(1, window.devicePixelRatio))
    const next = JSON.stringify([picture, scale, !!image])
    if (next === worn) return
    worn = next
    const drawing = picture && `url("${painted(picture, scale, image)}")`
    style.setProperty('--nib', picture ? `${SET}(${drawing} ${scale}x) ${picture.before} ${picture.before}, crosshair` : 'crosshair')
    nib.style.setProperty('--mark', drawing ?? 'none')
    if (!picture) return
    before = picture.before
    Object.assign(nib.style, { width: `${picture.size}px`, height: `${picture.size}px` })
  }

  function stir() {
    isResting = false
    clearTimeout(rest)
    if (by === 'mouse') rest = setTimeout(() => { isResting = !reader.drawing; wear() }, RESTS_MS)
  }

  function hover({ clientX, clientY, target }) {
    const isShown = hasNoCursor && target === canvas && reader.phase === 'reading'
    nib.hidden = !isShown
    if (!isShown) return
    wear(reader.tool ?? nibOf)
    nib.style.translate = `${clientX - before}px ${clientY - before}px`
  }

  const holding = (tool, event) => {
    const { tool: own } = reader
    reader.tool = tool
    try { down(event) } finally { reader.tool = own }
  }

  function wait(event) {
    reader.startDrag = () => false
    try { down(event) } finally { delete reader.startDrag }
    if (reader.gesture?.mode === 'pending' && reader.gesture.hit) wanting = event
  }

  function write(event) {
    if (event.pointerId !== wanting.pointerId) return false
    const isWaiting = reader.gesture?.mode === 'pending' && reader.pointers.size === 1
    if (isWaiting && Math.hypot(event.clientX - wanting.clientX, event.clientY - wanting.clientY) <= MOVED) return false
    const first = wanting
    wanting = null
    if (!isWaiting) return false
    clearTimeout(reader.holdT)
    reader.gesture = null
    reader.pointers.delete(first.pointerId)
    reader.setTool(nibOf)
    reader.pointerDown(first)
    return true
  }

  reader.setTool = (tool) => {
    setTool(tool)
    if (TOOL_KIND[reader.tool] && reader.tool !== FILM) keep((nibOf = reader.tool))
    wear()
  }

  reader.pointerDown = (event) => {
    const { pointerType, timeStamp, button, buttons } = event
    by = pointerType
    stir()
    nib.hidden = true
    wanting = null
    if (!reader.isOpen || reader.phase !== 'reading') return down(event)
    if (reader.ink) Object.assign(reader.ink, { by: pointerType, clock: timeStamp / 1000 })
    if (pointerType === 'mouse' && reader.tool && button === 1) return holding(null, event)
    if (pointerType === 'mouse' && reader.tool && button) return
    if (pointerType === 'pen' && buttons & ERASING) return holding('eraser', event)
    if (pointerType === 'pen' && !reader.tool && !reader.pointers.size) return wait(event)
    down(event)
  }

  reader.pointerMove = (event) => {
    const { pointerId, pointerType, clientX, clientY } = event
    by = pointerType
    stir()
    if (wanting) write(event)
    if (pointerType === 'pen' && !event.buttons) hover(event)
    else if (reader.tool && !event.buttons) wear()
    const { drawing, ink } = reader
    const pointer = reader.pointers.get(pointerId)
    if (drawing?.mode !== 'ink' || pointerId !== drawing.id || !pointer) return move(event)
    Object.assign(pointer, { x: clientX, y: clientY })
    for (const { at, time } of samplesOf(event, 1000 * ink.clock)) {
      const hit = reader.hitPage(at.clientX, at.clientY)
      if (hit?.page === drawing.page) ink.extend(hit.u, hit.v, forceOf(at), leanOf(at), time / 1000)
      ink.clock = time / 1000
    }
    ink.follow(event.shiftKey)
    app.invalidate()
  }

  reader.pointerUp = (event) => {
    wanting = null
    if (reader.ink) reader.ink.clock = event.timeStamp / 1000
    up(event)
  }

  hand().then((loaded) => { image = loaded; wear() }, (failure) => console.warn('pointer', failure.message))
  canvas.addEventListener('pointerleave', () => { nib.hidden = true })
  inkSettings.onChange(() => wear())
}
