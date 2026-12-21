/**
 * The ASCII glitch for "no result" (the owner's request), drawn on a dark plate like a small terminal.
 *
 *   decode   on entry the art types itself in from noise (8 frames × 60 ms)
 *   flicker  at rest one or two characters blink into a sign every 140 ms
 *   burst    every 1.6 to 3.2 s a fixed list of frames plays, like a looping GIF:
 *            slice (bands slip sideways with teal and coral ghosts) · invert · ascii (~!@#$%^) · slice back
 * The frames and signs are the AG_> brand mark's own (glitchClock.ts). Reduced motion, a hidden tab or
 * the plate off screen: the finished art, still. The art is decorative; real text says "no matches".
 */

export const SIGNS = '~!@#$%^'
export const BURST: { phase: Phase; ms: number }[] = [
  { phase: 'slice', ms: 70 },
  { phase: 'invert', ms: 50 },
  { phase: 'ascii', ms: 70 },
  { phase: 'ascii', ms: 70 },
  { phase: 'ascii', ms: 70 },
  { phase: 'slice-back', ms: 70 },
  { phase: 'ascii', ms: 60 },
  { phase: 'slice', ms: 60 },
]
export type Phase = 'rest' | 'decode' | 'slice' | 'slice-back' | 'invert' | 'ascii'
export const TIMING = { decodeFrames: 8, decodeMs: 60, flickerMs: 140, restMinMs: 1600, restSpreadMs: 1600, asciiShare: 0.18 }

function rng(seed: number) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const sign = (r: () => number) => SIGNS.charAt(Math.floor(r() * SIGNS.length))
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v))

/**
 * The art: a framed field of slashes that converge on a cleared plate holding the labels.
 * ASCII only, so every column lines up.
 */
export function art(cols: number, rows: number, labels: readonly string[]): string[] {
  cols = Math.max(20, Math.floor(cols))
  rows = Math.max(7, Math.floor(rows))
  const g = Array.from({ length: rows }, () => Array.from({ length: cols }, () => ' '))
  for (let x = 0; x < cols; x++) {
    g[0][x] = '-'
    g[rows - 1][x] = '-'
  }
  for (let y = 0; y < rows; y++) {
    g[y][0] = '|'
    g[y][cols - 1] = '|'
  }
  g[0][0] = g[0][cols - 1] = g[rows - 1][0] = g[rows - 1][cols - 1] = '+'
  // a scan of dots: the empty shelf
  for (let y = 2; y < rows - 2; y += 2) for (let x = 3; x < cols - 3; x += 4) g[y][x] = '.'
  const innerW = cols - 2
  const innerH = rows - 2
  for (let y = 0; y < innerH; y++) {
    const t = innerH === 1 ? 0.5 : y / (innerH - 1)
    const xl = 1 + Math.round(t * (innerW - 1))
    const xr = cols - 2 - Math.round(t * (innerW - 1))
    g[y + 1][xl] = '\\'
    g[y + 1][xr] = xl === xr ? 'X' : '/'
  }
  const list = labels.filter(Boolean).slice(0, 3)
  if (list.length) {
    const width = Math.max(...list.map((l) => l.length))
    const plate = Math.min(innerW - 2, width + 6)
    const top = Math.floor((rows - list.length) / 2)
    const left = Math.floor((cols - plate) / 2)
    list.forEach((label, i) => {
      const row = g[top + i]
      if (!row) return
      for (let x = left; x < left + plate; x++) row[x] = ' '
      const text = label.slice(0, plate)
      const start = Math.floor((cols - text.length) / 2)
      for (let x = 0; x < text.length; x++) row[start + x] = text.charAt(x)
    })
  }
  return g.map((r) => r.join(''))
}

function shift(line: string, dx: number) {
  if (!dx) return line
  return dx > 0 ? ' '.repeat(dx) + line.slice(0, line.length - dx) : line.slice(-dx) + ' '.repeat(-dx)
}

function scramble(lines: string[], share: number, seed: number) {
  const r = rng(seed)
  return lines.map((line) => Array.from(line, (ch) => (ch !== ' ' && r() < share ? sign(r) : ch)).join(''))
}

function bands(rows: number, seed: number) {
  const r = rng(seed)
  const count = 2 + Math.floor(r() * 2)
  return Array.from({ length: count }, () => {
    const h = 1 + Math.floor(r() * 3)
    const start = Math.floor(r() * Math.max(1, rows - h))
    const dx = (1 + Math.floor(r() * 3)) * (r() < 0.5 ? -1 : 1)
    return { start, end: Math.min(rows, start + h), dx }
  })
}

/** One still frame, for the design sheet. */
export function still(lines: string[], phase: Phase, seed = 1): { base: string[]; ghost: string[] | null } {
  if (phase === 'ascii') return { base: scramble(lines, TIMING.asciiShare, seed), ghost: null }
  if (phase === 'slice' || phase === 'slice-back') {
    const dir = phase === 'slice-back' ? -1 : 1
    const base = lines.slice()
    const ghost = lines.map(() => '')
    for (const b of bands(lines.length, seed))
      for (let y = b.start; y < b.end; y++) {
        base[y] = shift(lines[y], b.dx * dir)
        ghost[y] = base[y]
      }
    return { base, ghost }
  }
  return { base: lines.slice(), ghost: null }
}

