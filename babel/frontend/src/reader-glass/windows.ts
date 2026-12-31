import { glideOf, isStill } from './motion'

type Row = { top: number; first: Element | null }
type Stand = { opener: HTMLElement | null; screen: string; shape: string; left: number; height: number; rows: Map<HTMLElement, Row> }

export const WINDOWS = '.pop, #panel, #finder'
const OPENERS: Record<string, string> = {
  'arrange-pop': '#sort-btn',
  'light-pop': '#light-btn',
  goto: '#rb-pages',
  'ink-pop': '.tray-tools [aria-expanded="true"][aria-pressed="true"]',
  panel: '#bar [aria-pressed="true"]:not(#rb-bookmark, #rb-tablet, #rb-translate)',
}
const GLIDE_MS = 460
const FADE: KeyframeAnimationOptions = { duration: 220, easing: 'ease' }
const ENTER = 0.7
const QUICK_MS = 40
const PATIENCE_MS = 900

const stands = new Map<HTMLElement, Stand>()
const glides = new Map<HTMLElement, Animation[]>()

const fade = (part: Element) => part.animate({ opacity: [0, 1] }, FADE)

function shiftOf(part: HTMLElement) {
  const [x = 0, y = 0] = getComputedStyle(part).translate.split(' ').map((value) => Number.parseFloat(value) || 0)
  return { x, y }
}

function standOf(part: HTMLElement, opener: HTMLElement | null): Stand {
  const rows = [...part.children] as HTMLElement[]
  return {
    opener,
    screen: `${innerWidth} ${innerHeight}`,
    shape: [part.offsetLeft, ...rows.map((row) => `${row.offsetTop}+${row.offsetHeight}`)].join(),
    left: part.offsetLeft,
    height: part.offsetHeight,
    rows: new Map(rows.map((row) => [row, { top: row.offsetTop, first: row.firstElementChild }])),
  }
}

const asShown = (part: HTMLElement, was: Stand): Stand => ({
  ...was,
  left: was.left + shiftOf(part).x,
  height: part.offsetHeight,
  rows: new Map([...was.rows].map(([row, { top, first }]) => [row, { top: top + shiftOf(row).y, first }])),
})

function stop(part: HTMLElement) {
  for (const glide of glides.get(part) ?? []) glide.cancel()
  glides.delete(part)
  delete part.dataset.growing
}

function comeFrom(part: HTMLElement, opener: HTMLElement) {
  const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = part
  const box = opener.getBoundingClientRect()
  const x = box.left + box.width / 2 - offsetLeft
  const y = box.top + box.height / 2 - offsetTop
  part.style.setProperty('--from-x', `${Math.round(Math.min(offsetWidth, Math.max(0, x)))}px`)
  part.style.setProperty('--from-y', `${Math.round(Math.min(offsetHeight, Math.max(0, y)))}px`)
}

function onceCalm(act: () => void) {
  const began = performance.now()
  let last = began
  let quick = 0
  const look = () => {
    const now = performance.now()
    quick = now - last < QUICK_MS ? quick + 1 : 0
    last = now
    if (quick < 2 && now - began < PATIENCE_MS) requestAnimationFrame(look)
    else act()
  }
  requestAnimationFrame(look)
}

function glide(part: HTMLElement, was: Stand, now: Stand) {
  const timing = { duration: GLIDE_MS, easing: glideOf(part) }
  const box = part.animate({ height: [`${was.height}px`, `${now.height}px`], translate: [`${was.left - now.left}px 0`, '0 0'] }, timing)
  const moves = [box]
  for (const [row, { top, first }] of now.rows) {
    const before = was.rows.get(row)
    if (!before) moves.push(fade(row))
    else {
      if (before.top !== top) moves.push(row.animate({ translate: [`0 ${before.top - top}px`, '0 0'] }, timing))
      if (before.first !== first) moves.push(...[...row.children].map(fade))
    }
  }
  part.dataset.growing = ''
  glides.set(part, moves)
  box.onfinish = () => stop(part)
  for (const move of moves) move.pause()
  onceCalm(() => { if (glides.get(part) === moves) for (const move of moves) move.play() })
}

function change(part: HTMLElement, was: Stand, now: Stand) {
  if (part.id !== 'panel') return glide(part, was, now)
  if (was.left === now.left) return void fade(part.querySelector('.panel-body') ?? part)
  fade(part)
  part.animate({ scale: [ENTER, 1] }, { duration: GLIDE_MS, easing: glideOf(part) })
}

export function arrangeWindows() {
  for (const [id, selector] of Object.entries(OPENERS)) {
    const part = document.getElementById(id)
    if (!part) continue
    if (part.hidden) {
      stop(part)
      stands.delete(part)
      continue
    }
    const opener = document.querySelector<HTMLElement>(selector)
    const was = stands.get(part)
    const isMoved = !!was && was.shape !== standOf(part, opener).shape
    const isPassedOn = !!opener && opener !== was?.opener
    if (was && !isMoved && !isPassedOn) continue
    const seen = was && glides.has(part) ? asShown(part, was) : was
    stop(part)
    const now = standOf(part, opener ?? was?.opener ?? null)
    stands.set(part, now)
    if (isPassedOn) comeFrom(part, opener)
    if (seen && !isStill() && seen.screen === now.screen && (isMoved || id === 'panel')) change(part, seen, now)
  }
}
