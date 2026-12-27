import { inkSettings, MARKER_COLORS, RANGES, TOOL_KIND } from '../js/ink.js'
import { LONG as FILM } from './film.js'

const LONG = 54
const PAST = 90
const ROUND = 4.5
const TILT = -45
const RUBBER = '#f3959a'
const RISE = Math.tan((27 * Math.PI) / 180)
const FELT = 8
const SPAN = [5, 11]
const HELD = { pen: 0.78, pencil: 0.78, eraser: 0.78, felt: [0.88, 1.12] }
const SIGN = 40.5
const PLAIN = 3
const SHADOW = '<filter id="shadow" x="-1" y="-.3" width="3" height="1.6"><feDropShadow dx="-.7" dy=".9" stdDeviation="1.2" flood-color="#14141c" flood-opacity=".5"/></filter>'
const BANDS = { pen: [1.2, 6.5], pencil: [1, 5], marker: [2.5, 8] }
const BOX = { left: -12, top: -2, width: 24, height: 72 }

const WHITE = [[0, '#c9c9cd'], [0.1, '#dcdcdf'], [0.34, '#f6f6f7'], [0.6, '#fff'], [0.84, '#f3f3f5'], [1, '#d9d9dd']]
const FACETS = [[0, '#cdcdd1'], [0.3, '#dadade'], [0.3, '#f4f4f6'], [0.62, '#fff'], [0.8, '#fafafb'], [0.8, '#e9e9ec'], [1, '#dedee2']]
const TINT = [[0, '#000', 0.2], [0.3, '#000', 0.03], [0.55, '#fff', 0.14], [0.8, '#fff', 0.04], [1, '#000', 0.1]]

const [TAPER, SHOULDER, BAND] = [5.8, 15.8, 17.9]
const SHAPES = {
  pen: { half: 7, at: 0.7, tip: 'M-2.3 6C-1.8 3.3-1.2 1.5-.75.6Q0-.5.75.6C1.2 1.5 1.8 3.3 2.3 6Z', side: ['M-2.3 6H2.3C3.9 13.4 7 20.6 7 28.6', 'V28.6C-7 20.6-3.9 13.4-2.3 6Z'], band: 31 },
  pencil: { half: 5.8, at: 0.6, tip: 'M-2 8.6L-.6.6Q0-.5.6.6L2 8.6Z', side: ['M-2 8.6H2L5.8 28', 'V28L-2 8.6Z'], band: 31 },
  eraser: { half: 7, at: 4, tip: 'M-7 13.4V4.4Q-7 0-2.6 0H2.6Q7 0 7 4.4V13.4Z', side: ['M-7 13.4H7V24', 'V13.4Z'], seam: 25.4 },
}

function felt(shape, wide = FELT) {
  const [half, neck] = [wide / 2, wide / 2 + 0.4]
  const low = shape === 'round' ? half : RISE * wide
  const foot = low + 4.5
  const end = shape === 'round' ? `V${low}A${half} ${half} 0 0 1 ${half} ${low}` : `V${low + 0.5}Q${-half} ${low} ${0.45 - half} ${low - 0.23}L${half - 0.55} .3Q${half} 0 ${half} .6`
  return {
    half: 7,
    at: low / (shape === 'round' ? 1 : 2),
    tip: `M${-half} ${foot}${end}V${foot}Z`,
    side: [`M${-neck} ${foot}H${neck}V${foot + TAPER}C${neck} ${foot + 10} 7 ${foot + 11} 7 ${foot + SHOULDER}`, `V${foot + SHOULDER}C-7 ${foot + 11} ${-neck} ${foot + 10} ${-neck} ${foot + TAPER}V${foot}Z`],
    band: foot + BAND,
  }
}

const formOf = (shape, wide) => SHAPES[shape] ?? felt(shape, wide)
const between = ([least, most], value) => Math.min(most, Math.max(least, value))

const across = (id, half, stops) => `<linearGradient id="${id}" gradientUnits="userSpaceOnUse" x1="${-half}" x2="${half}">${stops.map(([at, colour, alpha = 1]) => `<stop offset="${at}" stop-color="${colour}" stop-opacity="${alpha}"/>`).join('')}</linearGradient>`
const picture = (width, height, box, inside) => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="${box.join(' ')}">${inside}</svg>`)}")`
export const square = (size, from, inside) => picture(size, size, [from, from, size, size], inside)

function bandOf(kind, size) {
  const [[least, most], [thin, thick]] = [RANGES[kind].size, BANDS[kind]]
  return +(thin + ((thick - thin) * (size - least)) / (most - least)).toFixed(2)
}