const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

/** Mounts the animated art into `host` (its content is replaced). Returns a function that stops it. */
export function mount(host: HTMLElement, labels: readonly string[], opts: { still?: boolean; aspect?: number } = {}) {
  const doc = host.ownerDocument
  const box = doc.createElement('div')
  box.className = 'ascii'
  box.setAttribute('aria-hidden', 'true')
  box.dataset.phase = 'rest'
  const layer = (cls: string) => {
    const pre = doc.createElement('pre')
    pre.className = 'ascii__layer ' + cls
    box.appendChild(pre)
    return pre
  }
  const base = layer('ascii__base')
  const ghostA = layer('ascii__ghost ascii__ghost--a')
  const ghostB = layer('ascii__ghost ascii__ghost--b')
  host.replaceChildren(box)

  let lines: string[] = []
  let cols = 0
  let timer = 0
  let tick = 0
  let lastSlice = 1
  let visible = true
  let alive = true

  const quiet = () => !alive || !visible || doc.hidden || reduced() || !!opts.still
  const stop = () => {
    if (timer) clearTimeout(timer)
    timer = 0
  }
  const later = (fn: () => void, ms: number) => {
    stop()
    timer = window.setTimeout(() => {
      timer = 0
      fn()
    }, ms)
  }
  const paint = (frame: { base: string[]; ghost: string[] | null }, phase: Phase) => {
    box.dataset.phase = phase
    base.textContent = frame.base.join('\n')
    const g = frame.ghost ? frame.ghost.join('\n') : ''
    ghostA.textContent = g
    ghostB.textContent = g
  }
  const rest = () => paint({ base: lines, ghost: null }, 'rest')

  function layout() {
    const probe = doc.createElement('span')
    probe.textContent = 'M'.repeat(50)
    probe.style.cssText = 'position:absolute;visibility:hidden;white-space:pre'
    base.appendChild(probe)
    const cw = probe.getBoundingClientRect().width / 50 || 7.2
    probe.remove()
    const lh = parseFloat(getComputedStyle(base).lineHeight) || 15
    const c = clamp(Math.floor((host.clientWidth || 320) / cw), 24, 160)
    if (c === cols && lines.length) return false
    cols = c
    const rows = clamp(Math.round(((opts.aspect ?? 0.3) * cols * cw) / lh), 7, 13)
    lines = art(cols, rows, labels)
    return true
  }

  function decode(k: number, reveal: number[][]): void {
    if (quiet()) return rest()
    if (k >= TIMING.decodeFrames) return burst(0)
    const r = rng(++tick * 31 + k)
    const frame = lines.map((line, y) =>
      Array.from(line, (ch, x) => {
        const at = reveal[y]?.[x]
        return ch === ' ' || at == null || at <= k ? ch : sign(r)
      }).join(''),
    )
    paint({ base: frame, ghost: null }, 'decode')
    later(() => decode(k + 1, reveal), TIMING.decodeMs)
  }

  function burst(i: number): void {
    if (quiet()) return rest()
    const step = BURST[i]
    if (!step) {
      rest()
      return flicker(Date.now() + TIMING.restMinMs + Math.random() * TIMING.restSpreadMs)
    }
    tick++
    const seed = step.phase === 'slice-back' ? lastSlice : tick * 7919
    if (step.phase === 'slice') lastSlice = seed
    paint(still(lines, step.phase, seed), step.phase)
    later(() => burst(i + 1), step.ms)
  }

  function flicker(until: number): void {
    if (quiet()) return rest()
    if (Date.now() >= until) return burst(0)
    const r = rng(++tick * 104729)
    const frame = lines.slice()
    for (let j = 0, n = 1 + Math.floor(r() * 2); j < n; j++) {
      const y = Math.floor(r() * frame.length)
      const x = Math.floor(r() * frame[y].length)
      if (frame[y].charAt(x) !== ' ') frame[y] = frame[y].slice(0, x) + sign(r) + frame[y].slice(x + 1)
    }
    paint({ base: frame, ghost: null }, 'rest')
    later(() => flicker(until), TIMING.flickerMs)
  }

  function replay() {
    stop()
    if (quiet()) return rest()
    const r = rng(Date.now() & 0xffff)
    decode(
      0,
      lines.map((line) => Array.from(line, () => Math.floor(r() * TIMING.decodeFrames))),
    )
  }

  function resume() {
    if (!alive || timer) return
    if (quiet()) return rest()
    flicker(Date.now() + 400)
  }

  layout()
  rest()
  const ro = new ResizeObserver(() => {
    if (layout()) rest()
  })
  ro.observe(host)
  const io = new IntersectionObserver((entries) => {
    visible = entries[entries.length - 1].isIntersecting
    if (visible) resume()
    else stop()
  })
  io.observe(host)
  const onVisibility = () => (doc.hidden ? stop() : resume())
  doc.addEventListener('visibilitychange', onVisibility)
  replay()

  return () => {
    alive = false
    stop()
    ro.disconnect()
    io.disconnect()
    doc.removeEventListener('visibilitychange', onVisibility)
  }
}
