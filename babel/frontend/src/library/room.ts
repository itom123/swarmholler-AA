export type Theme = 'light' | 'dark'
export type Room = { tone: Theme; light: number[]; lit: number; shines: boolean; tint: string; turned: number }
type Walls = [wall: string, ink: string, ground?: string, groundInk?: string]
type Kept = Room & { walls: Walls; theme: Theme | null }

const COLUMNS = 96
const ROWS = 4
const SVG = 'http://www.w3.org/2000/svg'
const FACE = 0.72
const EMBER = 0.05
const COVER = 0.6

type Glow = { gain: number[]; lift: number[] }

let sky: HTMLCanvasElement | null = null
let lamp: SVGSVGElement | null = null
let glow: Glow = { gain: [1, 1, 1], lift: [0, 0, 0] }
let before = glow

function skyCanvas() {
  if (sky) return sky
  sky = Object.assign(document.createElement('canvas'), { width: COLUMNS, height: 1 })
  Object.assign(sky.getContext('2d') ?? {}, { imageSmoothingQuality: 'high' })
  return sky
}

function lampFilter() {
  if (lamp) return lamp
  lamp = document.createElementNS(SVG, 'svg')
  lamp.innerHTML = '<filter id="lamplight" color-interpolation-filters="sRGB"><feColorMatrix type="matrix"/></filter>'
  return lamp
}

function tellGlass() {
  for (const host of document.querySelectorAll('[data-room] [data-glass-host]')) host.dispatchEvent(new Event('glass-measure'))
}

export function paintWall(...[wall, ink, ground = wall, groundInk = ink]: Walls) {
  const { style } = document.documentElement
  for (const [name, color] of Object.entries({ wall, 'wall-ink': ink, ground, 'ground-ink': groundInk })) style.setProperty(`--${name}`, color)
  tellGlass()
}

const mixed = (from: number[], to: number[], share: number) => from.map((value, k) => value + (to[k]! - value) * share)

const glowIn = ({ tone, light, lit }: Room): Glow =>
  tone === 'light'
    ? { gain: light.map((value) => 1 - FACE * (1 - value)), lift: [0, 0, 0] }
    : { gain: [1, 1, 1], lift: light.map((value) => value * lit * EMBER) }

function shine({ gain, lift }: Glow) {
  const rows = gain.map((value, k) => [...[0, 1, 2].map((j) => (j === k ? value.toFixed(3) : 0)), 0, lift[k]!.toFixed(4)].join(' '))
  lampFilter().querySelector('feColorMatrix')!.setAttribute('values', `${rows.join(' ')} 0 0 0 1 0`)
}

export function lightRoom(room: Room) {
  const { tone, light, lit, shines, tint, turned } = room
  const root = document.documentElement
  light.forEach((value, k) => root.style.setProperty(`--room-${'rgb'[k]}`, value.toFixed(3)))
  root.style.setProperty('--room-lit', lit.toFixed(2))
  root.style.setProperty('--room-tint', tint)
  root.toggleAttribute('data-lit', shines || lit > 0.01 || turned < 1)
  root.toggleAttribute('data-turning', turned < 1)
  if (turned === 0) {
    const cover = tone === 'dark' ? COVER : -COVER
    before = { gain: glow.gain, lift: glow.lift.map((value, k) => value + cover * glow.gain[k]!) }
  } else {
    const next = glowIn(room)
    glow = turned < 1 ? { gain: mixed(before.gain, next.gain, turned), lift: mixed(before.lift, next.lift, turned) } : next
    shine(glow)
  }
  tellGlass()
}

export function recallRoom(account: number, theme: Theme): Theme | null {
  let kept: Kept | null = null
  try { kept = JSON.parse(localStorage.getItem(`library.room@${account}`) ?? 'null') } catch { }
  if (!kept?.walls || (kept.theme ?? theme) !== theme) return null
  paintWall(...kept.walls)
  lightRoom(kept)
  return kept.tone
}

export function drawSky(picture: HTMLCanvasElement) {
  skyCanvas().getContext('2d')?.drawImage(picture, 0, 0, picture.width, ROWS, 0, 0, COLUMNS, 1)
  tellGlass()
}

export const hangSky = (above: HTMLElement | null) => { above?.append(skyCanvas(), lampFilter()) }
