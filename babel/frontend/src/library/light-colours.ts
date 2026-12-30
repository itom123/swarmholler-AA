const DAY: readonly [number, string][] = [[7, '#f3a77c'], [9.9, '#f5c98a'], [13, '#f0cf6e'], [16.1, '#f2b95c'], [18.4, '#ff9c55'], [20, '#b8567a']]

const COOL = { from: 5600, to: 7500, one: '#e9c98c', other: '#7fa8e6' }

export function glowOf(kelvin: number): string {
  if (kelvin >= COOL.from) return between(COOL.one, COOL.other, (kelvin - COOL.from) / (COOL.to - COOL.from))
  const t = kelvin / 100
  const red = t <= 66 ? 255 : 329.7 * (t - 60) ** -0.1332
  const green = t <= 66 ? 99.47 * Math.log(t) - 161.12 : 288.12 * (t - 60) ** -0.0755
  const blue = t >= 66 ? 255 : t <= 19 ? 0 : 138.52 * Math.log(t - 10) - 305.04
  return `rgb(${[red, green, blue].map((value) => Math.round(Math.min(255, Math.max(0, value)))).join(' ')})`
}

function between(one: string, other: string, share: number): string {
  const end = partsOf(other)
  return `rgb(${partsOf(one).map((value, k) => Math.round(value + (end[k]! - value) * share)).join(' ')})`
}

const partsOf = (hex: string) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16))

export function skyAt(hour: number): string {
  const next = Math.max(1, DAY.findIndex(([time]) => time >= hour))
  const [[from, one], [to, other]] = [DAY[next - 1]!, DAY[next]!]
  const share = Math.min(1, Math.max(0, (hour - from) / (to - from)))
  return between(one, other, share)
}

export const clockOf = (hour: number): string => `${Math.floor(hour)}:${String(Math.floor((hour % 1) * 60)).padStart(2, '0')}`
export const minutesOf = (seconds: number): string => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`
