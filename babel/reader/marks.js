const OURS = new Map([
  ['rgba(255, 205, 92, 0.62)', 'rgba(255, 226, 60, 0.6)'],
  ['rgba(255, 148, 38, 0.86)', '#ffd400'],
  ['rgba(134, 178, 232, 0.55)', 'rgba(86, 156, 255, 0.52)'],
  ['rgba(34, 92, 176, 0.96)', '#0a6cff'],
])

export function markInOurs({ prototype } = CanvasRenderingContext2D) {
  const paint = Object.getOwnPropertyDescriptor(prototype, 'fillStyle')
  Object.defineProperty(prototype, 'fillStyle', { ...paint, set(value) { paint.set.call(this, OURS.get(value) ?? value) } })
}
