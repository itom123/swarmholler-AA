import { findPrint, type Region } from './print'

export type Engine = { canvas: HTMLCanvasElement; draw(): void; invalidate(): void; isElsewhere?(): boolean }
type Picture = { canvas: HTMLCanvasElement; print: HTMLElement }

const REACH = 28
const NEAR = 12
const SETTLED_MS = 150
const ARRIVED_MS = 400
const LOOK_MS = 600

const isSeen = (host: HTMLElement) => host.checkVisibility?.({ opacityProperty: true, visibilityProperty: true }) ?? true
const wantsFrost = () => matchMedia('(prefers-reduced-transparency: reduce)').matches
const movingParts = () => document.getAnimations().map(({ effect }) => (effect as KeyframeEffect | null)?.target)

function regionAround(host: HTMLElement, reach: number): Region | null {
  if (!host.offsetWidth) return null
  const box = host.getBoundingClientRect()
  const left = Math.max(0, Math.floor(box.left - reach))
  const top = Math.max(0, Math.floor(box.top - reach))
  const right = Math.min(innerWidth, Math.ceil(box.right + reach))
  const bottom = Math.min(innerHeight, Math.ceil(box.bottom + reach))
  return right > left && bottom > top ? { left, top, right, bottom } : null
}

const holds = (whole: Region | undefined, part: Region) => !!whole && whole.left <= part.left && whole.top <= part.top && whole.right >= part.right && whole.bottom >= part.bottom

export function pictureStage(app: Engine, room: HTMLElement, hosts: () => HTMLElement[]): { refresh(): void; end(): void } {
  if (typeof app.draw !== 'function') return { refresh() {}, end() {} }
  const { canvas: stage } = app
  const pictures = new Map<HTMLElement, Picture>()
  const pictured = new Map<HTMLElement, Region>()
  const draw = app.draw.bind(app)
  let told = -Infinity
  let looked = -Infinity
  let timer = 0
  let arrival = 0
  let screen = ''
  let isBehind = false

  const pictureFor = (host: HTMLElement) => {
    const known = pictures.get(host)
    if (known) return known
    const made = { canvas: document.createElement('canvas'), print: document.createElement('i') }
    made.canvas.className = 'behind'
    made.print.className = 'print'
    made.print.textContent = 'print'
    room.append(made.canvas, made.print)
    pictures.set(host, made)
    return made
  }

  const look = () => {
    looked = performance.now()
    const hosts = [...pictured.keys()]
    const isFrosted = wantsFrost()
    const boxes = hosts.map((host) => host.getBoundingClientRect())
    const found = findPrint(hosts.map((host, k) => ({ picture: pictures.get(host)!.canvas, region: pictured.get(host)!, box: boxes[k] })))
    hosts.forEach((host, k) => {
      const { left, top, width, height } = boxes[k]
      Object.assign(pictures.get(host)!.print.style, { display: found[k] || isFrosted ? 'block' : 'none', left: `${left + width / 2}px`, top: `${top + height / 2}px` })
    })
  }

  const tell = () => {
    told = performance.now()
    for (const host of pictures.keys()) if (host.isConnected) host.dispatchEvent(new Event('glass-measure'))
  }

  const settle = () => {
    if (isBehind && !document.hidden && !app.isElsewhere?.()) {
      draw()
      copy()
      clearTimeout(timer)
    }
    look()
    tell()
  }

  const settleSoon = () => {
    clearTimeout(timer)
    timer = window.setTimeout(settle, SETTLED_MS)
  }

  const copy = (arriving: HTMLElement[] = []) => {
    isBehind = false
    const ratio = stage.width / innerWidth
    pictured.clear()
    for (const host of hosts()) {
      const region = isSeen(host) || arriving.includes(host) ? regionAround(host, REACH) : null
      if (!region) continue
      const { left, top } = region
      const [width, height] = [region.right - left, region.bottom - top]
      const [w, h] = [Math.round(width * ratio), Math.round(height * ratio)]
      const { canvas: picture } = pictureFor(host)
      if (picture.width !== w || picture.height !== h) Object.assign(picture, { width: w, height: h })
      Object.assign(picture.style, { display: 'block', left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` })
      picture.getContext('2d')!.drawImage(stage, left * ratio, top * ratio, w, h, 0, 0, w, h)
      pictured.set(host, region)
    }
    for (const [host, { canvas, print }] of pictures) if (!pictured.has(host)) canvas.style.display = print.style.display = 'none'
    if (!pictured.size) return
    const now = performance.now()
    if (now - looked > LOOK_MS) look()
    if (now - told > SETTLED_MS) tell()
    settleSoon()
  }

  const refresh = () => {
    if (document.hidden || app.isElsewhere?.()) return
    const parts = movingParts()
    const arriving = hosts().filter((host) => {
      const region = regionAround(host, NEAR)
      return region && !holds(pictured.get(host), region) && (isSeen(host) || parts.some((part) => part?.contains(host)))
    })
    if (!arriving.length) return
    looked = told = -Infinity
    draw()
    copy(arriving)
    clearTimeout(arrival)
    arrival = window.setTimeout(() => app.invalidate(), ARRIVED_MS)
  }

  app.draw = () => {
    draw()
    if (app.isElsewhere?.()) return
    const now = `${innerWidth} ${innerHeight}`
    if (now !== screen) looked = told = -Infinity
    screen = now
    isBehind = pictured.size > 0 && performance.now() - told <= SETTLED_MS
    if (isBehind) settleSoon()
    else copy()
  }
  refresh()
  return {
    refresh,
    end() {
      clearTimeout(timer)
      clearTimeout(arrival)
      app.draw = draw
      for (const { canvas, print } of pictures.values()) {
        canvas.remove()
        print.remove()
      }
    },
  }
}
