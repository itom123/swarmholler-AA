const TALL = 36
const [FINEST, COARSEST] = [11, 27]
const ABOVE = 0.72
const [BLACK, SHEEN] = [0.004, 0.008]
const DUSK = { down: 0.17, up: 0.23 }
const DAWN = 0.12
export const PICTURE = 0.84
const [PEEK, FLAME, REACH] = [0.34, 7.4 * PICTURE, 1.66 * PICTURE]

export function near(width, height) {
  const cm = Math.min(COARSEST, Math.max(FINEST, Math.min(width, height) / TALL))
  return { cm, half: { x: width / cm / 2, y: height / cm / 2 } }
}

export function standOf({ cone, foot }, side, { cm, half, left = 0, right = 0, top = 0 }) {
  if (cone) return { x: side * 5, y: half.y * ABOVE }
  const zone = (side > 0 ? right : left) / cm
  const inside = Math.max(-PEEK * foot, Math.min(zone / 2, zone - REACH * foot))
  return { x: side * (half.x - inside), y: half.y - top / cm - FLAME }
}

export function groundOf(paint, { gain, lamp }) {
  const isBlack = Math.max(...paint) < BLACK
  return paint.map((value) => (isBlack ? SHEEN * lamp : value) / gain)
}

export const shareOf = ({ active, daylight, gloom }) => Math.min(1, Math.max(gloom, (1 - daylight) / DAWN, ...active.map(({ there }) => there)))

export const toneOn = (light, paint, was) => (light * paint < (was === 'dark' ? DUSK.up : DUSK.down) ? 'dark' : 'light')
