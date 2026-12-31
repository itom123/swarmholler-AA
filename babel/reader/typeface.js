const FAMILIES = [
  ['courier', /courier|mono(?!type)|consol|menlo|typewriter|cmtt|lmmono|letter ?gothic/i],
  ['kai', /kai(?:ti)?(?![a-z])|kaisho|楷|klee|行書|行书|fzx?kt/i],
  ['hei', /(?:sans|gothic|gulim|dotum)[ -]?(?:cjk|sc|tc|jp|kr|hans|hant|cn|tw|std ?[blmhr]?$)|heiti|simhei|yahei|jhenghei|pingfang|hiragino ?(?:sans|kaku)|heisei ?kaku|meiryo|ms-?p?gothic|yu ?gothic|malgun|黑|ゴシック|고딕|fz[a-z]{0,2}ht|fzlt/i],
  ['song', /serif[ -]?(?:cjk|sc|tc|jp|kr|hans|hant|cn|tw)|song(?:ti|std)?(?![a-z])|simsun|sun-?ext|mingliu|ming(?:std)?(?![a-z])|mincho|heisei ?min|batang|myungjo|fangsong|宋|明體|明朝|仿|fz[a-z]{0,2}s[sy]?[jk]/i],
  ['jost', /futura|avenir|jost|gotham|century ?gothic|avant ?garde|kabel|spartan|montserrat/i],
  ['humanist', /frutiger|myriad|gill ?sans|optima|verdana|tahoma|segoe|calibri|lucida ?(?:sans|grande)|source ?sans|noto ?sans|open ?sans|lato|syntax|(?:^|[^a-z])meta(?:pro|plus|-|$)|scala ?sans|trebuchet|candara|corbel|sans ?pro|fira ?sans|stone ?sans|thesis|dejavu ?sans/i],
  ['inter', /helvet|arial|inter(?![a-z])|heros|nimbus ?san|univers|grotes[kq]|akzidenz|liberation ?sans|roboto|san ?francisco|sfpro|swiss|lmsans|cmss|sans/i],
  ['modern', /bodoni|didot|modern|walbaum|scotch|(?:^|\+)cm(?:r|b|t|c)|sfrm|computer|old ?standard|century(?! ?gothic)|schoolbook/i],
  ['basker', /baskerv|caslon|perpetua|joanna|fournier|bulmer|bell ?mt/i],
  ['garamond', /garamond|granjon|sabon|jenson|bembo|janson|aldus|minion|arno|cardo|fell|palatino|palladio|book ?antiqua|goudy|centaur|dante|galliard|hoefler|iowan|jannon/i],
  ['source', /source ?serif|charter|utopia|swift|cheltenham|georgia|cambria|constantia|noto ?serif|merriweather|pt ?serif|lora|literata|droid ?serif|crimson/i],
  ['times', /times|nimbus ?rom|termes|tinos|liberation ?serif|plantin|stix|roman/i],
]
const GROUP = { courier: 'mono', kai: 'kai', hei: 'sans', song: 'serif', jost: 'sans', humanist: 'sans', inter: 'sans', modern: 'serif', basker: 'serif', garamond: 'serif', source: 'serif', times: 'serif' }
const EASTERN = { 'zh-Hans': 'sc', 'zh-Hant': 'tc', ja: 'jp', ko: 'kr' }
const CYRILLIC = new Set(['ru', 'uk'])
const LACKS = { basker: ['cyrillic', 'greek'], courier: ['cyrillic', 'greek', 'vi'], jost: ['greek', 'vi'], modern: ['greek'] }
const INSTEAD = { basker: 'source', courier: 'times', jost: 'inter', modern: 'times' }
const FOR_EAST = { serif: 'source', sans: 'humanist', kai: 'garamond', mono: 'courier' }
const BOLD = /bold|black|heavy|semi|demi|(?:^|[-_ ,])(?:bd|sb|blk)(?:$|[-_ ])|粗/i
const ITALIC = /ital|obli|slanted|kursiv|(?:^|[-_ ,])it(?:$|[-_ ])/i
const SAMPLES = { words: 14, letters: [4, 13] }
const TALL = 28
const SPACES = [0.08, 0.11, 0.14, 0.18, 0.22, 0.27]
const BETTER = 0.015
const SURE = 12
const HEAVIER = 1.32
const HAN = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/
const KEPT = 'folio.translate.faces'
const MOST_KEPT = 300
const UNSTRETCHED = 0.2

