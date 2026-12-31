import { boxes } from '../js/text.js'
import { byBlock, fromContents, fromPdf, fromText, isFor, spotsOf, under, webAddress } from './anchors.js'
import { isPages } from './forms.js'
import { editionOf } from './printed.js'
import { host } from './realm.js'
import * as slip from './slip.js'
import * as store from './store.js'
import { xray } from './xray.js'

const SLACK = { mouse: 2, touch: 16, turning: 3 }
const FRONT = 40
const AGAIN_MS = 450
const PRESS_MS = 60
const HELD_MS = 400
const STILL_FRAMES = 30
const SEEN_MS = 140
const BARS_MS = 5000
const STILL = 8
const STEPS = 6
const SVG = 'http://www.w3.org/2000/svg'

function build() {
  const mark = document.createElementNS(SVG, 'svg')
  mark.id = 'link-mark'
  mark.setAttribute('aria-hidden', 'true')
  mark.append(document.createElementNS(SVG, 'path'))
  document.body.append(mark)
  return mark
}

function follower(edition, src) {
  const worker = new Worker(new URL('./tracer.js', import.meta.url), { type: 'module' })
  const found = new Promise((done, failed) => {
    worker.onmessage = ({ data }) => (data.failed ? failed(new Error(data.failed)) : done(data.found))
    worker.onerror = (failure) => failed(new Error(failure.message || 'The links cannot be read.'))
  }).finally(() => worker.terminate())
  void src.arrayBuffer().then((bytes) => worker.postMessage({ bytes, edition }, [bytes]), () => worker.terminate())
  return { found, stop: () => worker.terminate() }
}

