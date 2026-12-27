import { FLAG } from '../js/markers.js'
import { PAST } from './film.js'
import { touch } from './strips.js'

const SLOW = 0.35
const RESTED_MS = 260
const HELD_MS = 420
const UPRIGHT = 1.15
const STRETCH = 0.22
const LIFTS_PX = 64
const LIFTS_SHARE = 0.45
const FLICK = 650
const AHEAD_S = 0.12
const STAYS = 0.4
const SOFT = { hand: 0.045, glide: 0.17 }
const CLEAR = 10
const LEAST_PX = 6
const BESIDE_CM = 0.7
const RIM = 0.92
const SHOWN = 'library.edge.shown'
const SHOWN_MS = 1200
const ARRIVES_MS = 80
const THERE = 0.02

const clamp = (value, low, high) => Math.min(high, Math.max(low, value))
const inset = (side) => parseFloat(document.documentElement.style.getPropertyValue(`--safe-${side}`)) || 0

export function intentOf({ x, y, ms, still = 0 }) {
  if (Math.abs(y) > UPRIGHT * Math.abs(x)) return 'look'
  return still > RESTED_MS || Math.hypot(x, y) / Math.max(1, ms) < SLOW ? 'look' : 'flip'
}

export function stretched(value, low, high) {
  if (value < low) return low + (value - low) * STRETCH
  return value > high ? high + (value - high) * STRETCH : value
}

export function stopFor(value, speed, home, low, high) {
  const to = value + speed * AHEAD_S
  for (const end of [low, high]) if (end !== home && (to - home) / (end - home) > STAYS) return end
  return home
}