export const familyOf = (id) => `Library ${id}`
export const groupOf = (id) => GROUP[id] ?? 'serif'

export function classOf(name, fallback = '') {
  const plain = String(name ?? '').replace(/^[A-Z]{6}\+/, '')
  const found = FAMILIES.find(([, pattern]) => pattern.test(plain))
  if (found) return found[0]
  return /mono/.test(fallback) ? 'courier' : /sans/.test(fallback) ? 'inter' : null
}

export const styleOf = (name, face) => ({ bold: !!(face?.bold || face?.black || BOLD.test(name ?? '')), italic: !!(face?.italic || ITALIC.test(name ?? '')) })

const scriptOf = (to) => (CYRILLIC.has(to) ? 'cyrillic' : to === 'el' ? 'greek' : to === 'vi' ? 'vi' : 'latin')

function western(id, to) {
  const own = EASTERN_TO_WESTERN[id] ?? id
  return LACKS[own]?.includes(scriptOf(to)) ? INSTEAD[own] : own
}

const EASTERN_TO_WESTERN = { song: 'source', hei: 'humanist', kai: 'garamond' }

export function faceFor({ id = 'times', bold = false, italic = false } = {}, to, choice = 'auto', ready = null) {
  const own = choice === 'auto' ? groupOf(id) : choice
  const generic = own === 'sans' ? 'sans-serif' : 'serif'
  const east = EASTERN[to]
  const has = (one) => !ready || ready.includes(one)
  let ids = []
  let isSlanted = italic
  if (east) {
    const isBrush = own === 'kai' || own === 'serif' && italic && choice === 'auto'
    const wide = isBrush && east !== 'kr' ? (east === 'jp' ? 'kai-jp' : 'kai') : `${own === 'sans' ? 'hei' : 'song'}-${east}`
    ids = [wide, `${own === 'sans' ? 'hei' : 'song'}-${east}`]
    isSlanted = false
  } else {
    const usual = choice === 'auto' || groupOf(western(id, to)) === choice ? western(id, to) : FOR_EAST[choice] ?? 'source'
    ids = [usual, own === 'sans' ? 'humanist' : 'source']
  }
  ids = [...new Set(ids)].filter(has)
  const families = [...ids.map((one) => `"${familyOf(one)}"`), generic].join(', ')
  return { ids, families, isFine: /^(?:song|kai)/.test(ids[0]), weight: bold ? 700 : 400, slant: isSlanted ? 'italic' : 'normal', css: (px) => `${isSlanted ? 'italic' : 'normal'} ${bold ? 700 : 400} ${px}px ${families}`, name: `${isSlanted ? 'i' : 'n'}${bold ? 7 : 4} ${families}` }
}

const sheets = new Map()

function bring(address, id) {
  const href = `${address}${id}.css`
  if (!sheets.has(href)) {
    sheets.set(href, new Promise((done) => {
      const link = Object.assign(document.createElement('link'), { rel: 'stylesheet', href })
      link.onload = () => done(true)
      link.onerror = () => { sheets.delete(href); link.remove(); done(false) }
      document.head.append(link)
    }))
  }
  return sheets.get(href)
}

export async function load(face, text, address) {
  await Promise.all(face.ids.map((id) => bring(address, id)))
  const letters = [...new Set(runsIn(text).map((run) => run.text).join(''))].join('')
  const own = (id) => document.fonts.load(`${face.slant} ${face.weight} 20px "${familyOf(id)}"`, letters).catch(() => [])
  await Promise.all(face.ids.map(own))
}

let pen = null
const EM = 100
const RAISED = '⁰¹²³⁴⁵⁶⁷⁸⁹'
const NOTE = { size: 0.62, up: 0.36 }
const DASHED = { edge: 0.06 }

export function runsIn(text) {
  if (!/[⁰¹²³⁴-⁹]/.test(text) || /[\u0590-\u08ff]/.test(text)) return [{ text, isRaised: false }]
  return text.match(/[⁰¹²³⁴-⁹]+|[^⁰¹²³⁴-⁹]+/gu).map((run) => (RAISED.includes(run[0]) ? { text: [...run].map((digit) => RAISED.indexOf(digit)).join(''), isRaised: true } : { text: run, isRaised: false }))
}

