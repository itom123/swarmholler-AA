const FINEST = 0.004
const THICK = 0.045

const clamp = (x, low, high) => Math.min(high, Math.max(low, x))

export function leavesOnTheLeft({ s, flights, d }) {
  const each = d.tp / d.leaves
  const parts = Math.ceil(each / FINEST)
  const share = (t) => (each > THICK ? clamp(t, 0, 1) : Math.round(parts * clamp(t, 0, 1)) / parts)
  return clamp(flights.reduce((sum, { dir, t }) => sum + share(t) - (dir > 0 ? 0 : 1), s), 0, d.leaves)
}

export function connect({ reader }) {
  reader.leftCount = () => leavesOnTheLeft(reader)
}
