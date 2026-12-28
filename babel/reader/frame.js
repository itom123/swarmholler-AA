import { open } from './printed.js'
import { host } from './realm.js'

const ROOM = { side: 14, number: 7, head: 12, foot: 12 }
const READING_PX = 17
const CLOSEST = 4
const CLOSER = 1.6
const WORTH = 1.06
const AT_REST = 1.05
const SPREADS = 10
const STRAYS_FROM = 6
const STRAY = 0.025
const LEAST = 0.25
const NARROWEST = 0.2
const MIRRORED = 0.04
const SLACK = 0.007
const FEW_LINES = 3
const PATIENCE_MS = 4000
const AT_ONCE = 5
const GRID = 128
const REACH = 7
const INK = 0.86
const SPECKS = 6
const EDGE = 1.5
const HAIR = 0.002
const STILL = { scale: 0.005, far: 0.05 }
const MOST_KEPT = 200
const LATE = Symbol('the words did not come in time')
const KEPT = `library.print@${host.account}`

const clamp = (x, low, high) => Math.min(high, Math.max(low, x))
const wide = ({ l, r }) => r - l
const mirror = ({ l, r, t, b }) => ({ l: 1 - r, r: 1 - l, t, b })
const middling = (values) => values.sort((a, b) => a - b)[values.length >> 1]

export const around = (boxes) => ({
  l: Math.min(...boxes.map(({ l }) => l)), r: Math.max(...boxes.map(({ r }) => r)),
  t: Math.min(...boxes.map(({ t }) => t)), b: Math.max(...boxes.map(({ b }) => b)),
})

export function printOf(words) {
  const lines = (words?.lines ?? []).filter(({ x0, x1, y0, y1 }) => x1 > 0 && x0 < 1 && y1 > 0 && y0 < 1)
  if (!lines.length) return null
  const { l, r, t, b } = around(lines.map(({ x0, x1, y0, y1 }) => ({ l: x0, r: x1, t: y0, b: y1 })))
  return { l: Math.max(0, l), r: Math.min(1, r), t: Math.max(0, t), b: Math.min(1, b), lines: lines.length, type: middling(lines.map(({ h }) => h)) }
}

function usual(prints) {
  const edge = (key, way) => {
    const [first, second] = prints.map((print) => print[key]).sort((a, b) => way * (a - b))
    return prints.length >= STRAYS_FROM && Math.abs(first - second) > STRAY ? second : first
  }
  return { l: edge('l', 1), r: edge('r', -1), t: edge('t', 1), b: edge('b', -1) }
}

export function frameOf(pages) {
  const found = pages.filter(({ print }) => print && wide(print) > NARROWEST)
  if (!found.length || found.length < LEAST * pages.length) return null
  const [even, odd] = [0, 1].map((rest) => found.filter(({ n }) => n % 2 === rest).map(({ print }) => print)).map((prints) => (prints.length ? usual(prints) : null))
  const [one, other] = [even ?? mirror(odd), odd ?? mirror(even)]
  const both = around([mirror(one), other])
  const alike = wide(both) - Math.max(wide(one), wide(other)) < MIRRORED
  const { t, b } = both
  return { sides: alike ? [mirror(both), both] : [{ ...one, t, b }, { ...other, t, b }], type: middling(found.map(({ print }) => print.type)) }
}

export const withNumbers = (box, n, reach = 0) => (n % 2 ? { ...box, r: Math.min(1, box.r + reach) } : { ...box, l: Math.max(0, box.l - reach) })

export function stretch(box, more) {
  const { l, r, t, b } = more
  return { l: box.l - l > SLACK ? l : box.l, r: r - box.r > SLACK ? r : box.r, t: box.t - t > SLACK ? t : box.t, b: b - box.b > SLACK ? b : box.b }
}

export function middle(from, to, size, room, before, after) {
  const half = Math.min(0.5, room / 2 / size)
  return clamp(clamp((from + to) / 2, half, 1 - half), to - (room / 2 - after) / size, from + (room / 2 - before) / size)
}

export function beyond({ data, width, height }, box) {
  const light = Float32Array.from({ length: width * height }, (_, i) => 0.3 * data[4 * i] + 0.59 * data[4 * i + 1] + 0.11 * data[4 * i + 2])
  const isInk = (x, y) => {
    let paper = 0
    for (let k = -REACH; k <= REACH; k += 1) {
      if (x + k >= 0 && x + k < width) paper = Math.max(paper, light[y * width + x + k])
      if (y + k >= 0 && y + k < height) paper = Math.max(paper, light[(y + k) * width + x])
    }
    return light[y * width + x] < INK * paper
  }
  const [l, r, t, b] = [box.l * width - EDGE, box.r * width + EDGE, box.t * height - EDGE, box.b * height + EDGE]
  const found = { l: [], r: [], t: [], b: [] }
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const side = x + 1 <= l ? 'l' : x >= r ? 'r' : y + 1 <= t ? 't' : y >= b ? 'b' : null
      if (side && isInk(x, y)) found[side].push(side === 'l' || side === 'r' ? x : y)
    }
  }
  const outermost = (key, way) => found[key].sort((a, b) => way * (a - b))[SPECKS - 1]
  const [left, right, top, foot] = [outermost('l', 1), outermost('r', -1), outermost('t', 1), outermost('b', -1)]
  return { l: left === undefined ? box.l : left / width, r: right === undefined ? box.r : (right + 1) / width, t: top === undefined ? box.t : top / height, b: foot === undefined ? box.b : (foot + 1) / height }
}

