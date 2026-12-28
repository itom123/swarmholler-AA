import { inkSettings, MARKER_COLORS, RANGES, TOOL_KIND } from '../js/ink.js'
import { LONG as FILM } from './film.js'

const PAST = 90
const RUBBER = [226, 138, 146]
const SLATE = [70, 82, 104]
const FROST = [226, 232, 241]
const LACQUER = [82, 93, 115]
const WOOD = [226, 186, 138]
const RISE = Math.tan((27 * Math.PI) / 180)
const FELTS = [6, 10]
const CORES = [1.7, 3.8]
const BOX = { left: -12, top: -2, width: 24, height: 72 }
const HINT = 'folio.hint.ink'
const BOB_MS = 2300
const TRAY_MS = 4200

const rgb = (colour) => `rgb(${colour.map(Math.round)})`
const mixed = (colour, other, share) => colour.map((value, k) => value + (other[k] - value) * share)
const darker = (colour, share) => mixed(colour, [18, 16, 26], share)
const lighter = (colour, share) => mixed(colour, [255, 255, 255], share)
const read = (hex) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16))
const along = ([from, to], [least, most], value) => from + ((to - from) * (value - least)) / (most - least)

const picture = (width, height, box, inside) => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="${box.join(' ')}">${inside}</svg>`)}")`

export function lookOf(tool, settings = inkSettings) {
  if (tool === FILM) return { shape: 'film', ink: settings.markerColor(tool).ui, others: MARKER_COLORS.map(({ ui }) => ui).filter((ui) => ui !== settings.markerColor(tool).ui).slice(0, 2) }
  const kind = TOOL_KIND[tool]
  if (!kind) return { shape: 'eraser', ink: RUBBER }
  const { size, tip, opacity } = settings.get(tool)
  if (kind === 'pen') return { shape: 'pen', ink: settings.penColor().rgb, core: along(CORES, RANGES.pen.size, size) }
  if (kind === 'pencil') return { shape: 'pencil', ink: settings.pencilColor().rgb ?? settings.pencilGrade().rgb, paint: settings.pencilColor().rgb ?? LACQUER }
  return { shape: tip === 'round' ? 'round' : 'chisel', ink: read(settings.markerColor(tool).ui), felt: along(FELTS, RANGES.marker.size, size), strength: along([0.45, 0.85], RANGES.marker.opacity, opacity) }
}

const BLURS = [0.15, 0.3, 0.5, 0.8, 1.6]
const SOFT = BLURS.map((far, k) => `<filter id="b${k}" filterUnits="userSpaceOnUse" x="-20" y="-12" width="40" height="116"><feGaussianBlur stdDeviation="${far}"/></filter>`).join('')
const within = (id, path, inside) => `<clipPath id="${id}"><path d="${path}"/></clipPath><g clip-path="url(#${id})">${inside}</g>`
const rim = (path, colour, share, wide, soft = 2) => `<path d="${path}" fill="none" stroke="${rgb(colour)}" stroke-opacity="${share}" stroke-width="${wide}" filter="url(#b${soft})"/>`
const gleam = (path, share, wide = 0.9, soft = 1) => `<path d="${path}" fill="none" stroke="#fff" stroke-opacity="${share}" stroke-width="${wide}" stroke-linecap="round" filter="url(#b${soft})"/>`
const shade = (path, colour, share, soft = 3) => `<path d="${path}" fill="${rgb(colour)}" fill-opacity="${share}" filter="url(#b${soft})"/>`

const tube = (id, path, frost, ink = SLATE, tint = 0) => within(id, path, [
  `<path d="${path}" fill="${rgb(mixed(FROST, ink, tint))}" fill-opacity="${frost}"/>`,
  rim(path, mixed(SLATE, ink, tint), 0.85, 2.8),
].join(''))