export function lookOf(tool, settings = inkSettings) {
  if (tool === FILM) return { shape: 'film', ink: settings.markerColor(tool).ui, others: MARKER_COLORS.map(({ ui }) => ui).filter((ui) => ui !== settings.markerColor(tool).ui).slice(0, 2) }
  const kind = TOOL_KIND[tool]
  if (!kind) return { shape: 'eraser', ink: RUBBER }
  const { size, tip, opacity } = settings.get(tool)
  const band = bandOf(kind, size)
  if (kind === 'pen') return { shape: 'pen', ink: `rgb(${settings.penColor().rgb})`, band }
  if (kind === 'pencil') return { shape: 'pencil', ink: `rgb(${settings.pencilColor().rgb ?? settings.pencilGrade().rgb})`, band, sign: settings.pencilGrade().id }
  return { shape: tip === 'round' ? 'round' : 'chisel', ink: settings.markerColor(tool).ui, band, sign: Math.round((100 * opacity) / RANGES.marker.opacity[1]) }
}

function drawn({ ink, band, sign, shape }, { half, tip, side: [up, down], band: from, seam }, isWhole) {
  const foot = isWhole ? `V${LONG - ROUND}a${ROUND} ${ROUND} 0 0 1${-ROUND} ${ROUND}H${ROUND - half}a${ROUND} ${ROUND} 0 0 1${-ROUND}${-ROUND}` : `V${PAST}H${-half}`
  const body = `${up}${foot}${down}`
  const inked = `<path d="${tip}"/>${band ? `<path d="M${-half} ${from}H${half}v${band}H${-half}Z"/>` : ''}`
  const all = [
    `<path fill="url(#white)" d="${body}"/>`,
    seam ? `<path stroke="#000" stroke-opacity=".12" stroke-width=".6" d="M${-half} ${seam}H${half}"/>` : '',
    `<g fill="${ink}">${inked}</g><g fill="url(#tint)">${inked}</g>`,
    sign && !isWhole ? `<text y="${SIGN}" text-anchor="middle" font-family="system-ui, sans-serif" font-size="5.6" font-weight="600" fill="#6e6e76">${sign}</text>` : '',
  ].join('')
  const defs = `${across('white', half, shape === 'pencil' ? FACETS : WHITE)}${across('tint', half, TINT)}`
  if (!isWhole) return `<defs>${defs}</defs>${all}`
  const rim = `<path d="${body}"/><path d="${tip}"/>`
  return `<defs>${defs}${SHADOW}</defs><g filter="url(#shadow)"><g fill="none" stroke="#fff" stroke-width="2.4" stroke-linejoin="round">${rim}</g></g><g fill="none" stroke="#24242c" stroke-opacity=".3" stroke-width=".9" stroke-linejoin="round">${rim}</g>${all}`
}

function pad({ ink, others: [one, other] }) {
  const film = (x, y, colour, wide = 4.6) => `<path fill="${colour}" d="M${x} ${y}h${wide}V${PAST}h${-wide}Z"/><path fill="url(#sheen)" d="M${x} ${y}h${wide}V${PAST}h${-wide}Z"/>`
  const card = `M-8.6 17.5a2.6 2.6 0 0 1 2.6-2.6H6a2.6 2.6 0 0 1 2.6 2.6V${PAST}H-8.6Z`
  const sheen = '<linearGradient id="sheen" x2="1"><stop stop-color="#fff" stop-opacity=".34"/><stop offset=".45" stop-color="#fff" stop-opacity=".06"/><stop offset="1" stop-color="#000" stop-opacity=".14"/></linearGradient>'
  return `<defs>${across('white', 8.6, WHITE)}${sheen}</defs><path fill="url(#white)" d="${card}"/>${film(-7.4, 9, one)}${film(2.8, 9, other)}${film(-2.3, 1, ink)}`
}

export const standing = (look) => picture(BOX.width, BOX.height, Object.values(BOX), look.shape === 'film' ? pad(look) : drawn(look, formOf(look.shape), false))

export function inHand(look, edge) {
  const slope = look.shape === 'chisel' ? Math.hypot(1, RISE) : 1
  const scale = HELD[look.shape] ?? between(HELD.felt, edge / slope / SPAN[1])
  const wide = between(SPAN, edge / slope / scale)
  const form = formOf(look.shape, wide)
  return {
    reach: Math.SQRT1_2 * scale * (LONG - form.at + form.half) + 3,
    draw: `<g transform="rotate(${TILT}) scale(${+scale.toFixed(3)}) translate(0 ${-form.at})">${drawn(look, form, true)}</g>`,
    covers: look.shape in HELD ? PLAIN : wide * slope * scale + 0.5,
  }
}

export function standInTheTray({ ui }) {
  const mini = document.getElementById('tray-mini')
  const places = new Map([...ui.tools, mini].map((button) => {
    const place = document.createElement('i')
    place.className = 'tool'
    button.replaceChildren(place)
    return [button, place]
  }))
  const show = (button, tool) => { places.get(button).style.setProperty('--look', standing(lookOf(tool))) }

  ui.syncMini = () => {
    const { tool } = document.body.dataset
    if (tool) show(mini, tool)
  }
  ui.inkTools = () => {
    for (const button of ui.tools) {
      const { tool } = button.dataset
      const name = ui.inkName(tool)
      button.setAttribute('aria-label', name)
      button.title = `${name}: hold for its settings`
      show(button, tool)
    }
    ui.syncMini()
  }
  ui.inkTools()
}