function onCanvas({ data, width, height }) {
  const sheet = Object.assign(document.createElement('canvas'), { width, height })
  sheet.getContext('2d').putImageData(new ImageData(data, width, height), 0, 0)
  return sheet
}

function small(canvas) {
  const [width, height] = [GRID, Math.round((GRID * canvas.height) / canvas.width)]
  const copy = Object.assign(document.createElement('canvas'), { width, height })
  const pen = copy.getContext('2d', { willReadFrequently: true })
  pen.imageSmoothingQuality = 'high'
  pen.drawImage(canvas.data ? onCanvas(canvas) : canvas, 0, 0, width, height)
  return pen.getImageData(0, 0, width, height)
}

const list = () => { try { return JSON.parse(localStorage.getItem(KEPT)) ?? {} } catch { return {} } }
const keyOf = ({ size, pages, turned }) => `${size} ${pages} ${turned ?? 0}`

function recall(book) {
  const [key, frame] = list()[book.id] ?? []
  return key === keyOf(book) ? frame : undefined
}

function remember(book, frame) {
  const { [book.id]: _, ...others } = list()
  const rows = [...Object.entries(others), [book.id, [keyOf(book), frame]]].slice(-MOST_KEPT)
  try { localStorage.setItem(KEPT, JSON.stringify(Object.fromEntries(rows), (_, value) => (typeof value === 'number' ? Number(value.toFixed(4)) : value))) } catch { }
}

const inset = (side) => parseFloat(document.documentElement.style.getPropertyValue(`--safe-${side}`)) || 0