function dash(pen, x, y, { px, isOutlined }) {
  const { actualBoundingBoxLeft: left, actualBoundingBoxRight: right } = pen.measureText('—')
  if (!(left + right > 0)) return
  pen.save()
  pen.translate(x + DASHED.edge * px, y)
  pen.scale(((2 - 2 * DASHED.edge) * px) / (left + right), 1)
  pen.fillText('—', left, 0)
  if (isOutlined) pen.strokeText('—', left, 0)
  pen.restore()
}

export function write(pen, text, x, y, { face, px, isOutlined }) {
  if (text === '——') return dash(pen, x, y, { px, isOutlined })
  const runs = runsIn(text)
  for (const run of runs) {
    if (runs.length > 1 || run.isRaised) pen.font = face.css(run.isRaised ? NOTE.size * px : px)
    const high = run.isRaised ? y - NOTE.up * px : y
    pen.fillText(run.text, x, high)
    if (isOutlined) pen.strokeText(run.text, x, high)
    if (runs.length > 1) x += pen.measureText(run.text).width
  }
  if (runs.length > 1 || runs[0].isRaised) pen.font = face.css(px)
}

export function rulerFor(face) {
  const widths = new Map()
  return (text, isWide = false) => {
    if (isWide) return 1
    let wide = widths.get(text)
    if (wide === undefined) {
      pen ??= Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d')
      widths.set(text, wide = runsIn(text).reduce((sum, run) => {
        pen.font = face.css(run.isRaised ? NOTE.size * EM : EM)
        return sum + pen.measureText(run.text).width / EM
      }, 0))
    }
    return wide
  }
}

const heights = new Map()

export function heightOf(face) {
  if (!heights.has(face.name)) {
    pen ??= Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d')
    pen.font = face.css(EM)
    heights.set(face.name, pen.measureText('x').actualBoundingBoxAscent / EM || 0.43)
  }
  return heights.get(face.name)
}

export async function fontsOf(page, { isTyped }) {
  const [{ items, styles }] = [await page.getTextContent()]
  const names = [...new Set(items.filter(({ str }) => str.trim()).map(({ fontName }) => fontName))]
  if (isTyped && names.some((name) => !page.commonObjs.has(name))) await page.getOperatorList().catch(() => null)
  const known = new Map(names.map((name) => {
    const face = page.commonObjs.has(name) ? page.commonObjs.get(name) : null
    const own = face?.name ?? ''
    return [name, { id: classOf(own, isTyped ? styles[name]?.fontFamily : ''), ...styleOf(own, face) }]
  }))
  return { items, fontAt: (name) => known.get(name) ?? { id: null, bold: false, italic: false } }
}

function unstretched(found) {
  const sorted = [...found].sort((one, other) => one.share - other.share)
  let left = UNSTRETCHED * sorted.reduce((sum, { letters }) => sum + letters, 0)
  return sorted.find(({ letters }) => (left -= letters) <= 0).share
}

export function styleBlocks(blocks, { items, fontAt, viewport, place, measure }) {
  const own = viewport.width / viewport.height
  const [across, down] = own > place ? [1, place / own] : [own / place, 1]
  const lines = blocks.flatMap((block) => block.lines.map((line) => ({ block, line })))
  const counts = new Map(blocks.map((block) => [block, { ids: new Map(), bold: 0, italic: 0, all: 0, names: new Map() }]))
  const shares = new Map()
  for (const { str, transform, width, fontName } of items) {
    const letters = str.trim().length
    if (!letters) continue
    const [x, y] = viewport.convertToViewportPoint(transform[4], transform[5])
    const u = (1 - across) / 2 + ((x + width / 2) / viewport.width) * across
    const v = (1 - down) / 2 + (y / viewport.height) * down
    const found = lines.find(({ line }) => u > line.x0 - 0.01 && u < line.x1 + 0.01 && v > line.y0 && v < line.y1 + 0.2 * line.h)
    if (!found) continue
    const count = counts.get(found.block)
    const font = fontAt(fontName)
    count.ids.set(font.id, (count.ids.get(font.id) ?? 0) + letters)
    count.all += letters
    if (font.bold) count.bold += letters
    if (font.italic) count.italic += letters
    const size = Math.hypot(transform[2], transform[3])
    if (measure && letters > 3 && size) {
      if (!shares.has(fontName)) shares.set(fontName, [])
      shares.get(fontName).push({ share: width / (size * measure(str, font)), letters })
      count.names.set(fontName, (count.names.get(fontName) ?? 0) + letters)
    }
  }
  const most = (counted) => [...counted].sort((one, other) => other[1] - one[1])[0]?.[0]
  for (const [block, { ids, bold, italic, all, names }] of counts) {
    const [id = null, name] = [most(ids), most(names)]
    Object.assign(block, { font: { id, bold: bold > 0.6 * all, italic: italic > 0.6 * all }, scale: name ? Math.min(1.15, Math.max(0.87, unstretched(shares.get(name)))) : 1 })
  }
  return blocks
}

