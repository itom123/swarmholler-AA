import { toneOn } from './table.js'

const RGB = ['r', 'g', 'b']
const XYZ = ['x', 'y', 'z']
const SLANT = 0.695
const LAMP = 0.62
const USUAL = 6e-4
const WINDOWS = { sun: 0.55, rain: 0.3 }
const WINDOW = 0.4
const SHARE = 0.6
const HUE = 0.8
const CLOTH = 0.35
const DEEPEST = 0.4
const EMBER = 22 / 255
const NIGHT = 0.015
const ROOM = 0.035
const SHINES = { shaded: 0.006, near: 0.07, far: 0.21 }
const TURNS = { book: [0.44, 0.5], shelf: [0.15, 0.21] }
const EARLY = { dark: 0.3, light: 0.18 }
const INKS = { light: '#1a1917', dark: '#f3e8d3' }
const TURN_MS = 480
const REST_MS = 80
const [FINE, CALM] = [1000, 8]
const STEP_MS = 80
const CALM_MS = 320
const LOOK_MS = 240
const ROWS = 4
const COLUMNS = 24
const SETTLED = 240
const KEEP_MS = 600
const ON_WALL = 0.6
const CLOCK_MS = 33
const GOES_ON_MS = 8000
const COMES_TO_REST = 45
const LONGEST_STEP = 0.05
const LAMPS = ['candle', 'oil', 'desk', 'fire', 'sun', 'rain']
const SLIDING = '[data-glass-moving]'
const LAMP_FILTER = '<svg id="lamp" aria-hidden="true"><filter id="lamplight" x="-50%" y="-50%" width="200%" height="200%" color-interpolation-filters="sRGB"><feColorMatrix type="matrix"/></filter></svg>'
const COLOURS = ['white', 'blue', 'signal', 'accent', 'panel', 'raised', 'fill', 'fill2', 'rail', 'groove', 'pill', 'line-chosen', 'soft', 'strong', 'on-strong', 'crit', 'crit-ink', 'box-edge', 'glass', 'glass-deep', 'edge', 'shine', 'ink', 'ink2']
const AMOUNTS = ['rich', 'dim', 'dull']

const clamp = (value) => Math.min(1, Math.max(0, value))
const ease = (share) => share * share * (3 - 2 * share)
const asSeen = (light) => (light <= 0.0031308 ? 12.92 * light : 1.055 * light ** (1 / 2.4) - 0.055)
const bright = ([r, g, b]) => 0.2126 * r + 0.7152 * g + 0.0722 * b
const partsOf = (color) => RGB.map((name) => color[name])
const hueOf = (color) => color.map((value) => value / (Math.max(...color) || 1))
const written = (color) => `rgb(${color.map((value) => Math.round(255 * clamp(value))).join(' ')})`
const strength = ({ s }) => s.brightness ?? 1

export function paperIn({ DAY, roomLight }, lights) {
  return RGB.map((name, k) => {
    const axis = XYZ[k]
    let day = roomLight.dome.value[axis] + SLANT * roomLight.key.value[axis]
    let lamps = 0
    for (const light of lights) {
      const gives = light.color[name] * strength(light) * light.dim
      if (light.day) day += (WINDOWS[light.id] ?? WINDOW) * gives
      else lamps += (light.usual ? light.usual * USUAL : LAMP) * gives
    }
    return asSeen(clamp((day + (1.5 * lamps) / (lamps + 1.4)) / (DAY.dome[k] + SLANT * DAY.key[k])))
  })
}

const shineOf = (light) => (light.day ? 0 : SHINES[light.cone ? 'shaded' : light.far ? 'far' : 'near'] * strength(light) ** 0.8)

export const wallNow = (paint, lights) => lights.reduce((sum, light) => sum + shineOf(light) * light.dim, paint)