export function connect(app) {
  const { reader, ui } = app
  const [down, move, up, tap, home, turning, setTool] = ['pointerDown', 'pointerMove', 'pointerUp', 'tap', 'home', 'turning', 'setTool'].map((name) => reader[name].bind(reader))
  let visit = 0
  let waiting = null
  reader.isLooking = false

  function bounds() {
    const { rest, side, d } = reader
    const { z } = rest
    const unit = reader.worldPerPx(z)
    const page = reader.pageAt(side, z)
    const [wide, high] = [app.width / 2, app.height / 2]
    const way = side ? 1 : -1
    const beside = (Math.max(PAST, reader.halfWidth - d.Wp) + BESIDE_CM) * page.cm
    const edge = page.x + way * (page.w / 2 + beside - wide) * unit
    const head = page.y + (page.h / 2 + (FLAG.H + 0.5) * page.cm - high + inset('top') + CLEAR) * unit
    const foot = page.y - (page.h / 2 + 0.9 * page.cm - high + inset('bottom') + CLEAR) * unit
    const least = LEAST_PX * unit
    const isWorth = (stop, from, direction) => ((stop - from) * direction > least ? stop : from)
    const out = isWorth(edge, rest.x, way)
    return { way, unit, x: [Math.min(rest.x, out), Math.max(rest.x, out)], y: [isWorth(foot, rest.y, -1), isWorth(head, rest.y, 1)] }
  }

  const canLook = (g) => g?.mode === 'pending' && reader.solo && !reader.zoomed && !reader.tool && !reader.fan && !reader.flights.length && !g.hand
  const hasRoom = ([low, high]) => high - low > 0

  function isInside({ clientX, clientY }) {
    if (!reader.solo || reader.zoomed || reader.tool || reader.pointers.size) return false
    const hit = reader.hitPage(clientX, clientY)
    return !!hit && hit.uvx < RIM
  }

  function start(g, p, isLevel) {
    const room = bounds()
    if (isLevel ? !hasRoom(room.x) : !hasRoom(room.y) && !reader.isLooking) return false
    clearTimeout(reader.holdT)
    clearTimeout(visit)
    Object.assign(g, { mode: 'look', room, from: { x: reader.pan.x, y: reader.pan.y }, at: { x: p.x, y: p.y } })
    reader.isLooking = true
    app.clearPeek()
    ui.restChrome()
    return true
  }

  function drag(g, p) {
    const { room: { x, y, unit, way }, from, at } = g
    const wanted = { x: from.x - (p.x - at.x) * unit, y: from.y + (p.y - at.y) * unit }
    const past = way * (wanted.x - (way > 0 ? x[1] : x[0])) / unit
    if (past > LIFTS_PX && Math.abs(p.x - p.x0) > LIFTS_SHARE * app.width && !g.isLast) {
      if (reader.startDrag(way, p.x, p.y, true)) {
        g.mode = 'turn'
        reader.isLooking = false
        return
      }
      g.isLast = true
    }
    reader.panTarget.set(stretched(wanted.x, ...x), stretched(wanted.y, ...y))
    reader.panSoft = SOFT.hand
    app.invalidate()
  }

  function settle(x, y) {
    reader.isLooking = Math.hypot(x - reader.rest.x, y - reader.rest.y) > 1e-6
    reader.panTarget.set(x, y)
    reader.panSoft = SOFT.glide
    app.invalidate()
  }

  function letGo(g, p, isCancelled) {
    const { room: { x, y, unit, way } } = g
    const { rest, panTarget } = reader
    if (isCancelled) return settle(rest.x, rest.y)
    if (-way * p.vx > FLICK) {
      reader.isLooking = false
      if (way > 0 ? reader.next() : reader.prev()) return
    }
    const [to, high] = [stopFor(panTarget.x, -p.vx * unit, rest.x, ...x), stopFor(panTarget.y, p.vy * unit, rest.y, ...y)]
    settle(to, high)
    if (reader.isLooking) touch()
  }

  function stayFor(ms) {
    const isThere = Math.hypot(reader.pan.x - reader.panTarget.x, reader.pan.y - reader.panTarget.y) < THERE
    const go = () => { if (reader.isLooking && !reader.gesture) reader.home() }
    visit = isThere ? setTimeout(go, ms) : setTimeout(stayFor, ARRIVES_MS, ms)
  }

  reader.home = () => {
    clearTimeout(visit)
    reader.isLooking = false
    home()
  }

  reader.turning = (fl) => {
    reader.isLooking = false
    turning(fl)
  }

  reader.setTool = (tool) => {
    if (reader.isLooking) reader.home()
    setTool(tool)
  }

  function putDown(event) {
    if (!reader.isLooking && !isInside(event)) return down(event)
    reader.startDrag = () => false
    try { down(event) } finally { delete reader.startDrag }
  }

  function undoLateHold({ pointerId, clientX, clientY, timeStamp }) {
    const p = reader.pointers.get(pointerId)
    if (!waiting || !p || reader.gesture?.mode !== 'pick' || reader.pointers.size > 1) return
    if (timeStamp - p.t0 >= HELD_MS || Math.hypot(clientX - p.x0, clientY - p.y0) <= waiting.far) return
    reader.dropPicked()
    reader.gesture = waiting
  }

  reader.pointerDown = (event) => {
    clearTimeout(visit)
    if (reader.pointers.size) reader.isLooking = false
    putDown(event)
    waiting = reader.gesture?.mode === 'pending' ? reader.gesture : null
  }

  reader.pointerMove = (event) => {
    undoLateHold(event)
    const g = reader.gesture
    const p = reader.pointers.get(event.pointerId)
    if (!p || reader.pointers.size > 1 || g?.mode !== 'look' && !canLook(g)) return move(event)
    if (g.mode === 'pending') {
      const [x, y] = [event.clientX - p.x0, event.clientY - p.y0]
      if (Math.hypot(x, y) <= g.far) {
        if (Math.hypot(x, y) > 1) g.movedAt ??= event.timeStamp
        return move(event)
      }
      const { way } = bounds()
      const isLevel = Math.abs(y) <= UPRIGHT * Math.abs(x)
      const intent = intentOf({ x, y, ms: event.timeStamp - (g.movedAt ?? p.t0), still: (g.movedAt ?? event.timeStamp) - p.t0 })
      const isBack = reader.isLooking && isLevel && x * way > 0
      if (isBack && intent === 'flip') {
        clearTimeout(reader.holdT)
        g.mode = 'none'
        return reader.home()
      }
      if (intent === 'flip' || isLevel && x * way > 0 && !reader.isLooking || !start(g, p, isLevel)) return move(event)
    }
    const passed = Math.max(1, event.timeStamp - p.lt)
    p.vx += (((event.clientX - p.lx) / passed) * 1000 - p.vx) * 0.5
    p.vy += (((event.clientY - p.ly) / passed) * 1000 - p.vy) * 0.5
    Object.assign(p, { x: event.clientX, y: event.clientY, lx: event.clientX, ly: event.clientY, lt: event.timeStamp })
    drag(g, p)
  }

  reader.pointerUp = (event) => {
    const g = reader.gesture
    const p = reader.pointers.get(event.pointerId)
    if (g?.mode !== 'look' || !p) return up(event)
    reader.pointers.delete(event.pointerId)
    reader.gesture = null
    if (event.timeStamp - p.lt > 90) p.vx = p.vy = 0
    letGo(g, p, event.type === 'pointercancel')
  }

  reader.tap = (x, y, ...more) => {
    if (!reader.isLooking || reader.pickFlag(x, y)) return tap(x, y, ...more)
    app.clearPeek()
    reader.home()
  }

  reader.showEdge = () => {
    if (!reader.solo || reader.zoomed || reader.isLooking || localStorage.getItem(SHOWN)) return
    const { way, x, y } = bounds()
    if (!hasRoom(x)) return
    localStorage.setItem(SHOWN, '1')
    settle(way > 0 ? x[1] : x[0], clamp(reader.rest.y, ...y))
    stayFor(SHOWN_MS)
  }
}
