const GREY = [178, 178, 184, 0.62]
const LIGHT = { yellow: [255, 240, 130, 0.8], green: [176, 238, 142, 0.62], pink: [255, 150, 200, 0.48], blue: [150, 208, 255, 0.55], orange: [255, 195, 140, 0.7], grey: GREY, black: GREY }
export const COVERS = { film: 0.75, marker: 0.6 }
const NO_HUE = 24

export const rgb = (hex) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16))

export function lightOf(colour, covers = COVERS.film) {
  if (colour[0] !== '#') return LIGHT[colour] ?? LIGHT.yellow
  const own = rgb(colour)
  if (colour.length === 9) return [...own, parseInt(colour.slice(7), 16) / 255]
  return Math.max(...own) - Math.min(...own) < NO_HUE ? GREY : [...own, covers]
}
