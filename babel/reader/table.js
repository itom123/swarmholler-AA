const TALL = 36
const [FINEST, COARSEST] = [11, 27]
const ABOVE = 0.72
const [BLACK, SHEEN] = [0.004, 0.008]
const DUSK = { down: 0.17, up: 0.23 }
const DAWN = 0.12
const [OUT, FLAME] = [0.45, 6.2]

export function near(width, height) {
  const cm = Math.min(COARSEST, Math.max(FINEST, Math.min(width, height) / TALL))
  return { cm, half: { x: width / cm / 2, y: height / cm / 2 } }
}

export function standOf({ cone, foot }, side, { half }) {
  return cone ? { x: side * 5, y: half.y * ABOVE } : { x: side * (half.x + OUT * foot), y: half.y - FLAME }
}

export function groundOf(paint, { gain, lamp }) {
  const isBlack = Math.max(...paint) < BLACK
  return paint.map((value) => (isBlack ? SHEEN * lamp : value) / gain)
}

export const shareOf = ({ active, daylight, gloom }) => Math.min(1, Math.max(gloom, (1 - daylight) / DAWN, ...active.map(({ there }) => there)))

export const toneOn = (light, paint, was) => (light * paint < (was === 'dark' ? DUSK.up : DUSK.down) ? 'dark' : 'light')
