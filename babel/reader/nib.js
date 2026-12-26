import { inkSettings, makeStroke, TOOL_KIND } from '../js/ink.js'

const ERASING = 2 | 32
const MOVED = 3
const APART_MS = 3.5
const LAST = 'library.nib'
const DEGREE = Math.PI / 180
const UPRIGHT = Math.PI / 2
const SLANT = -72
const LARGEST = 120
const [DARK, LIGHT] = ['rgba(20,22,28,.85)', 'rgba(255,255,255,.95)']
const ERASER = 0.018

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
    return TOOL_KIND[name] ? name : 'pen'
  } catch { return 'pen' }
}

function keep(name) {
  try { localStorage.setItem(LAST, name) } catch { }
}

const svg = (size, inside) => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="${-size / 2} ${-size / 2} ${size} ${size}">${inside}</svg>`)}")`

export function pictureOf(tool, wide, settings = inkSettings) {
  const inLine = (shape, more = '') => `<g fill="none" stroke="${LIGHT}" stroke-width="3"${more}>${shape}</g><g fill="none" stroke="${DARK}" stroke-width="1"${more}>${shape}</g>`
  if (tool === 'eraser') {
    const across = 2 * ERASER * settings.get('eraser').size * wide
    return across > LARGEST ? null : { size: 2 * Math.ceil(across / 2 + 2), draw: inLine(`<circle r="${(across / 2).toFixed(1)}"/>`) }
  }
  const { w, c, tip } = makeStroke(tool, settings)
  const across = w * wide
  if (tip === 'round') {
    const dot = Math.min(LARGEST / 2, Math.max(1.6, across / 2))
    const [from, to] = [dot + 3.5, dot + 8]
    return { size: 2 * Math.ceil(to + 2), draw: `${inLine(`<path d="M0 ${-from}V${-to}M0 ${from}V${to}M${-from} 0H${-to}M${from} 0H${to}"/>`)}<circle r="${dot.toFixed(1)}" fill="rgb(${c})" stroke="${LIGHT}"/>` }
  }
  if (across > LARGEST) return null
  const [long, thin] = [across, Math.max(3, across / 5)]
  const nib = `<rect x="${(-long / 2).toFixed(1)}" y="${(-thin / 2).toFixed(1)}" width="${long.toFixed(1)}" height="${thin.toFixed(1)}" rx="1"/>`
  const turn = ` transform="rotate(${SLANT})"`
  return { size: 2 * Math.ceil(across / 2 + 3), draw: `${inLine(nib, turn)}<g fill="rgb(${c})"${turn}>${nib}</g>` }
}

export function holdTheNib(app) {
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

  function wear(tool = reader.tool) {
    if (!tool || !reader.isOpen) return
    const wide = reader.d.Wp / reader.worldPerPx(reader.zoomTarget)
    const picture = pictureOf(tool, wide)
    const cursor = picture ? `${svg(picture.size, picture.draw)} ${picture.size / 2} ${picture.size / 2}, crosshair` : 'crosshair'
    if (cursor === worn) return
    worn = cursor
    style.setProperty('--nib', cursor)
    if (picture) Object.assign(nib.style, { width: `${picture.size}px`, height: `${picture.size}px`, backgroundImage: svg(picture.size, picture.draw) })
  }

  function hover({ clientX, clientY, target }) {
    const isShown = hasNoCursor && target === canvas && reader.phase === 'reading'
    nib.hidden = !isShown
    if (!isShown) return
    wear(reader.tool ?? nibOf)
    nib.style.translate = `calc(${clientX}px - 50%) calc(${clientY}px - 50%)`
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
    if (TOOL_KIND[reader.tool]) keep((nibOf = reader.tool))
    wear()
  }

  reader.pointerDown = (event) => {
    const { pointerType, timeStamp, button, buttons } = event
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

  canvas.addEventListener('pointerleave', () => { nib.hidden = true })
  inkSettings.onChange(() => wear())
}
