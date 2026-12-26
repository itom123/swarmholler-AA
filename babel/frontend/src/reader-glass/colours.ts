const TOKENS = { track: 'var(--rail)', accent: 'var(--blue)', knob: 'var(--white, #fff)', veil: 'rgb(var(--veil, 255 255 255))', edge: 'var(--fill2)' }
const KNOB_EDGE = '#e9ebef'

type Colours = Record<'track' | 'accent' | 'edge' | 'knob' | 'knobEdge', string> & { shaded(color: string): string; lit(color: string): string }

let known: Colours | null = null
let probe: CanvasRenderingContext2D | null = null

const hex = (color: number[]) => `#${color.slice(0, 3).map((value) => Math.round(value).toString(16).padStart(2, '0')).join('')}`
const written = ([r, g, b, alpha]: number[]) => (alpha === 1 ? hex([r!, g!, b!]) : `rgba(${[r!, g!, b!].map(Math.round)}, ${alpha})`)

function channelsOf(color: string): number[] {
  if (!probe) {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 1
    probe = canvas.getContext('2d', { willReadFrequently: true })!
  }
  probe.fillStyle = '#000'
  probe.fillStyle = color
  const plain = probe.fillStyle
  if (plain.startsWith('#')) return [...[1, 3, 5].map((at) => Number.parseInt(plain.slice(at, at + 2), 16)), 1]
  if (plain.startsWith('rgb')) return plain.match(/[\d.]+/g)!.map(Number)
  probe.clearRect(0, 0, 1, 1)
  probe.fillRect(0, 0, 1, 1)
  const [r, g, b, alpha] = probe.getImageData(0, 0, 1, 1).data
  return [r, g, b, alpha / 255]
}

const under = (light: number[], color: string) => written(channelsOf(color).map((value, k) => (k < 3 ? (value * light[k]!) / 255 : value)))

function read(token: string): number[] {
  const library = document.getElementById('library')!
  library.style.color = token
  const { color } = getComputedStyle(library)
  library.style.color = ''
  return channelsOf(color)
}

export function colours(): Colours {
  if (known) return known
  const [white, veil] = [read(TOKENS.knob), read(TOKENS.veil)]
  return known = { track: hex(read(TOKENS.track)), accent: hex(read(TOKENS.accent)), edge: written(read(TOKENS.edge)), knob: hex(white), knobEdge: under(white, KNOB_EDGE), shaded: (color) => under(veil, color), lit: (color) => under(white, color) }
}

export const forgetColours = () => { known = null }