function kept() {
  try { return JSON.parse(localStorage.getItem(KEPT)) ?? {} } catch { return {} }
}

export const remembered = (book) => kept()[book] ?? null

export function remember(book, id) {
  const { [book]: _, ...others } = kept()
  try { localStorage.setItem(KEPT, JSON.stringify(Object.fromEntries([...Object.entries(others).slice(-MOST_KEPT), [book, id]]))) } catch { }
}

function boundsOf(ink, wide, high) {
  let [x0, x1, y0, y1] = [wide, -1, high, -1]
  for (let y = 0; y < high; y += 1) for (let x = 0; x < wide; x += 1) if (ink[y * wide + x] > 90) {
    if (x < x0) x0 = x
    if (x > x1) x1 = x
    if (y < y0) y0 = y
    if (y > y1) y1 = y
  }
  return x1 < x0 ? null : { x0, x1: x1 + 1, y0, y1: y1 + 1 }
}

function shapeOf(ink, wide, { x0, x1, y0, y1 }) {
  const long = Math.max(6, Math.min(160, Math.round((TALL * (x1 - x0)) / (y1 - y0))))
  const shape = new Float32Array(long * TALL)
  let sum = 0
  for (let v = 0; v < TALL; v += 1) for (let u = 0; u < long; u += 1) {
    const [xa, xb] = [x0 + ((x1 - x0) * u) / long, x0 + ((x1 - x0) * (u + 1)) / long]
    const [ya, yb] = [y0 + ((y1 - y0) * v) / TALL, y0 + ((y1 - y0) * (v + 1)) / TALL]
    let [total, count] = [0, 0]
    for (let y = Math.floor(ya); y < Math.max(Math.floor(ya) + 1, yb); y += 1) for (let x = Math.floor(xa); x < Math.max(Math.floor(xa) + 1, xb); x += 1) {
      total += ink[y * wide + x]
      count += 1
    }
    sum += shape[v * long + u] = total / count / 255
  }
  return { shape, long, cover: sum / shape.length, ratio: (x1 - x0) / (y1 - y0) }
}

function alike(one, other) {
  const long = Math.min(one.long, other.long)
  let [ab, aa, bb, a, b] = [0, 0, 0, 0, 0]
  const count = long * TALL
  for (let v = 0; v < TALL; v += 1) for (let u = 0; u < long; u += 1) {
    const p = one.shape[v * one.long + Math.min(one.long - 1, Math.floor(((u + 0.5) * one.long) / long))]
    const q = other.shape[v * other.long + Math.min(other.long - 1, Math.floor(((u + 0.5) * other.long) / long))]
    ab += p * q; aa += p * p; bb += q * q; a += p; b += q
  }
  const spread = Math.sqrt((aa - (a * a) / count) * (bb - (b * b) / count))
  return (spread ? (ab - (a * b) / count) / spread : 0) - 0.6 * Math.abs(Math.log(one.ratio / other.ratio))
}

function cutOut({ wide, high, ink }, text, xa, xb) {
  const across = xb - xa
  if (across < 3) return null
  const cell = new Uint8Array(across * high)
  for (let y = 0; y < high; y += 1) cell.set(ink.subarray(y * wide + xa, y * wide + xb), y * across)
  const box = boundsOf(cell, across, high)
  return box && box.y1 - box.y0 > 3 ? { text, px: box.x1 - box.x0, ...shapeOf(cell, across, box) } : null
}

