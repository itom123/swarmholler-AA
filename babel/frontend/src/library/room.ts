export type Theme = 'light' | 'dark'
export type Lamp = 'candle' | 'oil' | 'desk' | 'fire' | 'sun' | 'rain'
export type Wall = 'light' | 'dark' | 'color'
export type Glow = { side: number; kind: 'near' | 'far' | 'sun' | 'rain'; color: string }
export type Room = { tone: Theme; light: number[]; lit: number; shines: boolean; tint: string; turned: number; lamps?: Lamp[]; paint?: Wall; glow?: Glow | null }
type Walls = [wall: string, ink: string, ground?: string, groundInk?: string]
type Kept = Room & { walls: Walls; theme: Theme | null }

const SVG = 'http://www.w3.org/2000/svg'
const FACE = 0.72
const EMBER = 0.05
const COVER = 0.6

type Shade = { gain: number[]; lift: number[] }

let lamp: SVGSVGElement | null = null
let shade: Shade = { gain: [1, 1, 1], lift: [0, 0, 0] }
let before = shade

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

const shadeIn = ({ tone, light, lit }: Room): Shade =>
  tone === 'light'
    ? { gain: light.map((value) => 1 - FACE * (1 - value)), lift: [0, 0, 0] }
    : { gain: [1, 1, 1], lift: light.map((value) => value * lit * EMBER) }

function shine({ gain, lift }: Shade) {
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
    before = { gain: shade.gain, lift: shade.lift.map((value, k) => value + cover * shade.gain[k]!) }
  } else {
    const next = shadeIn(room)
    shade = turned < 1 ? { gain: mixed(before.gain, next.gain, turned), lift: mixed(before.lift, next.lift, turned) } : next
    shine(shade)
  }
  tellGlass()
}

export function clearRoom() {
  const root = document.documentElement
  for (const name of ['wall', 'wall-ink', 'ground', 'ground-ink', 'room-r', 'room-g', 'room-b', 'room-lit', 'room-tint']) root.style.removeProperty(`--${name}`)
  root.removeAttribute('data-lit')
}

export function recallRoom(account: number, theme: Theme): Room | null {
  let kept: Kept | null = null
  try { kept = JSON.parse(localStorage.getItem(`library.room@${account}`) ?? 'null') } catch { }
  if (!kept?.walls || (kept.theme ?? theme) !== theme) return null
  paintWall(...kept.walls)
  lightRoom(kept)
  return kept
}

export const hangLamp = (above: HTMLElement | null) => { above?.append(lampFilter()) }