function pen({ ink, core }) {
  const body = `M-1.7 5H1.7C2.7 11.5 6 17.4 6 24V${PAST}H-6V24C-6 17.4-2.7 11.5-1.7 5Z`
  const well = `M-.8 4.6H.8C1.1 10 ${core} 14 ${core} 21V${PAST}H${-core}V21C${-core} 14-1.1 10-.8 4.6Z`
  const nib = 'M-1.6 5.6C-1.35 3.3-.95 1.8-.6.7Q0-.4.6.7C.95 1.8 1.35 3.3 1.6 5.6Z'
  return [
    tube('tube', body, 0.6, lighter(ink, 0.25), 0.3),
    `<path d="${well}" fill="${rgb(ink)}"/>`,
    gleam(`M${-core * 0.4} 17V${PAST}`, 0.3, core * 0.5),
    gleam(`M-2 9.6C-2.6 13-4.1 18-4.2 24V${PAST}`, 0.72, 0.9),
    gleam(`M4.5 25V${PAST}`, 0.28, 0.7),
    `<path d="${nib}" fill="${rgb(ink)}"/>`,
    gleam('M-.45 2.4L-.85 4.7', 0.45, 0.5, 0),
    `<path d="M-6 26.4H6" stroke="${rgb(SLATE)}" stroke-opacity=".4" stroke-width=".7"/>`,
  ].join('')
}

function pencil({ ink, paint }) {
  const cone = 'M-1.75 6.4H1.75L5.5 23V28H-5.5V23Z'
  const barrel = `M-5.5 23.4Q-4.3 26-3 23.2Q0 27.2 3 23.2Q4.3 26 5.5 23.4V${PAST}H-5.5Z`
  const lead = 'M-1.9 7L-.55.8Q0-.3.55.8L1.9 7Q0 7.9-1.9 7Z'
  return [
    within('cone', cone, [
      `<path d="${cone}" fill="${rgb(WOOD)}"/>`,
      shade('M.7 4L2.4 30H8V4Z', darker(WOOD, 0.4), 0.5),
      gleam('M-1.1 9.6L-3 21', 0.55, 1.3, 2),
      rim(cone, darker(WOOD, 0.55), 0.6, 1.3, 1),
    ].join('')),
    within('barrel', barrel, [
      `<path d="${barrel}" fill="${rgb(paint)}"/>`,
      `<path d="M-6 20H-3V${PAST}H-6Z" fill="#fff" fill-opacity=".12"/>`,
      `<path d="M3 20H6V${PAST}H3Z" fill="#0b0b12" fill-opacity=".34"/>`,
      gleam(`M-1.5 26.6V${PAST}`, 0.45, 1),
      rim(barrel, darker(paint, 0.7), 0.6, 1, 1),
    ].join('')),
    `<path d="${lead}" fill="${rgb(ink)}"/>`,
    gleam('M-.5 3L-1.05 6.1', 0.45, 0.5, 0),
  ].join('')
}

function highlighter({ shape, ink, felt, strength }) {
  const half = felt / 2
  const low = shape === 'round' ? half : RISE * felt
  const foot = low + 4.2
  const end = shape === 'round' ? `V${low}A${half} ${half} 0 0 1 ${half} ${low}` : `V${low + 0.5}Q${-half} ${low} ${0.45 - half} ${low - 0.23}L${half - 0.55} .3Q${half} 0 ${half} .6`
  const tip = `M${-half} ${foot}${end}V${foot}Z`
  const neck = Math.min(6.3, half + 0.5)
  const body = `M${-neck} ${foot - 0.4}H${neck}V${foot + 4.4}C${neck} ${foot + 8.2} 6.6 ${foot + 9} 6.6 ${foot + 13.4}V${PAST}H-6.6V${foot + 13.4}C-6.6 ${foot + 9} ${-neck} ${foot + 8.2} ${-neck} ${foot + 4.4}Z`
  const wick = `M-3.2 ${PAST}V${foot + 13.4}a2.4 2.4 0 0 1 2.4-2.4H.8a2.4 2.4 0 0 1 2.4 2.4V${PAST}Z`
  return [
    within('body', body, [
      `<path d="${body}" fill="${rgb(lighter(ink, 0.42))}" fill-opacity=".5"/>`,
      shade(wick, ink, strength, 1),
      rim(body, darker(ink, 0.42), 0.85, 2.6),
      gleam(`M-4.8 ${foot + 13.4}V${PAST}`, 0.85, 1),
      gleam(`M4.9 ${foot + 14}V${PAST}`, 0.36, 0.7),
    ].join('')),
    within('tip', tip, [
      `<path d="${tip}" fill="${rgb(ink)}"/>`,
      shade(`M${half * 0.3} -2H${half + 2}V${foot + 2}H${half * 0.3}Z`, darker(ink, 0.45), 0.3),
      rim(tip, darker(ink, 0.45), 0.5, 1, 1),
    ].join('')),
    `<path d="M${-neck} ${foot}H${neck}" stroke="${rgb(darker(ink, 0.6))}" stroke-opacity=".45" stroke-width=".7"/>`,
  ].join('')
}