export function wordShapes(text, picture, spot) {
  const { wide, high, ink } = picture
  if (HAN.test(text)) {
    return [...text].map((letter, k) => {
      if (!HAN.test(letter)) return null
      const [from, to] = spot(k)
      return cutOut(picture, letter, Math.max(0, Math.floor(from)), Math.min(wide, Math.ceil(to)))
    }).filter(Boolean)
  }
  const [least, most] = SAMPLES.letters
  const words = text.trim().split(/\s+/)
  const filled = new Uint8Array(wide)
  for (let y = 0; y < high; y += 1) for (let x = 0; x < wide; x += 1) if (ink[y * wide + x] > 90) filled[x] = 1
  for (const share of SPACES) {
    const gap = Math.max(2, Math.round(share * high))
    const parts = []
    let empty = gap
    for (let x = 0; x < wide; x += 1) {
      if (!filled[x]) { empty += 1; continue }
      if (empty >= gap) parts.push([x, x + 1])
      else parts.at(-1)[1] = x + 1
      empty = 0
    }
    if (parts.length < words.length) return []
    if (parts.length > words.length) continue
    return words.map((word, k) => (word.length < least || word.length > most || !/^\p{L}+$/u.test(word) ? null : cutOut(picture, word, ...parts[k]))).filter(Boolean)
  }
  return []
}

let easel = null

function printed(text, css) {
  easel ??= Object.assign(document.createElement('canvas'), { width: 900, height: 130 }).getContext('2d', { willReadFrequently: true })
  easel.clearRect(0, 0, 900, 130)
  easel.font = css(64)
  easel.fillText(text, 20, 88)
  const wide = Math.min(900, Math.ceil(easel.measureText(text).width) + 40)
  const { data } = easel.getImageData(0, 0, wide, 130)
  const ink = new Uint8Array(wide * 130)
  for (let k = 0; k < ink.length; k += 1) ink[k] = data[4 * k + 3]
  const box = boundsOf(ink, wide, 130)
  return box && { ...shapeOf(ink, wide, box), em: (box.x1 - box.x0) / 64 }
}

const mean = (values) => values.reduce((sum, value) => sum + value, 0) / Math.max(1, values.length)
const middle = (values) => [...values].sort((a, b) => a - b)[values.length >> 1]

export function compare(shapes, css) {
  const made = shapes.map((shape) => ({ shape, own: printed(shape.text, css) })).filter(({ own }) => own)
  return { like: mean(made.map(({ shape, own }) => alike(shape, own))), em: middle(made.map(({ shape, own }) => shape.px / own.em)), heavy: middle(made.map(({ shape, own }) => shape.cover / own.cover)) }
}

const SANS = new Set(['inter', 'humanist', 'jost'])
const RARER = 0.06
export const candidatesFor = (text, eastern) => (HAN.test(text) ? [`song-${eastern}`, `hei-${eastern}`, 'kai'] : ['times', 'garamond', 'basker', 'modern', 'source', 'inter', 'humanist', 'jost', 'courier'])

export async function recognise(shapes, address, ready, eastern = 'sc') {
  const some = [...shapes].sort((one, other) => other.text.length - one.text.length).slice(0, SAMPLES.words)
  if (some.length < 4) return null
  const text = some.map((shape) => shape.text).join('')
  const ids = candidatesFor(text, eastern).filter((id) => ready.includes(id))
  const tried = await Promise.all(ids.map(async (id) => {
    const face = { ids: [id], slant: 'normal', weight: 400, css: (px) => `400 ${px}px "${familyOf(id)}"` }
    await load(face, text, address)
    const found = compare(some, face.css)
    return { id, ...found, like: found.like - (SANS.has(id) ? RARER : 0) }
  }))
  const [best, next] = tried.sort((one, other) => other.like - one.like)
  if (!best || best.like < 0.35) return null
  return { id: best.id.replace(/-(?:sc|tc|jp|kr)$/, ''), isSure: some.length >= SURE && (!next || best.like - next.like > BETTER), like: best.like, tried }
}

export function styleInPrint(shapes, id, eastern = 'sc') {
  const full = ['song', 'hei'].includes(id) ? `${id}-${eastern}` : id
  const family = `"${familyOf(full)}"`
  const some = shapes.slice(0, SAMPLES.words)
  if (!some.length) return null
  const upright = compare(some, (px) => `400 ${px}px ${family}`)
  const slanted = HAN.test(some[0].text) ? null : compare(some, (px) => `italic 400 ${px}px ${family}`)
  const italic = !!slanted && some.length > 1 && slanted.like > upright.like + 0.06
  return { em: (italic ? slanted : upright).em, italic, heavy: (italic ? slanted : upright).heavy }
}

export const isHeavy = (heavy, usual) => heavy > HEAVIER * usual