export function connect(app) {
  const { reader, ui } = app
  const mark = build()
  let book = null
  let shown = null
  let pressed = null
  let followed = -Infinity
  let before = []
  let frame = 0
  let still = 0
  let drawn = ''

  const isHere = (mine) => book === mine && reader.isOpen && reader.visit === mine.visit
  const isFree = () => !!book && reader.phase === 'reading' && !reader.tool && !reader.fan && !reader.flights.length
  const sheetOf = () => ({ width: reader.meta.pageW, height: reader.meta.pageH })

  const wordsOn = (page) => new Promise((done) => {
    const words = reader.text?.words(page, done)
    if (words) done(words)
  })

  async function inPdf(mine, page) {
    const sheet = await reader.doc.getPage(page)
    const [notes, view] = [await sheet.getAnnotations(), sheet.getViewport({ scale: 1 })]
    const { d } = reader
    const links = fromPdf(notes, { width: view.width, height: view.height, place: d.Wp / d.Hp, toView: (x, y) => view.convertToViewportPoint(x, y) })
    if (links.length || page > FRONT || !reader.outline?.length || !isHere(mine)) return links
    return fromContents(await wordsOn(page), reader.outline)
  }

  async function inText(mine, page) {
    const words = await wordsOn(page)
    if (!isHere(mine) || !words?.lines) return []
    if (page <= (reader.meta.text.front ?? 0) || reader.meta.rtl) {
      const listed = fromContents(words, reader.outline ?? [], { isOurs: true })
      if (listed.length) return listed
    }
    const { map, links } = await mine.trail
    return links ? fromText(map.lines[page - 1] ?? [], words, links, { boxes, ...sheetOf() }) : []
  }

  function linksOn(page) {
    if (!book) return null
    const { pages } = book
    if (!pages.has(page)) {
      const mine = book
      pages.set(page, null)
      const isEarly = !reader.outline
      void (reader.meta.text ? inText : inPdf)(mine, page).then((links) => {
        if (isEarly && reader.outline && !links.length) pages.delete(page)
        else pages.set(page, links)
      }, (failure) => {
        pages.set(page, [])
        if (isHere(mine)) console.warn('links', failure.message)
      })
    }
    return pages.get(page)
  }

  const prepare = () => { if (book && reader.doc && reader.d) for (const page of Object.values(reader.spreadPages())) if (page) linksOn(page) }

  async function follow({ meta, visit }) {
    const mine = book
    if (!meta.text || isPages(meta.id) || !editionOf(meta.text)) return {}
    const made = await store.getMade(meta.id)
    if (!made?.map || !made.src || !isHere(mine) || reader.visit !== visit) return {}
    mine.map = made.map
    mine.tracing = follower(editionOf(meta.text), made.src)
    const found = await mine.tracing.found
    return found && isFor(made.map, found.lengths) ? { map: made.map, links: byBlock(found.links) } : {}
  }

  const isText = ({ meta }) => !!meta.text && /\.epub$/i.test(meta.fileName ?? '')

  function open() {
    close()
    book = { visit: reader.visit, pages: new Map(), trail: Promise.resolve({}), map: null, tracing: null }
    if (isText(reader)) book.trail = follow(reader).catch((failure) => { console.warn('links', failure.message); return {} })
    prepare()
  }

  function close() {
    before = []
    book?.tracing?.stop()
    book = null
    hide()
  }

  function linkAt(x, y, isMouse) {
    const hit = isFree() ? reader.hitPage(x, y) : null
    const links = hit && [...xray.linksOn?.(hit.page) ?? [], ...linksOn(hit.page) ?? []]
    if (!links?.length) return null
    const { d } = reader
    const pixel = reader.worldPerPx() / reader.root.scale.x
    const slack = isMouse ? SLACK.mouse : reader.turnAt(x, y) ? SLACK.turning : SLACK.touch
    const link = under(links, [hit.u, hit.v], { across: d.Wp / pixel, down: d.Hp / pixel, slack })
    return link && !link.isDead ? { link, page: hit.page } : null
  }

  function outline({ link: { boxes }, page }) {
    const parts = boxes.map(({ x0, x1, y0, y1 }) => {
      const along = Array.from({ length: STEPS + 1 }, (_, k) => x0 + ((x1 - x0) * k) / STEPS)
      const points = [...along.map((u) => reader.pagePx(page, u, y0)), ...along.toReversed().map((u) => reader.pagePx(page, u, y1))]
      return points.every(Boolean) ? `M${points.map((point) => point.map((value) => value.toFixed(1)).join(' ')).join('L')}Z` : ''
    })
    return parts.join('')
  }

  function draw() {
    cancelAnimationFrame(frame)
    if (!shown) return
    const path = outline(shown)
    if (!path) return hide()
    still = path === drawn ? still + 1 : 0
    if (!still) mark.firstChild.setAttribute('d', drawn = path)
    if (still < STILL_FRAMES) frame = requestAnimationFrame(draw)
  }

  function show(found) {
    const isNew = shown?.link !== found.link
    shown = found
    still = 0
    draw()
    if (isNew && shown) mark.classList.add('on')
  }

  function hide() {
    clearTimeout(pressed?.timer)
    pressed = null
    if (!shown) return
    shown = null
    mark.classList.remove('on')
  }

  async function pageOf({ dest }) {
    const { doc } = reader
    const place = typeof dest === 'string' ? await doc.getDestination(dest) : dest
    if (!Array.isArray(place)) return null
    const [sheet, { name = '' } = {}, one, two] = place
    const page = typeof sheet === 'number' ? doc.back?.(sheet + 1) ?? sheet + 1 : sheet ? await doc.getPageIndex(sheet) + 1 : 0
    if (!(page >= 1 && page <= reader.meta.pages)) return null
    const high = name === 'XYZ' ? two : /^FitB?H$/.test(name) ? one : null
    if (typeof high !== 'number' || !reader.zoomed) return { page }
    const view = (await doc.getPage(page)).getViewport({ scale: 1 })
    return { page, v: Math.min(1, Math.max(0, view.convertToViewportPoint(0, high)[1] / view.height)) }
  }

  function whereTo(link) {
    if (link.page) return { page: link.page }
    if (link.place) return spotsOf(book.map, reader.meta.pageH)(link.place)
    return pageOf(link).catch(() => null)
  }

  function go({ page, v }) {
    const { zoomed: wasZoomed, s, side, finger } = reader
    const to = reader.spreadWith(page)
    if (to !== s && to !== finger?.s) {
      before.push(finger)
      reader.finger = { s, side, spot: wasZoomed ? reader.spot() : null }
    }
    reader.goToPage(page)
    if (wasZoomed && v) reader.lookAt(page, 0.5, v)
    ui.pokeChrome(BARS_MS)
  }

  function showName({ link, page }) {
    setTimeout(hide, SEEN_MS)
    const [first] = link.boxes
    const [top, foot] = [first.y0, first.y1].map((v) => reader.pagePx(page, (first.x0 + first.x1) / 2, v))
    app.draw()
    if (top && foot) link.open([foot[0], foot[1], foot[1] - top[1]])
  }

  reader.leap = (page) => go({ page })

  async function take({ link }, orElse) {
    const mine = book
    const [to] = await Promise.all([whereTo(link), new Promise((done) => { setTimeout(done, SEEN_MS) })])
    hide()
    if (!isHere(mine)) return
    if (to) return go(to)
    link.isDead = true
    orElse()
  }

  const [tap, down, move, up, mouseHover, readText, shut, changed] = ['tap', 'pointerDown', 'pointerMove', 'pointerUp', 'mouseHover', 'readText', 'close', 'onSpreadChanged'].map((name) => reader[name].bind(reader))

  reader.readText = (doc) => {
    readText(doc)
    open()
  }

  reader.close = (...how) => {
    close()
    return shut(...how)
  }

  const goBack = reader.returnToFinger.bind(reader)
  reader.returnToFinger = (...how) => {
    const { finger } = reader
    goBack(...how)
    if (!finger || reader.finger) return
    const last = before.pop()
    if (!last || last.s === finger.s) return
    reader.finger = last
    reader.jumpLanded = finger.s
    reader.syncFinger()
  }

  reader.onSpreadChanged = () => {
    changed()
    if (!reader.finger) before = []
    hide()
    prepare()
  }

  reader.tap = (x, y, type, at) => {
    if (performance.now() - followed < AGAIN_MS) return
    const found = slip.isOpen() || reader.pickFlag(x, y) ? null : linkAt(x, y, type === 'mouse')
    if (!found) {
      hide()
      return tap(x, y, type, at)
    }
    followed = performance.now()
    app.clearPeek()
    show(found)
    if (found.link.open) return void showName(found)
    if (!found.link.url) return void take(found, () => tap(x, y, type, at))
    setTimeout(hide, SEEN_MS)
    app.draw()
    host.outside?.(webAddress(found.link.url), app.canvas)
  }

  reader.pointerDown = (event) => {
    const { clientX: x, clientY: y, pointerType, pointerId } = event
    const isMouse = pointerType === 'mouse'
    hide()
    const found = reader.pointers.size ? null : linkAt(x, y, isMouse)
    if (!found) return down(event)
    const seen = () => { show(found); pressed.timer = setTimeout(hide, HELD_MS - PRESS_MS) }
    pressed = { pointerId, x, y, timer: setTimeout(seen, isMouse ? 0 : PRESS_MS) }
    reader.startDrag = () => false
    try { down(event) } finally { delete reader.startDrag }
  }

  reader.pointerMove = (event) => {
    if (pressed && pressed.pointerId === event.pointerId && Math.hypot(event.clientX - pressed.x, event.clientY - pressed.y) > STILL) hide()
    move(event)
  }

  reader.pointerUp = (event) => {
    clearTimeout(pressed?.timer)
    const wasPressed = !!pressed
    pressed = null
    up(event)
    if (wasPressed && performance.now() - followed > SEEN_MS) hide()
  }

  reader.mouseHover = (x, y) => {
    mouseHover(x, y)
    const found = reader.pickFlag(x, y) ? null : linkAt(x, y, true)
    xray.hover?.(found?.link ?? null)
    if (!found) return hide()
    reader.hover.target = 0
    app.canvas.style.cursor = 'pointer'
    show(found)
  }

  const onOutline = ui.onOutline?.bind(ui)
  ui.onOutline = (list) => {
    onOutline?.(list)
    if (!book) return
    for (const [page, links] of book.pages) if (links && !links.length) book.pages.delete(page)
    prepare()
  }

  app.canvas.addEventListener('pointerleave', hide)
  window.addEventListener('wheel', hide, { passive: true })
  window.addEventListener('resize', hide)
  window.addEventListener('keydown', hide)
}