function eraser({ ink }) {
  const rubber = 'M-6.6 15V3.4C-6.6 1.4-5.6.7-4 .5L3.4 0C5.6-.1 6.6 1 6.6 3V15Z'
  const sleeve = `M-7.2 13.2H7.2V${PAST}H-7.2Z`
  return [
    within('rubber', rubber, [
      `<path d="${rubber}" fill="${rgb(ink)}"/>`,
      shade('M2.4 -2H9V17H2.4Z', darker(ink, 0.45), 0.34),
      shade('M-9 11.6H9V16H-9Z', darker(ink, 0.6), 0.3),
      gleam('M-4 3.6V11', 0.5, 2, 3),
      rim(rubber, darker(ink, 0.45), 0.5, 1.4, 1),
    ].join('')),
    within('sleeve', sleeve, [
      `<path d="${sleeve}" fill="${rgb(LACQUER)}"/>`,
      shade(`M-9 10H-4.6V${PAST}H-9Z`, [255, 255, 255], 0.12),
      shade(`M3 10H9V${PAST}H3Z`, [11, 11, 18], 0.36),
      gleam(`M-4.2 14.6V${PAST}`, 0.42, 1),
      rim(sleeve, darker(LACQUER, 0.7), 0.6, 1, 1),
    ].join('')),
  ].join('')
}

const MADE = { pen, pencil, chisel: highlighter, round: highlighter, eraser }

function pad({ ink, others: [one, other] }) {
  const film = (id, x, y, hex, wide = 4.8) => {
    const colour = read(hex)
    const strip = `M${x} ${y}h${wide}V${PAST}h${-wide}Z`
    return within(id, strip, `<path d="${strip}" fill="${hex}" fill-opacity=".8"/>${gleam(`M${x + 1.2} ${y + 1.6}V${PAST}`, 0.5, 0.8)}${rim(strip, darker(colour, 0.45), 0.6, 1, 1)}`)
  }
  const card = `M-8.6 19.6a2.6 2.6 0 0 1 2.6-2.6H6a2.6 2.6 0 0 1 2.6 2.6V${PAST}H-8.6Z`
  return `${film('one', -7.3, 9, one)}${film('other', 2.5, 9, other)}${film('ink', -2.4, 1, ink)}${tube('card', card, 0.4)}${gleam(`M-7.1 20.6V${PAST}`, 0.8, 0.9)}`
}

export const standing = (look) => picture(BOX.width, BOX.height, Object.values(BOX), `<defs>${SOFT}</defs>${look.shape === 'film' ? pad(look) : MADE[look.shape](look)}`)

function bobOnce(button) {
  try {
    if (!button || localStorage.getItem(HINT)) return
    localStorage.setItem(HINT, '1')
  } catch { return }
  button.classList.add('pulse')
  setTimeout(() => button.classList.remove('pulse'), BOB_MS)
}

export function keepOurTray({ ui, reader }) {
  const flag = document.getElementById('rb-bookmark')
  const redo = document.getElementById('rb-redo')
  document.getElementById('type-btn').before(flag)
  flag.classList.add('r')
  document.getElementById('rb-prev').before(document.getElementById('rb-back'))
  redo.hidden = true

  const update = ui.updateReaderBar.bind(ui)
  ui.updateReaderBar = (state) => {
    update(state)
    redo.hidden = !state.undo && !state.redo
  }

  const toolTap = ui.toolTap.bind(ui)
  ui.toolTap = (tool) => {
    if (ui.chromeHidden) return ui.pokeChrome(TRAY_MS)
    const hasSettingsOpen = ui.popped?.id === 'ink-pop'
    toolTap(tool)
    if (!hasSettingsOpen && reader.tool === tool) bobOnce(ui.tools.find((button) => button.dataset.tool === tool))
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