export function wallSoon(paint, lights) {
  const burning = lights.filter(({ isBurning }) => isBurning)
  if (!burning.length || burning.some(({ day }) => day)) return paint
  return burning.reduce((sum, light) => sum + ROOM * strength(light) ** 0.8 + shineOf(light), NIGHT)
}

export function wallBeside({ bg, paint }, lights) {
  const far = lights.filter(({ far, day }) => far && !day)
  return partsOf(bg).map((value, k) => far.reduce((sum, light) => sum + partsOf(paint)[k] * ON_WALL * light.color[RGB[k]] * strength(light) ** 0.8 * light.dim, value)).map((value) => asSeen(clamp(value)))
}

export function toneIn({ wallIsDark, isBook, isDusk, paper, wall, soon, was }) {
  if (wallIsDark || (isBook && isDusk)) return 'dark'
  const [down, up] = isBook ? TURNS.book : TURNS.shelf
  const tone = (isBook ? paper : soon) < (was === 'dark' ? up : down) ? 'dark' : 'light'
  const isEarly = tone === 'dark' ? wall > EARLY.dark : wall < EARLY.light
  return was && !isBook && tone !== was && isEarly ? was : tone
}

export function glassIn({ paper, tone, cloth }) {
  const lit = clamp((1 - Math.min(...paper)) / DEEPEST)
  const white = paper.map((value) => 1 - SHARE * (1 - value))
  const light = tone === 'light' ? white : hueOf(paper).map((value, k) => (1 - HUE * (1 - value)) * (1 - CLOTH * (1 - cloth[k])))
  return { tone, light, white, lit, tint: tone === 'light' ? light : light.map((value) => value * lit * EMBER) }
}

const throughLamp = (light) => `${light.map((value, k) => [0, 1, 2, 3, 4].map((at) => (at === k ? value.toFixed(3) : 0)).join(' ')).join(' ')} 0 0 0 1 0`

function easeTokens() {
  const register = (name, syntax, initialValue) => { try { CSS.registerProperty({ name: `--${name}`, syntax, inherits: true, initialValue }) } catch { } }
  for (const name of COLOURS) register(name, '<color>', 'transparent')
  for (const name of AMOUNTS) register(name, '<number>', '1')
}