export function connect({ reader }) {
  const measureView = reader.measureView.bind(reader)
  const setRest = reader.setRest.bind(reader)
  const settleView = reader.settleView.bind(reader)
  const fitText = reader.fitText.bind(reader)
  const readText = reader.readText.bind(reader)
  const showPage = reader.showPage.bind(reader)
  const pictures = new Map()
  const leans = [0, 0]
  let feeling = 0
  let late = false
  let visit = null
  let studied = null
  let frame = null
  let paper = 0
  let measuring = false
  let whole = false

  const spreadToCome = () => (reader.fan ? reader.fan.s1 : reader.ahead)
  const pageOn = (side) => 2 * spreadToCome() + reader.d.from - 1 + side
  const reach = () => open.prints?.reach ?? 0
  const usualOn = (n) => frame.sides[Math.abs(n) % 2]
  const roomOn = (n) => (!reach() ? [ROOM.side, ROOM.side] : n % 2 ? [ROOM.side, ROOM.number] : [ROOM.number, ROOM.side])
  const boxOf = (n) => withNumbers(printBoxOf(n), n, reach())

  function printBoxOf(n) {
    let box = usualOn(n)
    const print = printOf(reader.text?.words(n, () => refit(n)))
    if (print) box = stretch(box, print)
    const picture = pictures.get(n)
    if (!picture || picture.scanned && print?.lines > FEW_LINES) return box
    picture.box ??= beyond(picture.image, usualOn(n))
    picture.image = null
    return stretch(box, picture.box)
  }

  function leanOn(side) {
    const n = reader.spreadPages()[side ? 'right' : 'left']
    if (!n) return false
    const { l, r } = usualOn(n)
    const [a, b] = [reader.pagePx(n, l, 0.5), reader.pagePx(n, r, 0.5)]
    if (!a || !b) return false
    const page = reader.pageAt(side, reader.zoom)
    const flat = reader.app.width / 2 + (page.x - reader.pan.x) / reader.worldPerPx() + ((l + r) / 2 - 0.5) * page.w
    const lean = ((a[0] + b[0]) / 2 - flat) / page.w
    if (Math.abs(lean - leans[side]) < HAIR) return false
    leans[side] = lean
    return true
  }

  function feel() {
    feeling ||= requestAnimationFrame(() => {
      feeling = 0
      if (!reader.solo || !frame) return
      const { root } = reader
      const pose = reader.readPose({ pos: root.position.clone(), quat: root.quaternion.clone(), scale: 1 })
      const lies = Math.abs(root.scale.x / pose.scale - 1) < STILL.scale && root.position.distanceTo(pose.pos) < STILL.far
      const moved = lies ? [0, 1].filter(leanOn) : []
      late ||= moved.length > 0
      if (late && !reader.riding && !reader.gesture) {
        late = false
        refit()
      }
      if (!lies || late || reader.nearing || reader.fan || reader.flights.length) feel()
    })
  }

  function zoomFor(box) {
    const { app } = reader
    const [across, down] = [app.width - ROOM.side - roomOn(0)[0], app.height - Math.max(ROOM.head, inset('top')) - Math.max(ROOM.foot, inset('bottom'))]
    let z = paper
    for (let i = 0; i < 6; i += 1) {
      const page = reader.pageAt(1, z)
      z *= Math.min(across / (page.w * Math.max(wide(box), ...frame.sides.map((side) => wide(side) + reach()))), down / (page.h * (box.b - box.t)), READING_PX / (page.h * frame.type))
    }
    return Math.min(CLOSEST, z)
  }

  const printZoom = () => {
    if (!paper || !frame) return 0
    const z = zoomFor(boxOf(pageOn(reader.side)))
    return z > paper * WORTH ? z : 0
  }

  function refit(n = pageOn(reader.side)) {
    if (!reader.solo || !frame || pageOn(reader.side) !== n) return
    const { rest, zoomed } = reader
    const { z, x, y } = reader.setRest()
    if (!zoomed && !reader.isLooking && !reader.riding && !reader.gesture && (z !== rest.z || x !== rest.x || y !== rest.y)) reader.home()
  }

  function take(made) {
    frame = made
    remember(reader.meta, made)
    if (made) reader.resize()
  }

  const wordsOn = (n) => new Promise((done) => {
    const limit = setTimeout(done, PATIENCE_MS, LATE)
    const tell = (words) => { clearTimeout(limit); done(words) }
    const words = reader.text.words(n, tell)
    if (words) tell(words)
  })

  async function study() {
    if (!paper || !reader.doc || frame !== undefined || studied === reader.visit) return
    const here = (studied = reader.visit)
    const { leaves } = reader.d
    const spreads = new Set(Array.from({ length: SPREADS }, (_, k) => Math.round(((k + 0.5) / SPREADS) * leaves)))
    const wanted = [...spreads].flatMap((s) => Object.values(reader.spreadPages(s))).filter(Boolean)
    const pages = []
    let isLate = false
    while (pages.length < wanted.length) {
      const next = wanted.slice(pages.length, pages.length + AT_ONCE)
      const found = await Promise.all(next.map(wordsOn))
      if (reader.visit !== here) return
      isLate ||= found.includes(LATE)
      pages.push(...next.map((n, k) => ({ n, print: found[k] === LATE ? null : printOf(found[k]) })))
    }
    const made = frameOf(pages)
    if (made || !isLate) take(made)
    else studied = null
  }

  reader.measureView = () => {
    if (visit !== reader.visit) {
      visit = reader.visit
      frame = recall(reader.meta)
      pictures.clear()
      whole = false
    }
    measuring = true
    try { measureView() } finally { measuring = false }
    paper = reader.alone
    if (paper) reader.setRest()
    void study()
  }

  function layRest() {
    if (measuring) return setRest()
    reader.alone = paper
    const z = whole ? 0 : printZoom()
    if (!z) return setRest()
    reader.alone = z
    if (!reader.solo) return setRest()
    const { app, side } = reader
    const box = boxOf(pageOn(side))
    const page = reader.pageAt(side, z)
    const unit = reader.worldPerPx(z)
    const u = middle(box.l, box.r, page.w, app.width, ...roomOn(pageOn(side)))
    const v = middle(box.t, box.b, page.h, app.height, Math.max(ROOM.head, inset('top')), Math.max(ROOM.foot, inset('bottom')))
    reader.rest = { z, x: page.x + (u - 0.5 + leans[side]) * page.w * unit, y: page.y + (0.5 - v) * page.h * unit }
    feel()
    return reader.rest
  }

  reader.setRest = () => {
    const { zoomed } = reader
    const rest = layRest()
    if (!zoomed) reader.zoomTarget = Math.min(reader.zoomTarget, rest.z)
    return rest
  }

  reader.settleView = () => {
    const print = printZoom()
    const z = reader.zoomTarget
    if (!print || reader.both || z <= 1 + 0.6 * (paper - 1)) {
      reader.alone = paper
      settleView()
      if (reader.both) whole = false
      return
    }
    whole = z < Math.sqrt(paper * print)
    reader.setRest()
    if (z >= print * AT_REST) return reader.seen()
    reader.home()
    reader.updateBar()
  }

  reader.fitText = (x, y) => {
    if (!printZoom()) return fitText(x, y)
    if (whole) {
      whole = false
      return reader.home()
    }
    const z = reader.zoomTarget
    reader.zoomAround(x, y, z, Math.min(CLOSEST, z * CLOSER), reader.panTarget.clone())
    reader.app.invalidate()
  }

  reader.readText = (doc) => {
    readText(doc)
    void study()
  }

  reader.showPage = (n, canvas, height) => {
    const isLetGo = canvas.data === null || canvas.width < 2
    if (paper && frame !== null && !isLetGo && !pictures.has(n)) pictures.set(n, { image: small(canvas), scanned: !reader.press || canvas.typed === 0 })
    showPage(n, canvas, height)
    if (frame) refit(n)
    else void study()
  }
}