export function followLight(app, room, host) {
  const { lighting, palette } = app
  const { body } = document
  const { style, dataset } = body
  const draw = app.draw.bind(app)
  const paint = palette.update.bind(palette)
  const sample = Object.assign(document.createElement('canvas'), { width: COLUMNS, height: 1 }).getContext('2d')
  app.canvas.insertAdjacentHTML('beforebegin', LAMP_FILTER)
  const lamp = document.querySelector('#lamplight feColorMatrix')
  const listeners = new Set()
  let now = null
  let before = null
  let turnedAt = -Infinity
  let isTurning = false
  let shown = ''
  let shownAt = -Infinity
  let wall = null
  let wallOf = ''
  let wallAt = -Infinity
  let again = 0
  let isSettled = false
  let told = ''
  let toldAt = -Infinity
  let telling = 0
  let keeping = 0
  let clock = 0
  easeTokens()

  const isBook = () => lighting.at > 0.5 && app.reader.phase !== 'closing'
  const wallIsDark = () => partsOf(palette.toInk).reduce((sum, value) => sum + value) >= 0.9
  const isLit = () => lighting.active.length > 0
  const isResting = room.isResting ?? (() => false)
  const isDesk = room.isDesk ?? (() => false)
  const clothOnWall = () => (palette.theme === 'color' ? hueOf(partsOf(palette.paint).map(asSeen)) : [1, 1, 1])

  const settle = () => {
    isSettled = true
    for (let step = 0; step < SETTLED && isLit(); step += 1) lighting.update(1 / 30)
  }

  const lampsNow = () => {
    const [glow] = lighting.active.filter(({ isBurning }) => isBurning).sort((a, b) => strength(b) - strength(a))
    return {
      lamps: LAMPS.filter((id) => lighting.isOn(id)),
      paint: palette.theme,
      glow: glow ? { side: lighting.sideOf(glow.id), kind: glow.day ? glow.id : glow.far ? 'far' : 'near', color: hueOf(partsOf(glow.color)).map((value) => Math.round(255 * asSeen(value))).join(' ') } : null,
    }
  }

  const toneOf = (scene, paper) => {
    if (isDesk()) return wallIsDark() ? 'dark' : toneOn(bright(paper) ** 2.2, bright(partsOf(palette.toPaint)), scene.was)
    const behind = bright(partsOf(palette.bg))
    return toneIn({ ...scene, wallIsDark: wallIsDark(), isDusk: lighting.dark, paper: bright(paper), wall: wallNow(behind, lighting.active), soon: wallSoon(behind, lighting.active) })
  }

  const toneNow = (paper) => {
    const tone = toneOf({ isBook: isBook(), was: now?.tone }, paper)
    return now && tone !== now.tone && document.querySelector(SLIDING) ? now.tone : tone
  }

  const wear = (next) => {
    now = next
    if (isDesk()) return
    dataset.tone = next.tone
    body.toggleAttribute('data-lit', next.shines || next.lit > 0.01)
    lamp.setAttribute('values', throughLamp(next.white))
    for (const name of ['light', 'white']) next[name].forEach((value, k) => style.setProperty(`--${name}-${RGB[k]}`, value.toFixed(3)))
    style.setProperty('--lit', next.lit.toFixed(2))
  }

  const tint = (turned) => {
    const color = written(turned < 1 ? now.tint.map((value, k) => before[k] + (value - before[k]) * turned) : now.tint)
    host.light?.({ ...now, tint: color, turned })
    if (isDesk()) return
    style.setProperty('--glass-tint', color)
    for (const listener of listeners) listener()
  }

  const show = () => {
    const time = performance.now()
    if (isTurning) {
      const since = time - turnedAt
      isTurning = since < TURN_MS + REST_MS
      if (!isDesk()) body.toggleAttribute('data-turning', isTurning)
      tint(ease(clamp(since / TURN_MS)))
      if (isTurning) return
    }
    const paper = paperIn(room, lighting.active)
    const tone = toneNow(paper)
    const next = { ...glassIn({ paper, tone, cloth: clothOnWall() }), shines: isLit(), ...lampsNow() }
    const fine = isDesk() ? CALM : FINE
    const key = `${tone} ${next.shines} ${JSON.stringify(lampsNow())} ${[...next.light, ...next.white, next.lit].map((value) => Math.round(value * fine))}`
    const turns = !!now && tone !== now.tone && !isDesk()
    if (!turns && (key === shown || time - shownAt < (isDesk() ? CALM_MS : STEP_MS))) return
    if (turns) [before, turnedAt, isTurning] = [now.tint, time, true]
    shown = key
    shownAt = time
    if (!isDesk()) body.toggleAttribute('data-turning', turns)
    wear(next)
    tint(turns ? 0 : 1)
    keepSoon()
  }

  const groundShown = () => [palette.theme === 'dark' ? written(partsOf(palette.toPaint).map(asSeen)) : style.getPropertyValue('--bg'), style.getPropertyValue('--fg')]
  const besideShelf = (tone) => (isLit() ? [written(wallBeside(palette, lighting.active)), INKS[tone]] : groundShown())
  const wallShown = (tone) => (isResting() ? besideShelf(tone) : wall ? [wall, INKS[tone]] : groundShown())

  const keep = () => {
    if (lighting.candleLit) return
    const paper = paperIn(room, lighting.active)
    const shelf = glassIn({ paper, tone: toneOf({ isBook: false }, paper), cloth: clothOnWall() })
    const walls = [...besideShelf(shelf.tone), ...groundShown()]
    localStorage.setItem(`library.room@${host.account}`, JSON.stringify({ ...shelf, shines: isLit(), ...lampsNow(), tint: written(shelf.tint), turned: 1, walls, theme: localStorage.getItem('folio.theme') === null ? app.theme : null }))
  }

  const keepSoon = () => {
    clearTimeout(keeping)
    keeping = setTimeout(keep, KEEP_MS)
  }

  const tell = () => {
    const wait = isDesk() ? toldAt + CALM_MS - performance.now() : 0
    if (wait > 0) {
      telling ||= setTimeout(() => { telling = 0; if (now) tell() }, wait)
      return
    }
    const walls = [...wallShown(now.tone), ...groundShown()]
    if (`${walls}` === told) return
    told = `${walls}`
    toldAt = performance.now()
    host.wall(...walls)
    keepSoon()
  }

  const look = () => {
    const { active, at } = lighting
    const state = `${paperIn(room, active).map((value) => (isDesk() ? Math.round(value * CALM) : value.toFixed(2)))} ${active.map(({ id, side }) => id + side)} ${style.getPropertyValue('--bg')} ${at.toFixed(1)} ${innerWidth}`
    if (state === wallOf) return
    const wait = wallAt + LOOK_MS - performance.now()
    if (wait > 0) {
      again ||= setTimeout(() => { again = 0; app.invalidate() }, wait)
      return
    }
    wallOf = state
    wallAt = performance.now()
    sample.drawImage(app.canvas, 0, 0, app.canvas.width, ROWS, 0, 0, COLUMNS, 1)
    const { data } = sample.getImageData(0, 0, COLUMNS, 1)
    wall = written([0, 1, 2].map((k) => data.reduce((sum, value, at) => (at % 4 === k ? sum + value : sum), 0) / COLUMNS / 255))
    tell()
  }

  Object.defineProperty(palette, 'night', { configurable: true, get: () => now?.tone === 'dark' && !wallIsDark(), set() {} })
  palette.update = (...how) => {
    if (!isSettled) settle()
    if (!isLit()) [wall, wallOf] = [null, '']
    show()
    const moved = paint(...how)
    if (moved || !isLit() || isResting()) tell()
    return moved
  }
  app.draw = () => {
    draw()
    host.sky?.(app.canvas)
    if (now && isLit()) look()
  }

  const step = (seconds) => {
    lighting.update(seconds)
    palette.update(seconds, lighting.evening)
  }

  const stop = () => {
    clearInterval(clock)
    clock = 0
  }

  const run = () => {
    if (!isResting()) return
    stop()
    const began = performance.now()
    let last = began
    clock = setInterval(() => {
      const time = performance.now()
      if (!isResting() || time - began > GOES_ON_MS) return stop()
      step(Math.min(LONGEST_STEP, (time - last) / 1000))
      last = time
    }, CLOCK_MS)
  }

  const rest = () => {
    if (!isResting()) return
    stop()
    for (let k = 0; k < COMES_TO_REST; k += 1) lighting.update(1 / 30)
    now = null
    isTurning = false
    shown = told = ''
    shownAt = -Infinity
    palette.update(1, lighting.evening)
  }

  const comeBack = () => {
    isTurning = false
    shown = told = ''
    shownAt = -Infinity
    body.removeAttribute('data-turning')
  }

  const choose = (id) => {
    for (const lamp of LAMPS) {
      const isOn = lamp === id
      if (lighting.isOn(lamp) === isOn) continue
      if (lamp !== 'candle') lighting.toggle(lamp, isOn)
      else if (isOn) lighting.lightCandle(app.ui.minutes)
      else lighting.snuffCandle()
    }
    if (id) lighting.setChoice(id)
    app.ui.syncLight(lighting)
    run()
  }

  const paintWall = (name) => {
    app.setWall(name)
    run()
  }

  return { listen: (listener) => { listeners.add(listener); return () => listeners.delete(listener) }, rest, comeBack, choose, paint: paintWall }
}
