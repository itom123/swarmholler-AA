import { spawn } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { CONTROLS, PARTS } from '../babel/reader/parts.js'
import { report, until, wait, within } from './reader_answers.mjs'

const { base, session, items, notebook: garden, line: knownLine, own: knownPlace, chapters, chrome, profile, print, design, graphics, pictures, parts } = JSON.parse(process.argv[2])
const SLOW_MS = graphics === 'device' ? 40_000 : 120_000
const STEP_MS = 30_000
const LOOK_AGAIN_MS = 120
const SLOW_ANSWER_MS = 700
const LIGHT_MS = 400
const SENT_MS = 5000
const HOLD_MS = 700
const SMALL = { width: 640, height: 480 }
const EXPECTED = /status of 40[149]/
const { counts, tell, check, run } = report()

const drawing = graphics === 'device' ? ['--enable-gpu', '--ignore-gpu-blocklist'] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist']
const browser = spawn(chrome, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--disable-extensions', ...drawing, 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] })
process.once('exit', () => browser.kill('SIGKILL'))
const address = await within(SLOW_MS, 'Chrome (start)', new Promise((found, failed) => {
  let said = ''
  browser.stderr.on('data', (part) => { said += part; const match = said.match(/ws:\/\/\S+/); if (match) found(match[0]) })
  browser.once('exit', () => failed(new Error(`Chrome did not start: ${said.slice(-400)}`)))
}))
const line = new WebSocket(address)
await within(SLOW_MS, 'Chrome (connection)', new Promise((open, failed) => { line.onopen = open; line.onerror = failed }))
const asked = new Map()
const heard = new Map()
let count = 0
line.onmessage = ({ data }) => {
  const { id, result, error, method, params, sessionId } = JSON.parse(data)
  if (id) { const [done, failed] = asked.get(id); asked.delete(id); if (error) failed(new Error(error.message)); else done(result) } else heard.get(sessionId)?.(method, params)
}
const send = (method, params = {}, sessionId = undefined) => within(SLOW_MS, `${sessionId ? 'the page' : 'Chrome'} (${method})`, new Promise((done, failed) => { count += 1; asked.set(count, [done, failed]); line.send(JSON.stringify({ id: count, method, params, sessionId })) }))

class Page {
  static async open({ width = 1000, height = 720, phone = false, theme = 'light', still = true } = {}) {
    const page = new Page()
    const { browserContextId } = await send('Target.createBrowserContext')
    await send('Storage.setCookies', { browserContextId, cookies: [{ name: 'babel_session', value: session, url: base, httpOnly: true, sameSite: 'Lax' }] })
    const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId })
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
    Object.assign(page, { id: sessionId, context: browserContextId, phone, problems: [], warnings: [] })
    heard.set(sessionId, (method, params) => {
      if (method === 'Runtime.exceptionThrown') page.problems.push(params.exceptionDetails.exception?.description?.slice(0, 300) ?? params.exceptionDetails.text)
      if (method === 'Log.entryAdded' && params.entry.level === 'error') page.problems.push(params.entry.text.slice(0, 300))
      if (method === 'Runtime.consoleAPICalled' && params.type === 'warning' && params.args[0]?.value === 'painter') page.warnings.push(params.args.map((part) => part.value ?? part.description).join(' ').slice(0, 300))
      if (method === 'Runtime.consoleAPICalled' && params.type === 'error') page.problems.push(params.args.map((part) => part.value ?? part.description).join(' ').slice(0, 300))
    })
    for (const domain of ['Page', 'Runtime', 'Log']) await page.send(`${domain}.enable`)
    await page.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: phone })
    if (phone) await page.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 })
    await page.scheme(theme, still)
    await page.send('Page.addScriptToEvaluateOnNewDocument', { source: "try { localStorage.setItem('babel.live.privacy.v1', '1') } catch {}" })
    return page
  }

  send(method, params) { return send(method, params, this.id) }

  scheme(theme, still = true) {
    return this.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: theme }, { name: 'prefers-reduced-motion', value: still ? 'reduce' : 'no-preference' }] })
  }

  async run(job, ...values) {
    const { result, exceptionDetails } = await this.send('Runtime.evaluate', { expression: `(${job})(${values.map((value) => JSON.stringify(value)).join(',')})`, awaitPromise: true, returnByValue: true })
    if (exceptionDetails) throw new Error((exceptionDetails.exception?.description ?? exceptionDetails.text).split('\n')[0])
    return result.value
  }

  inside(job, ...values) {
    return this.run(`(...values) => { const { contentWindow } = document.querySelector('.reader__frame'); return (${job})(contentWindow, contentWindow.folio, ...values) }`, ...values)
  }

  until(what, job, { ms = STEP_MS, values = [], inside = false } = {}) {
    return until(what, () => (inside ? this.inside(job, ...values) : this.run(job, ...values)), { ms, every: LOOK_AGAIN_MS, describe: () => this.describe() })
  }

  async describe() {
    const says = await this.run(async () => {
      await new Promise((drawn) => { requestAnimationFrame(drawn) })
      return document.body?.innerText.slice(0, 160).replace(/\s+/g, ' ')
    })
    return `The page says: ${says}. Problems: ${this.problems.slice(-3).join(' | ') || 'none'}`
  }

  async none(job, { ms = STEP_MS, values = [] } = {}) {
    const end = Date.now() + ms
    let left = await this.inside(job, ...values)
    while (left.length && Date.now() < end) {
      await wait(LOOK_AGAIN_MS)
      left = await this.inside(job, ...values)
    }
    return left
  }

  async visit(path) {
    await this.send('Page.navigate', { url: base + path })
    await this.until(`the page ${path}`, (path) => location.pathname === path && document.querySelector('#root')?.children.length > 0, { values: [path.split('?')[0]] })
  }

  async tap(what, job, { inside = false, values = [] } = {}) {
    const place = `(...all) => { const el = (${job})(...all); if (!el || !el.checkVisibility()) return null; const box = el.getBoundingClientRect(); const frame = el.ownerDocument.defaultView.frameElement?.getBoundingClientRect() ?? { left: 0, top: 0 }; return [frame.left + box.left + box.width / 2, frame.top + box.top + box.height / 2] }`
    const [x, y] = await this.until(what, place, { inside, values })
    if (this.phone) {
      return Promise.all([
        this.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] }),
        this.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }),
      ])
    }
    await this.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y })
    return Promise.all(['mousePressed', 'mouseReleased'].map((type) => this.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 })))
  }

  drag(from, to) {
    return this.draw(Array.from({ length: 11 }, (_, k) => from.map((at, side) => at + ((to[side] - at) * k) / 10)))
  }

  async draw(path, rest = 0, button = 'left') {
    const buttons = button === 'left' ? 1 : 2
    const move = (type, [x, y], more) => this.send('Input.dispatchMouseEvent', { type, x, y, button, ...more })
    await move('mouseMoved', path[0], { button: 'none' })
    await move('mousePressed', path[0], { buttons, clickCount: 1 })
    for (const point of path.slice(1)) await move('mouseMoved', point, { buttons })
    await wait(rest)
    await move('mouseReleased', path.at(-1), { clickCount: 1 })
  }

  async swipe(from, to, ms) {
    const steps = 12
    const began = Date.now() / 1000
    const say = (type, k) => this.send('Input.dispatchTouchEvent', { type, timestamp: began + (ms * k) / steps / 1000, touchPoints: type === 'touchEnd' ? [] : [{ x: from[0] + ((to[0] - from[0]) * k) / steps, y: from[1] + ((to[1] - from[1]) * k) / steps }] })
    await say('touchStart', 0)
    for (let k = 1; k <= steps; k += 1) {
      await wait(Math.max(0, 1000 * began + (ms * k) / steps - Date.now()))
      await say('touchMove', k)
    }
    await say('touchEnd', steps)
  }

  onLine(line, share) {
    return this.until('the words of the page', (_window, { reader }, line, share) => {
      const n = reader.solo ? reader.pageHere() : reader.spreadPages().right ?? reader.spreadPages().left
      const found = reader.text.words(n)?.lines[line]
      return found && reader.pagePx(n, found.x0 + (found.x1 - found.x0) * share, (found.y0 + found.y1) / 2)
    }, { inside: true, values: [line, share] })
  }

  strips() {
    return this.inside((window, { reader }) => ({
      films: [...reader.ink.marks.values()].flat().filter(({ tool }) => tool === 'strip' || tool === 'tab').map(({ tool }) => tool).join(' '),
      tabs: reader.tabBoxes().filter(({ box }) => box.l > 0 && box.r < window.innerWidth).length,
      isLooking: reader.isLooking,
    }))
  }

  async key(key, code, number) {
    for (const type of ['keyDown', 'keyUp']) await this.send('Input.dispatchKeyEvent', { type, key, code, windowsVirtualKeyCode: number })
  }

  reading(id) {
    return this.until('the book', (_window, folio, id) => folio?.reader?.isOpen && folio.reader.phase === 'reading' && folio.reader.meta.id === id && !!document.querySelector('.reader[data-shown]'), { ms: SLOW_MS, values: [id], inside: true })
  }

  async shelf(books = 1) {
    await this.until('the shelf', (books) => location.pathname === '/read' && !document.querySelector('.reader[data-shown]') && document.querySelectorAll('.stand .cover').length >= books, { ms: SLOW_MS, values: [books] })
    await this.until('the shelf at rest', async () => {
      const place = () => [scrollY, ...[...document.querySelectorAll('.stand .cover')].map((el) => el.getBoundingClientRect().top)].join()
      const before = place()
      await new Promise((done) => { requestAnimationFrame(() => setTimeout(() => requestAnimationFrame(done), 400)) })
      return place() === before
    }, { ms: SLOW_MS })
  }

  records() {
    return this.run(async () => {
      const { state } = await (await fetch('/api/v2/client-state')).json()
      const { books } = await (await fetch('/api/v2/reading', { headers: { 'X-Library-Account': String(state.viewerId) } })).json()
      return Object.fromEntries(books.map(({ id, removed, book, marksTag }) => [id, { removed, spread: book?.spread ?? 0, flags: book?.bookmarks?.length ?? 0, notes: !!marksTag }]))
    })
  }

  async account(id, isSo, ms = STEP_MS) {
    const end = Date.now() + ms
    let saved = null
    while (Date.now() < end) {
      saved = (await this.records())[id]
      if (saved && isSo(saved)) return []
      await wait(500)
    }
    return [`the account has ${JSON.stringify(saved)}`]
  }

  async picture(name) {
    if (!pictures) return
    mkdirSync(pictures, { recursive: true })
    const { data } = await this.send('Page.captureScreenshot', { format: 'png' })
    writeFileSync(join(pictures, `${name}.png`), Buffer.from(data, 'base64'))
  }

  async see(name) {
    const { data } = await this.send('Page.captureScreenshot', { format: 'png' })
    if (pictures) {
      mkdirSync(pictures, { recursive: true })
      writeFileSync(join(pictures, `${name}.png`), Buffer.from(data, 'base64'))
    }
    await this.run(async (data) => {
      const picture = new Image()
      picture.src = `data:image/png;base64,${data}`
      await picture.decode()
      const { width, height } = picture
      const drawing = Object.assign(document.createElement('canvas'), { width, height }).getContext('2d', { willReadFrequently: true })
      drawing.drawImage(picture, 0, 0)
      const { data: seen } = drawing.getImageData(0, 0, width, height)
      window.seenAt = (x, y) => { const at = 4 * (Math.min(height - 1, Math.max(0, Math.round(y))) * width + Math.min(width - 1, Math.max(0, Math.round(x)))); return [...seen.subarray(at, at + 3)] }
      window.dimParts = (inner, left, top, within, least) => {
        const linear = (value) => (value / 255 <= 0.04045 ? value / 255 / 12.92 : ((value / 255 + 0.055) / 1.055) ** 2.4)
        const bright = ([r, g, b]) => 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
        const contrast = (a, b) => { const [high, low] = [bright(a), bright(b)].sort((one, other) => other - one); return (high + 0.05) / (low + 0.05) }
        const words = inner.createTreeWalker(inner.body, window.NodeFilter.SHOW_TEXT)
        const parts = [...inner.querySelectorAll('svg')].filter((el) => el.querySelector('path, circle, rect')).map((el) => ['icon', el.querySelector('path, circle, rect'), el.getBoundingClientRect(), el.closest('button')?.ariaLabel])
        while (words.nextNode()) {
          const range = inner.createRange()
          range.selectNodeContents(words.currentNode)
          if (/\w/.test(words.currentNode.data)) parts.push(['text', words.currentNode.parentElement, range.getClientRects()[0], words.currentNode.data.trim()])
        }
        return parts.filter(([, el, box]) => {
          if (!box?.width || !el.closest(within) || el.closest('[hidden], :disabled, .cover, .visually-hidden') || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false
          if (top + box.bottom > height || top + box.top < 0) return false
          const pop = el.closest('.pop')?.getBoundingClientRect()
          return !pop || (box.top > pop.top && box.bottom < pop.bottom)
        }).flatMap(([kind, el, box, name]) => {
          const { color, stroke, fill } = inner.defaultView.getComputedStyle(el)
          const [red, green, blue, alpha] = window.colorOf(kind === 'text' ? color : stroke === 'none' ? fill : stroke)
          const across = Array.from({ length: Math.ceil(box.width) }, (_, k) => k)
          const ring = across.flatMap((k) => [window.seenAt(left + box.left + k, top + box.top), window.seenAt(left + box.left + k, top + box.bottom)]).sort((one, other) => bright(one) - bright(other))
          const lowest = Math.min(...[0.2, 0.8].map((share) => ring[Math.floor(share * (ring.length - 1))]).map((behind) => contrast([red, green, blue].map((value, k) => value * alpha + behind[k] * (1 - alpha)), behind)))
          return lowest < least[kind] ? [`“${name}” has a contrast of ${lowest.toFixed(1)}`] : []
        })
      }
      window.colorOf = (color) => { drawing.clearRect(0, 0, 1, 1); drawing.fillStyle = color; drawing.fillRect(0, 0, 1, 1); const [r, g, b, alpha] = drawing.getImageData(0, 0, 1, 1).data; return [r, g, b, alpha / 255] }
    }, data)
  }

  rest() { return this.send('Page.navigate', { url: 'about:blank' }) }

  close() { return send('Target.disposeBrowserContext', { browserContextId: this.context }) }
}

const same = (what, is, wanted) => (JSON.stringify(is) === JSON.stringify(wanted) ? [] : [`${what} is ${JSON.stringify(is)}, not ${JSON.stringify(wanted)}`])
const is = (what, truth) => (truth ? [] : [what])

const LOOK = {
  light: { '--accent': 'rgb(10, 108, 255)', '--panel': 'rgb(252, 252, 253)' },
  dark: { '--accent': 'rgb(50, 145, 255)' },
  '.cap': { 'background-color': 'rgba(0, 0, 0, 0)', 'border-top-left-radius': '23px' },
  '#tray': { 'background-color': 'rgba(0, 0, 0, 0)', 'border-top-left-radius': '31px' },
  '[data-tone="dark"] .cap': { 'background-color': 'rgba(0, 0, 0, 0.004)', 'border-top-left-radius': '23px' },
  '[data-tone="dark"] #tray': { 'background-color': 'rgba(0, 0, 0, 0.004)', 'border-top-left-radius': '31px' },
  '#rb-pages': { 'font-size': '15px', 'font-weight': '500' },
  '#panel': { 'backdrop-filter': 'blur(30px) saturate(1.8) brightness(1)', 'border-top-left-radius': '28px' },
  '#light-pop': { 'backdrop-filter': 'blur(30px) saturate(1.8) brightness(1)', 'border-top-left-radius': '24px' },
}
const looks = async (page, ...parts) => Object.entries(await page.inside((window, _folio, parts) => Object.fromEntries(parts.map(([part, wanted]) => {
  const el = /^\w/.test(part) ? window.document.body : [...window.document.querySelectorAll(part)].find((el) => el.checkVisibility())
  const style = el && window.getComputedStyle(el)
  return [part, Object.keys(wanted).map((name) => (style ? style.getPropertyValue(name).trim() : 'not on the screen'))]
})), parts.map((part) => [part, LOOK[part]]))).flatMap(([part, found]) => Object.entries(LOOK[part]).flatMap(([name, wanted], k) => same(`${name} of ${part}`, found[k], wanted)))

const GLASS = '.cap, #tray, #bar-name, #panel-close, .switch, .tick, input[type="range"]'
const inGlass = (page, within, glass = GLASS) => page.none((window, folio, within, glass) => {
  const { document } = window
  const isDrawn = (canvas) => canvas.width > 1 && canvas.height > 1 && canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.some((value) => value > 0)
  const isThere = (el) => { const { top, bottom } = el.getBoundingClientRect(); return el.checkVisibility() && bottom > 0 && top < window.innerHeight }
  const hasGlass = (el) => [...(el.matches('input') ? el.parentElement : el).children].some((child) => child.tagName === 'CANVAS' && isDrawn(child))
  folio.ui.pokeChrome()
  const parts = [...document.querySelectorAll(within)].flatMap((part) => [part, ...part.querySelectorAll(glass)]).filter((el) => el.matches(glass) && isThere(el))
  const wrong = parts.filter((el) => !hasGlass(el)).map((el) => `${el.id || el.dataset.k || el.className || el.type} is not drawn in glass`)
  if (!parts.length) wrong.push(`nothing in ${within} takes glass`)
  if (![...document.querySelectorAll('#library .behind')].some(isDrawn)) wrong.push('the glass does not show the page behind it')
  return wrong
}, { ms: SLOW_MS, values: [within, glass] })

const tooBig = (page, part) => page.inside((window, _folio, part) => {
  const whole = window.document.querySelector(part)
  const body = whole.querySelector('.panel-body') ?? whole
  const wrong = body.scrollWidth > body.clientWidth ? [`${part} can be moved sideways`] : []
  return body === whole && whole.scrollHeight > whole.clientHeight ? [...wrong, `${part} scrolls although everything fits`] : wrong
}, part)

const pageGlass = async (page) => {
  const look = () => [...document.querySelectorAll('.gh [data-glass-host], .nook [data-glass-host]')].filter((el) => { const { top, bottom } = el.getBoundingClientRect(); return el.checkVisibility() && bottom > 0 && top < innerHeight }).filter((el) => ![...el.querySelectorAll('canvas')].some((canvas) => canvas.width > 1)).map((el) => `${el.ariaLabel || el.className.slice(0, 40)} is not drawn in glass`)
  const end = Date.now() + SLOW_MS
  let left = await page.run(look)
  while (left.length && Date.now() < end) {
    await wait(LOOK_AGAIN_MS)
    left = await page.run(look)
  }
  return left
}
const fitsThePage = (page) => page.run(() => {
  const { clientWidth, scrollWidth } = document.documentElement
  const outside = [...document.querySelectorAll('.nook :is(a, button, h1, h2, p, span, input)')].filter((el) => el.checkVisibility() && !el.closest('.finder__tabs')).filter((el) => { const { left, right, width } = el.getBoundingClientRect(); return width > 1 && (left < -1 || right > clientWidth + 1) })
  return [...(scrollWidth > clientWidth ? ['the page can be moved sideways'] : []), ...outside.map((el) => `${el.className || el.tagName} is outside the screen`)]
})

const BARS = '#bar > .cap, #bar-name, #finder, #tray, #tray-mini, #flag-tip, #toast'
const oldPictures = (page) => page.none((window, folio, bars) => {
  const { document } = window
  folio.draw()
  const glass = [...document.querySelectorAll(bars)].filter((el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true })).map((el) => el.getBoundingClientRect())
  const isUsed = ({ left, top, right, bottom }) => glass.some((box) => box.left >= left && box.right <= right && box.top >= top && box.bottom <= bottom)
  const pictures = [...document.querySelectorAll('.behind')].filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect())
  return pictures.filter((box) => !isUsed(box)).map(({ left, top }) => `an old picture of the page stands behind the glass at ${left}, ${top}`)
}, { values: [BARS] })

const strangers = (page) => page.inside((window, _folio, known, places) => {
  const shown = [...window.document.querySelectorAll('button, input, select, textarea, a, summary, [role="button"], [contenteditable]')].filter((el) => el.checkVisibility())
  const parts = [...window.document.body.children].filter((el) => el.checkVisibility() && !places.includes(el.id))
  return [...shown.filter((el) => !el.matches(known)), ...parts].map((el) => `${el.outerHTML.slice(0, 90)} is on the screen but not on our list`)
}, CONTROLS.join(','), PARTS)
const letters = (page, within) => page.inside((window, _folio, within) => {
  const walk = window.document.createTreeWalker(window.document.body, window.NodeFilter.SHOW_TEXT)
  const wrong = new Set()
  for (let text = walk.nextNode(); text; text = walk.nextNode()) {
    const el = text.parentElement
    if (!text.data.trim() || !el.closest(within) || !el.checkVisibility() || /^(STYLE|SCRIPT)$/.test(el.tagName)) continue
    const family = window.getComputedStyle(el).fontFamily
    if (!family.startsWith('"Geist Variable"')) wrong.add(`“${text.data.trim().slice(0, 24)}” is set in ${family.slice(0, 40)}`)
  }
  return [...wrong]
}, within)

const isOpen = (page, part) => page.until(`${part} at rest`, (window, _folio, part) => {
  const el = window.document.querySelector(part)
  return el.checkVisibility() && !el.getAnimations().length
}, { ms: SLOW_MS, inside: true, values: [part] })
const atRest = (page) => page.until('the end of the jump', (_window, { reader }) => !reader.fan && !reader.flights.length, { ms: SLOW_MS, inside: true })
const isPainted = (page) => page.until('the last frame of the book', (_window, folio) => folio.dirty === 0, { ms: SLOW_MS, inside: true })
const inTheOriginal = (page) => page.until('the book in its own language', (_window, { translation }) => {
  if (!translation.isHere()) return false
  if (translation.isWanted()) translation.toggle(false)
  return !translation.isWanted()
}, { ms: SLOW_MS, inside: true })

async function desktop() {
  const page = await Page.open({ still: false })
  const { pdf, epub, txt } = items
  const opened = await check('one click on Read opens a PDF', async () => {
    await page.visit(`/item/${pdf.id}`)
    await page.tap('the button Read', () => [...document.querySelectorAll('a')].find((a) => a.textContent.trim() === 'Read'))
    await page.until('the cover', () => !!document.querySelector('.reader[data-shown]'), { ms: 5000 })
    await page.reading(pdf.id)
    await page.scheme('light')
    return [same('the address', await page.run(() => location.pathname), `/read/${pdf.id}`), same('the title', await page.inside((window) => window.document.getElementById('bar-name').textContent), pdf.title)]
  })
  if (!opened) return page.close()
  await check('the bars are our glass', async () => {
    const plain = await inGlass(page, '#bar, #tray')
    await page.picture('pdf')
    return [plain, await looks(page, 'light', '.cap', '#tray', '#rb-pages'), await letters(page, '#bar, #tray'), await strangers(page)]
  })
  await check('our look stays, however hard the engine insists on its own', async () => {
    await page.inside((window, folio) => {
      const loud = '{ border-radius: 1px !important; font: 700 40px "Made Up" !important; -webkit-backdrop-filter: none !important; backdrop-filter: none !important; background: red !important }'
      const names = ':is(html, body):is(html, body) { --ui: "Made Up" !important; --accent: red !important; --panel: red !important; --glass: red !important }'
      const many = ':is(html, body, .cap, #tray, #rb-pages, #panel, #bar-name)'
      window.document.head.insertAdjacentHTML('beforeend', `<style id="loud">@layer engine { ${many}${many}${many} ${loud} ${names} } ${many}${many} ${loud} ${names}</style>`)
      window.document.getElementById('tray').style.setProperty('border-radius', '2px')
      folio.ui.openSettings()
    })
    await wait(300)
    await page.picture('loud')
    const wrong = [...await looks(page, 'light', '.cap', '#tray', '#rb-pages', '#panel'), ...await letters(page, '#bar, #tray, #panel .line, #panel h3')]
    await page.inside((window, folio) => { window.document.getElementById('loud').remove(); window.document.getElementById('tray').style.removeProperty('border-radius'); folio.ui.closePanel() })
    return wrong
  })
  await check('a control that is not on our list stays hidden', () => page.inside(async (window, folio) => {
    folio.ui.openSettings()
    window.document.querySelector('[data-pane="app"]').insertAdjacentHTML('beforeend', '<section id="made-up"><h3>New</h3><div class="line"><span>New</span><button type="button" class="switch"></button></div></section>')
    window.document.body.insertAdjacentHTML('beforeend', '<div id="news">New</div>')
    await new Promise((done) => { setTimeout(done, 50) })
    const wrong = ['made-up', 'news'].filter((id) => window.document.getElementById(id).checkVisibility())
    for (const id of ['made-up', 'news']) window.document.getElementById(id).remove()
    folio.ui.closePanel()
    return wrong
  }))
  await check('an arrow key turns the page', async () => {
    await page.key('ArrowRight', 'ArrowRight', 39)
    return is('the next page did not come', await page.until('the next page', (_window, folio) => folio.reader.meta.spread > 0, { ms: SLOW_MS, inside: true }))
  })
  await check('the highlighter leaves a mark', async () => {
    await page.key('h', 'KeyH', 72)
    await page.until('the highlighter', (window) => window.document.getElementById('rb-yellow').getAttribute('aria-pressed') === 'true', { inside: true })
    await page.drag([620, 300], [800, 300])
    await page.until('the mark', (_window, folio) => folio.reader.ink.marks.size > 0, { inside: true })
    await page.picture('mark')
    await page.key('h', 'KeyH', 72)
    return []
  })
  await check('the pen makes a rough circle round and a held box straight, and undo brings back what was drawn', async () => {
    const rough = Array.from({ length: 50 }, (_, k) => { const at = (k / 48) * 2 * Math.PI; const far = 70 + 5 * Math.sin(3 * at); return [720 + far * Math.cos(at), 520 + far * Math.sin(at)] })
    const corners = [[600, 330], [800, 336], [794, 410], [604, 404], [601, 333]]
    const box = corners.slice(1).flatMap((to, k) => Array.from({ length: 14 }, (_, i) => corners[k].map((at, side) => at + ((to[side] - at) * i) / 13 + 1.5 * Math.sin(i))))
    const last = () => page.inside((_window, { reader }) => {
      const { pts } = [...reader.ink.marks.values()].flat().at(-1) ?? { pts: [0, 0] }
      const [xs, ys] = [0, 1].map((side) => pts.filter((_, k) => k % 2 === side).map((at) => (side ? at / reader.ink.aspect : at)))
      const middle = [xs, ys].map((list) => (Math.min(...list) + Math.max(...list)) / 2)
      const far = xs.map((x, k) => Math.hypot(x - middle[0], ys[k] - middle[1]))
      const onSide = xs.filter((x, k) => [[x, xs], [ys[k], ys]].some(([at, list]) => Math.min(at - Math.min(...list), Math.max(...list) - at) < 0.001)).length
      return { count: [...reader.ink.marks.values()].flat().length, uneven: (Math.max(...far) - Math.min(...far)) / Math.max(...far), onSide: onSide / xs.length }
    })
    const wrong = []
    await page.inside((_window, folio) => folio.reader.setTool('pen'))
    const { count } = await last()
    await page.draw(rough)
    const round = await last()
    await page.inside((_window, folio) => folio.reader.undo())
    const drawn = await last()
    await page.inside((_window, folio) => folio.reader.undo(true))
    if (round.uneven > 0.03) wrong.push(`the circle is not round (${round.uneven.toFixed(3)})`)
    if (drawn.uneven < 0.05 || drawn.count !== round.count) wrong.push(`undo does not bring back what was drawn (${JSON.stringify(drawn)})`)
    await page.draw(box, 900)
    const straight = await last()
    await page.picture('pen')
    if (straight.onSide < 0.99) wrong.push(`the box is not straight (${straight.onSide.toFixed(2)})`)
    for (let k = 0; k < 4; k += 1) await page.inside((_window, folio) => folio.reader.undo())
    if ((await last()).count !== count) wrong.push('undo leaves something behind')
    await page.inside((_window, folio) => folio.reader.setTool('pen'))
    return wrong
  })
  await check('the controls stand in our places, the tool in hand has no sign, and a tap with the pen makes a dot', async () => {
    const count = () => page.inside((_window, { reader }) => [...reader.ink.marks.values()].flat().length)
    await page.inside((_window, { reader }) => { if (reader.tool !== 'pen') reader.setTool('pen') })
    const wrong = await page.inside((window) => {
      const { document } = window
      const places = { 'rb-bookmark': '#bar .cap', 'rb-back': '.tray-pages' }
      const away = Object.entries(places).filter(([id, place]) => !document.getElementById(id).closest(place)).map(([id, place]) => `${id} is not in ${place}`)
      return window.getComputedStyle(document.getElementById('rb-pen'), '::after').content === 'none' ? away : [...away, 'the pen has a sign']
    })
    const before = await count()
    await page.draw([[700, 420]])
    const after = await count()
    await page.inside((_window, { reader }) => { if (reader.ink.undoStack.length) reader.undo(); if (reader.tool === 'pen') reader.setTool('pen') })
    return [wrong, same('marks after a tap', after, before + 1)]
  })
  await check('each tool stands in the tray in its ink, pen and eraser are the pointer of a mouse, and a strip or a highlighter that rests is a plain pointer', async () => {
    const wrong = []
    await page.inside((_window, folio) => folio.ui.pokeChrome())
    const tools = await page.inside((_window, folio) => folio.ui.tools.map((button) => button.dataset.tool))
    if (tools.length < 6) wrong.push(`only ${tools.length} tools`)
    const pointer = () => page.inside((window) => window.getComputedStyle(window.document.getElementById('stage')).cursor.length)
    let far = 0
    const stir = () => page.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 640 + (far += 4), y: 300 })
    for (const tool of tools) {
      await page.inside((_window, { reader }, tool) => { if (reader.tool !== tool) reader.setTool(tool) }, tool)
      await stir()
      const seen = await page.inside((window, _folio, tool) => {
        const { document } = window
        const at = document.querySelector(`#tray [data-tool="${tool}"] .tool`)
        const [place, small, stage, nib] = [at, ...['#tray-mini .tool', '#stage', '#nib'].map((part) => document.querySelector(part))].map((part) => window.getComputedStyle(part))
        const box = at.getBoundingClientRect()
        const bar = document.getElementById('tray').getBoundingClientRect()
        return { place: place.backgroundImage.slice(0, 24), small: small.backgroundImage === place.backgroundImage, pointer: /^(-webkit-)?image-set\(url\("data:image\/png/.test(stage.cursor) ? 'picture' : stage.cursor, mark: nib.backgroundImage.slice(0, 4), inside: box.top >= bar.top, old: document.querySelectorAll('.tray-tools canvas').length }
      }, tool)
      wrong.push(...same(tool, JSON.stringify(seen), JSON.stringify({ place: 'url("data:image/svg+xml,', small: true, pointer: tool === 'strip' ? 'default' : 'picture', mark: tool === 'strip' ? 'none' : 'url(', inside: true, old: 0 })))
    }
    await page.inside((_window, { reader }) => { if (reader.tool !== 'pen') reader.setTool('pen') })
    const end = Date.now() + SLOW_MS
    let held = 0
    while (held < 1500 && Date.now() < end) { await stir(); held = await pointer() }
    if (held < 1500) wrong.push('the pen is not at the pointer')
    const rests = await page.until('the mark of a mouse that rests', (window, _folio, held) => { const { length } = window.getComputedStyle(window.document.getElementById('stage')).cursor; return length < held / 3 && length }, { ms: SLOW_MS, inside: true, values: [held] })
    await stir()
    if (await pointer() <= rests) wrong.push('the pen does not come back')
    await page.inside((_window, { reader }) => { reader.setTool('yellow') })
    await stir()
    await page.until('a plain pointer for a highlighter that rests', (window) => window.getComputedStyle(window.document.getElementById('stage')).cursor === 'default', { ms: SLOW_MS, inside: true })
    await page.inside((_window, { reader }) => { reader.setTool('pen') })
    await page.picture('tools')
    await page.inside((_window, { reader }) => { reader.setTool('pen'); reader.setTool('pen') })
    return wrong
  })
  await check('a stylus writes without a tool chosen before, and its button erases', async () => {
    const count = () => page.inside((_window, { reader }) => [...reader.ink.marks.values()].flat().length)
    const write = async (path, button, buttons) => {
      const say = (type, [x, y], more) => page.send('Input.dispatchMouseEvent', { type, x, y, button, pointerType: 'pen', force: 0.4, ...more })
      await say('mousePressed', path[0], { buttons, clickCount: 1 })
      for (const point of path.slice(1)) await say('mouseMoved', point, { buttons })
      await say('mouseReleased', path.at(-1), { clickCount: 1 })
    }
    const before = await count()
    await write(Array.from({ length: 30 }, (_, k) => [600 + 6 * k, 460 + 25 * Math.sin(k / 5)]), 'left', 1)
    const written = await count()
    const tool = await page.inside((_window, folio) => folio.reader.tool)
    await write(Array.from({ length: 12 }, (_, k) => [690, 400 + 10 * k]), 'right', 2)
    const left = await count()
    await page.inside((_window, { reader }) => reader.setTool(reader.tool))
    return [same('strokes', written, before + 1), same('the tool', tool, 'pen'), same('strokes after the eraser', left, before)]
  })
  await check('the right button of a mouse erases with each tool and without one, and turns no page', async () => {
    const see = () => page.inside((_window, { reader }) => [[...reader.ink.marks.values()].flat().length, reader.tool, JSON.stringify(reader.spreadPages())])
    const hold = (tool) => page.inside((_window, { reader }, tool) => { if (reader.tool !== tool) reader.setTool(tool ?? reader.tool) }, tool)
    const before = await see()
    const wrong = []
    for (const tool of ['pen', null]) {
      await hold('pen')
      await page.draw(Array.from({ length: 30 }, (_, k) => [600 + 6 * k, 460 + 25 * Math.sin(k / 5)]))
      await hold(tool)
      wrong.push(...same('a line', (await see())[0], before[0] + 1))
      await page.draw([[690, 400], [690, 520]], 0, 'right')
      const [left, held, pages] = await see()
      wrong.push(...same(`strokes after the right button with ${tool}`, left, before[0]), ...same('the tool', held, tool), ...same('the pages', pages, before[2]))
    }
    return wrong
  })
  await check('strips lie on their lines and stand out at the edge, Remove takes one off, its label closes, and undo brings it back', async () => {
    const wrong = []
    const label = (what, isShown) => page.until(what, (window, _folio, isShown) => (window.getComputedStyle(window.document.getElementById('flag-tip')).display !== 'none') === isShown, { inside: true, values: [isShown] })
    const offer = async () => {
      await page.draw([await page.onLine(3, 0.4)])
      await label('Remove beside the strip', true)
    }
    const remove = async () => {
      await page.until('the label at rest', async (window) => {
        const place = () => { const el = window.document.getElementById('flag-tip'); const { left, top, width } = el.getBoundingClientRect(); return el.checkVisibility() && width ? `${left} ${top} ${width}` : null }
        const before = place()
        await new Promise((done) => { setTimeout(done, 250) })
        return before !== null && place() === before
      }, { ms: SLOW_MS, inside: true })
      await page.tap('Remove', (window) => window.document.getElementById('flag-tip'), { inside: true })
      await label('the label closes after Remove', false)
    }
    const see = async (what, films, tabs) => {
      const found = await page.until(what, (_window, { reader }, tabs) => reader.tabBoxes().length === tabs, { inside: true, values: [tabs] }).then(() => page.strips())
      wrong.push(...same(what, found.films, films), ...same(`${what}, at the edge`, found.tabs, tabs))
    }
    await page.inside((_window, folio, ms) => { folio.peekMs = ms; folio.reader.setTool('strip') }, SLOW_MS)
    await page.draw([await page.onLine(3, 0.4)])
    await see('a short strip', 'tab', 1)
    await page.drag(await page.onLine(6, 0.02), await page.onLine(8, 0.98))
    await see('a paragraph', 'tab strip strip strip', 2)
    await page.picture('strips')
    await offer()
    await see('a tap on a strip leaves it', 'tab strip strip strip', 2)
    await page.draw([await page.onLine(3, 0.4)])
    await label('a second tap closes the label', false)
    await offer()
    await page.inside((window) => window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    await label('Escape closes the label', false)
    await offer()
    await remove()
    await see('the short strip is off', 'strip strip strip', 1)
    await page.inside((_window, { reader }) => reader.undo())
    await see('undo', 'strip strip strip tab', 2)
    await offer()
    await remove()
    await page.draw([await page.onLine(7, 0.4)])
    await remove()
    await see('all are off', '', 0)
    await page.inside((_window, folio) => { delete folio.peekMs; folio.reader.setTool('strip') })
    return wrong
  })
  await check('Back leads to the page before', async () => {
    await page.inside((_window, folio) => folio.ui.pokeChrome())
    await page.tap('the button Back', (window) => window.document.getElementById('rb-close'), { inside: true })
    await page.until('the page before', (id) => location.pathname === `/item/${id}` && !document.querySelector('.reader[data-shown]'), { values: [pdf.id] })
    return []
  })
  await check('place and mark reach the account', () => page.account(pdf.id, ({ spread, notes }) => spread > 0 && notes))
  await check('an EPUB becomes a book with its chapters', async () => {
    await page.visit(`/read/${epub.id}`)
    await page.reading(epub.id)
    await page.inside((_window, folio) => folio.ui.openBook('contents'))
    await wait(500)
    await page.picture('contents')
    const rows = await page.inside((window) => window.document.querySelectorAll('#panel [data-pane="contents"] li').length)
    return [same('the number of chapters', rows, chapters), await looks(page, '#panel'), await letters(page, '#panel'), await strangers(page)]
  })
  await check('a letter that stands everywhere can be searched for', async () => {
    await page.inside((window, { reader, ui }) => {
      ui.closePanel()
      reader.goToPage(6)
      const lay = reader.ink.setFinds.bind(reader.ink)
      window.rounds = 0
      reader.ink.setFinds = (finds) => { window.rounds += 1; lay(finds) }
      ui.pokeChrome()
    })
    await atRest(page)
    await page.tap('the button for the search', (window) => window.document.getElementById('find-btn'), { inside: true })
    await page.until('the search', (window) => window.document.activeElement.id === 'f-q', { inside: true })
    await page.inside((_window, { reader }) => reader.text.near.clear())
    await page.send('Input.insertText', { text: 'e' })
    await page.until('the marks on the pages', (_window, { reader }) => [...reader.ink.finds.values()].filter((marks) => marks.length > 100).length > 2, { ms: SLOW_MS, inside: true })
    await page.picture('search')
    const found = await letters(page, '#f-finds')
    const [rounds, isOver] = await page.inside((window, { reader, ui }) => {
      delete reader.ink.setFinds
      ui.closePanel()
      ui.pokeChrome()
      return [window.rounds, window.document.getElementById('find-what').checkVisibility()]
    })
    const over = await letters(page, '#finder')
    await page.inside((_window, { reader }) => reader.endSearch())
    return [found, is('the word does not stand over the page', isOver), over, is(`the pages were marked ${rounds} times for one letter`, rounds < 40)]
  })
  await check('the information of a book opens in levels, and the way back leads out', async () => {
    const wrong = []
    await page.inside(async (_window, { reader, ui }) => { await ui.openDetails(reader.meta) })
    await isOpen(page, '#panel')
    const title = () => page.inside((window) => window.document.getElementById('panel-name').textContent)
    const first = await title()
    const ways = await page.inside((window) => [...window.document.querySelectorAll('#panel .ways .way')].filter((el) => el.checkVisibility()).map(({ dataset }) => dataset.way))
    for (const [way, part] of [['cover', '#d-covers'], ['paper', '#pe-book']]) {
      await page.tap(`the way ${way}`, (window, _folio, way) => window.document.querySelector(`#panel [data-way="${way}"]`), { inside: true, values: [way] })
      const { isPart, rows } = await page.until(`the level ${way}`, (window, _folio, part) => { const el = window.document.querySelector(part); return el?.checkVisibility() && { isPart: true, rows: [...window.document.querySelectorAll('#panel .way')].filter((row) => row.checkVisibility()).length } }, { inside: true, values: [part] })
      await page.picture(`details-${way}`)
      wrong.push(is(`${way} is not alone`, isPart && !rows), await strangers(page), await letters(page, '#panel'), await inGlass(page, '#panel'), await tooBig(page, '#panel'))
      await page.tap('the way back', (window) => window.document.getElementById('panel-back'), { inside: true })
      await page.until('the first level', (window) => window.document.querySelector('#panel .ways')?.checkVisibility() && window.document.getElementById('panel-back').hidden, { inside: true })
    }
    await page.inside((_window, { ui }) => ui.closePanel())
    return [...wrong, same('the title', await title(), first), same('the ways', ways, ['library', 'cover', 'paper', 'type'])]
  })
  await check('each panel of a book has our look and our controls', async () => {
    const wrong = []
    for (const [open, part] of [['openType', '#panel'], ['openDetails', '#panel'], ['toggleLightPop', '#light-pop'], ['toggleGoto', '#goto']]) {
      await page.inside(async (_window, folio, open, isPanel) => { folio.ui.closePanel(); folio.ui.closePopovers(); await folio.ui[open](isPanel ? folio.reader.meta : true) }, open, part === '#panel')
      await wait(400)
      await page.picture(open)
      wrong.push(...is(`${open} shows nothing`, await page.inside((window, _folio, part) => window.document.querySelector(part).checkVisibility(), part)))
      wrong.push(...await strangers(page), ...await letters(page, part), ...await inGlass(page, part), ...await tooBig(page, part))
      if (open === 'toggleLightPop') wrong.push(...await looks(page, '#light-pop'))
      if (open === 'openDetails') wrong.push(...is('“Show in library” is missing', await page.inside((window) => /Show in library/.test(window.document.getElementById('panel').textContent))))
    }
    await page.inside((_window, folio) => { folio.ui.closePanel(); folio.ui.closePopovers() })
    return wrong
  })
  await check('a message leaves nothing behind in the glass', async () => {
    await page.inside((_window, { ui }) => { ui.pokeChrome(); ui.toast('Copied', 600_000) })
    await page.until('the glass of the message', (window) => {
      const box = window.document.getElementById('toast').getBoundingClientRect()
      return [...window.document.querySelectorAll('.behind')].some((el) => { const at = el.getBoundingClientRect(); return at.left < box.left && at.right > box.right && at.top < box.top && at.bottom > box.bottom })
    }, { inside: true })
    await page.inside((_window, { ui }) => ui.toast('Copied', 1))
    await page.until('the end of the message', (window) => !window.document.getElementById('toast').checkVisibility({ opacityProperty: true }), { inside: true })
    return oldPictures(page)
  })
  await check('the lens stands on the choice', async () => {
    await page.inside((window, { ui }) => { ui.closePopovers(); ui.toggleLightPop(true); window.document.querySelector('#lp-lights .pic').click() })
    await isOpen(page, '#light-pop')
    const choice = (window, _folio, nth) => [...window.document.querySelectorAll('#light-pop .seg')].find((el) => el.checkVisibility())?.querySelectorAll('[role="radio"]')[nth]
    await page.tap('the last choice', choice, { inside: true, values: [3] })
    const wrong = await page.none((window) => {
      const group = [...window.document.querySelectorAll('#light-pop .seg')].find((el) => el.checkVisibility())
      const [chosen, ...more] = group.querySelectorAll('.chosen')
      const isOn = chosen?.closest('[role="radio"]')?.getAttribute('aria-checked') === 'true'
      return isOn && !more.length && [...group.children].some((el) => el.tagName === 'CANVAS') ? [] : ['the lens is not on the choice']
    })
    await page.picture('lens')
    await page.inside((window, { ui }) => { window.document.querySelector('#lp-lights .pic').click(); ui.closePopovers() })
    return wrong
  })
  await check('the switches and sliders are our glass, and work', async () => {
    const kinds = () => page.inside((window) => [...window.document.querySelectorAll('#ty-more .switch')].map((el) => el.getAttribute('aria-checked')))
    const turned = (what, before, after) => is(`${what} did not turn one switch once`, after.filter((on, k) => on !== before[k]).length === 1)
    await page.inside((window, { ui }) => { ui.openType(); window.document.getElementById('ty-more').open = true })
    await isOpen(page, '#panel')
    const plain = await inGlass(page, '#panel')
    await page.picture('type')
    const start = await kinds()
    await page.inside((window, { ui }, ms) => {
      const set = ui.setType.bind(ui)
      ui.setType = (patch) => {
        delete ui.setType
        const end = window.performance.now() + ms
        while (window.performance.now() < end);
        return set(patch)
      }
    }, SLOW_ANSWER_MS)
    await page.tap('a switch', (window) => { const el = window.document.querySelector('#ty-more .switch'); el.scrollIntoView({ block: 'center' }); return el }, { inside: true })
    await page.until('the switch', (window, _folio, was) => window.document.querySelector('#ty-more .switch').getAttribute('aria-checked') !== was, { inside: true, values: [start[0]] })
    await wait(600)
    const tapped = await kinds()
    await page.key('Tab', 'Tab', 9)
    const spread = await page.inside((window, { reader }) => { window.document.querySelector('#ty-more .switch').focus(); return reader.meta.spread })
    await page.key(' ', 'Space', 32)
    await page.until('the switch by key', (window, _folio, was) => window.document.querySelector('#ty-more .switch').getAttribute('aria-checked') === was, { inside: true, values: [start[0]] })
    const pressed = await kinds()
    const beside = await page.inside((window) => [...window.document.querySelectorAll('#panel input[type="range"]')].filter((el) => el.checkVisibility()).filter((el) => {
      const [own, rail] = [el, el.parentElement].map((part) => part.getBoundingClientRect())
      return Math.abs(own.left - rail.left) > 1 || Math.abs(own.right - rail.right) > 1
    }).map((el) => `the glass of ${el.dataset.k} is beside the slider`))
    const left = await page.inside((window, { reader, ui }) => { ui.closePanel(); return reader.meta.spread })
    return [plain, turned('a tap', start, tapped), turned('Space', tapped, pressed), same('the page after Space', left, spread), beside]
  })
  await check('a text becomes a book', async () => {
    await page.visit(`/read/${txt.id}`)
    await page.reading(txt.id)
    return [same('the title', await page.inside((window) => window.document.getElementById('bar-name').textContent), txt.title)]
  })
  await check('the flag sets a bookmark and says so, and a reload keeps it', async () => {
    const press = async (words) => {
      await page.inside((_window, { ui }) => ui.pokeChrome())
      await page.tap('the flag', (window) => window.document.getElementById('rb-bookmark'), { inside: true })
      await page.until(`the message “${words}”`, (window, _folio, words) => new RegExp(words).test(window.document.getElementById('toast').textContent), { inside: true, values: [words] })
      return page.inside((window) => window.document.getElementById('rb-bookmark').getAttribute('aria-pressed'))
    }
    const pressed = [await press('Bookmark added'), await press('Bookmark removed'), await press('Bookmark added')]
    await page.until('the ribbon on the page', (_window, { reader }) => {
      const [mark, ...others] = reader.flagMeshes.values()
      const { position } = mark?.userData.ribbon?.ribbon.mesh.geometry.attributes ?? {}
      return !others.length && mark?.visible && !mark.material.visible && position?.array.some(Boolean) && position.array.every(Number.isFinite)
    }, { inside: true })
    await page.picture('bookmarked')
    const saved = await page.account(txt.id, ({ flags }) => flags === 1)
    await page.visit(`/read/${txt.id}`)
    await page.reading(txt.id)
    const later = await page.inside((window) => window.document.getElementById('rb-bookmark').getAttribute('aria-pressed'))
    return [same('the flag', pressed, ['true', 'false', 'true']), saved, same('the flag after a reload', later, 'true')]
  })
  const shelved = () => page.run(() => [...document.querySelectorAll('.stand .cover')].map((el) => el.innerText.replace(/\s*\n\s*/g, ' / ')).sort())
  await check('the tab Reading shows the books that were read, in our own glass', async () => {
    await page.run(() => document.querySelector('a[href="/read"]').click())
    await page.shelf(3)
    await wait(900)
    await page.picture('shelf')
    const bar = await page.run(() => { const el = document.querySelector('.finder__tabs'); el.scrollTo(40, 40); return [el.scrollLeft, el.scrollTop] })
    return [same('the filter bar after a scroll', bar, [0, 0]), same('the shelf', await shelved(), [pdf, epub, txt].map(({ title, author }) => `${title} / ${author}`).sort()), await pageGlass(page), await fitsThePage(page)]
  })
  await check('the group Bookmarked shows its books alone, and a bookmark opens its page', async () => {
    await page.tap('the group Bookmarked', () => [...document.querySelectorAll('.finder__tabs [role="radio"], .finder__tabs label, .finder__tabs button')].find((el) => /^Bookmarked/.test(el.innerText)))
    await page.until('one book', () => document.querySelectorAll('.stand .cover').length === 1)
    const found = await shelved()
    await page.picture('shelf-bookmarked')
    await page.tap('the group All', () => [...document.querySelectorAll('.finder__tabs [role="radio"], .finder__tabs label, .finder__tabs button')].find((el) => /^All/.test(el.innerText)))
    await page.shelf(3)
    await page.tap('the bookmark', () => document.querySelector('.now button.line__mark'))
    await page.reading(txt.id)
    await atRest(page)
    const flag = await page.inside((window) => window.document.getElementById('rb-bookmark').getAttribute('aria-pressed'))
    await page.run(() => history.back())
    await page.shelf(3)
    return [same('the books', found, [`${txt.title} / ${txt.author}`]), same('the flag on the page', flag, 'true')]
  })
  await check('the shelf names the page that the reader shows, and the book opens there', async () => {
    const named = await page.run((title) => [...document.querySelectorAll('.stand')].find((el) => el.innerText.includes(title)).querySelector('.stand__page').textContent.split(' of ')[0], pdf.title)
    await page.tap('the book', (title) => { const el = [...document.querySelectorAll('.stand .cover')].find((el) => el.innerText.includes(title)); el.scrollIntoView({ block: 'center' }); return el }, { values: [pdf.title] })
    await page.reading(pdf.id)
    await atRest(page)
    return same('the page', await page.inside((_window, { reader }) => reader.pageName(reader.pageHere())), named)
  })
  await check('the reader follows the dark look', async () => {
    await page.scheme('dark')
    await page.until('the dark room', (window) => window.document.body.dataset.theme === 'dark', { inside: true })
    const plain = await inGlass(page, '#bar, #tray')
    await page.until('the dark glass', ({ document }) => document.getElementById('tray').dataset.glassTone === 'dark' && !('turning' in document.body.dataset), { inside: true })
    await page.picture('dark')
    return [plain, await looks(page, 'dark', '[data-tone="dark"] .cap', '[data-tone="dark"] #tray')]
  })
  await check('a removed book can come back, and leaves the account when the notice is gone', async () => {
    const remove = async () => {
      await page.tap('the three dots', (title) => [...document.querySelectorAll('.stand')].find((el) => el.innerText.includes(title)).querySelector('.more'), { values: [txt.title] })
      await page.until('the menu at rest', () => { const list = document.querySelector('[role="menu"]'); return list && !list.closest('[inert]') && !document.querySelector('[data-glass-popup]').getAnimations().length })
      await wait(400)
      await page.tap('Remove from Reading', () => [...document.querySelectorAll('[role="menuitem"]')].find((el) => el.textContent === 'Remove from Reading'))
      await page.until('the book leaves the shelf', () => document.querySelectorAll('.stand .cover').length === 2)
    }
    await page.run(() => history.back())
    await page.shelf(3)
    await remove()
    await page.tap('Undo', () => [...document.querySelectorAll('button')].find((el) => el.textContent.trim() === 'Undo'))
    await page.shelf(3)
    await wait(600)
    await remove()
    return page.account(txt.id, ({ removed }) => removed)
  })
  tell('no errors on the desktop', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

const pageNow = (page) => page.inside((_window, { reader }) => ({ leaf: reader.s, page: reader.pageHere() }))
const WAYS = {
  'the slider': async (page) => {
    await page.inside((_window, { ui }) => { ui.pokeChrome(); ui.toggleGoto(true) })
    await isOpen(page, '#goto')
    await page.inside((window, { ui }) => {
      const slider = window.document.getElementById('goto-range')
      slider.value = 21
      for (const type of ['input', 'change']) slider.dispatchEvent(new window.Event(type, { bubbles: true }))
      ui.closePopovers()
    })
  },
  'the contents': async (page) => {
    await page.inside((_window, { ui }) => ui.openBook('contents'))
    await isOpen(page, '#panel')
    await page.tap('the last chapter', (window) => [...window.document.querySelectorAll('#panel [data-pane="contents"] li button')].at(-1), { inside: true })
    await page.inside((_window, { ui }) => ui.closePanel())
  },
  'a page number': (page) => page.inside((_window, { reader }) => reader.goToPage(12)),
  'the arrow key': async (page) => {
    await page.inside((window) => window.document.activeElement.blur())
    await page.key('ArrowRight', 'ArrowRight', 39)
  },
}

const dressOf = (page, id) => page.inside((window, { shelf, reader }, id) => {
  const seen = (canvas, across, down) => canvas && [...canvas.getContext('2d').getImageData(Math.floor(canvas.width * across), Math.floor(canvas.height * down), 1, 1).data].slice(0, 3)
  const panel = window.document.getElementById('panel')
  const { look, mats } = shelf.all.get(id)
  const [spine] = panel.querySelectorAll('[data-spine] canvas')
  return {
    wanted: window.parent.libraryReader.item(id).cover?.cloth,
    book: look.cloth, mode: look.coverMode, sides: `#${mats.back.color.getHexString()}`, open: `#${reader.entry.mats.back.color.getHexString()}`,
    cover: panel.querySelector('[data-cover][aria-pressed="true"]')?.dataset.cover, cloth: panel.querySelector('[data-cloth][aria-checked="true"]')?.dataset.cloth,
    from: window.parent.libraryReader.item(id).cover?.url ?? 'print', top: seen(panel.querySelector('#d-cover canvas'), 0.5, 0.9), spine: seen(spine, 0.5, 0.08), record: reader.meta.look,
  }
}, id)
const isNear = (seen, hex, most) => !!seen && [1, 3, 5].every((at, k) => Math.abs(parseInt(hex.slice(at, at + 2), 16) - seen[k]) <= most)
const inDress = (dress, cloth) => [
  ...['book', 'cloth'].map((part) => same(`the colour of the ${part}`, dress[part], cloth)),
  is(`the top cover is ${dress.top}, not ${cloth}`, isNear(dress.top, cloth, 24)), is(`the spine is ${dress.spine}, not ${cloth}`, isNear(dress.spine, cloth, 60)),
].flat()

async function covers() {
  const page = await Page.open()
  const { txt } = items
  const settled = async (what, isSo) => {
    const end = Date.now() + SLOW_MS
    let dress = await dressOf(page, txt.id)
    while (!isSo(dress) && Date.now() < end) { await wait(LOOK_AGAIN_MS); dress = await dressOf(page, txt.id) }
    await page.picture(`covers-${what}`)
    return dress
  }
  const isBound = ({ cloth, spine }) => !!cloth && isNear(spine, cloth, 60)
  const isDressed = (dress) => dress.cover === 'image' && !inDress(dress, dress.wanted).length
  const pick = async (selector) => {
    await page.tap(selector, (window, _folio, selector) => { const el = window.document.querySelector(`#panel ${selector}`); el?.scrollIntoView({ block: 'center' }); return el }, { inside: true, values: [selector] })
    await wait(LIGHT_MS)
  }
  let stored = null
  const opened = await check('the panel of a book without a design has the cover of the shelf', async () => {
    await page.visit(`/read/${txt.id}`)
    await page.reading(txt.id)
    await page.until('the reader that takes a click', () => !document.querySelector('.reader__frame').inert, { ms: SLOW_MS })
    await page.tap('the details', (window) => window.document.getElementById('details-btn'), { inside: true })
    await page.until('the panel', (window) => !!window.document.querySelector('#panel [data-spine] canvas'), { ms: SLOW_MS, inside: true })
    await pick('[data-way="cover"]')
    const dress = await settled('before', (dress) => dress.cover === 'image' && dress.cloth === dress.wanted && isBound(dress))
    stored = dress.record
    return [same('the cover', dress.cover, 'image'), same('the cloth', dress.cloth, dress.wanted), is(`the spine is ${dress.spine}, not ${dress.wanted}`, isNear(dress.spine, dress.wanted, 60))]
  })
  if (!opened && !stored) return page.close()
  for (const [number, name] of [[1, 'a new design'], [2, 'a design that takes its place']]) {
    await check(`${name} goes on the open book, its spine and its panel by itself`, async () => {
      const { wanted: before } = await dressOf(page, txt.id)
      writeFileSync(`${design}-${number}`, '')
      await page.until('the design', (window, _folio, id, before) => window.parent.libraryReader.item(id).cover.cloth !== before, { ms: SLOW_MS, inside: true, values: [txt.id, before] })
      const dress = await settled(`design-${number}`, isDressed)
      return [same('the cover', dress.cover, 'image'), inDress(dress, dress.wanted), same('the record', dress.record, stored)]
    })
  }
  await check('the stamped cover and a cloth stay when a member selects them', async () => {
    const { wanted } = await dressOf(page, txt.id)
    await pick('[data-cover="cloth"]')
    const stamped = await settled('stamped', (dress) => dress.cover === 'cloth' && !inDress(dress, wanted).length)
    await pick('[data-cloth="#1f3a5f"], #panel [data-cloth]:not([aria-checked="true"])')
    const dyed = await settled('dyed', (dress) => dress.cloth !== wanted && !inDress(dress, dress.cloth).length)
    return [same('the cover', [stamped.cover, stamped.mode, dyed.cover], ['cloth', 'cloth', 'cloth']), inDress(stamped, wanted), is('the cloth did not change', dyed.cloth !== wanted), inDress(dyed, dyed.cloth)]
  })
  await check('the cover of the library comes back with its spine', async () => {
    await pick('[data-cover="image"]')
    const dress = await settled('back', isDressed)
    return [same('the cover', dress.cover, 'image'), inDress(dress, dress.wanted), same('the start of the book', dress.record.coverMode, stored.coverMode)]
  })
  await check('a cloth on the cover of the library changes only the spine', async () => {
    const { wanted, top } = await dressOf(page, txt.id)
    await pick('[data-cloth]:not([aria-checked="true"])')
    const dress = await settled('spine', (dress) => dress.cloth !== wanted && isBound(dress) && !same('the top cover', dress.top, top).length)
    return [same('the cover', dress.cover, 'image'), same(`the top cover from ${dress.from}`, dress.top, top), is('the cloth did not change', dress.cloth !== wanted), is(`the spine is ${dress.spine}, not ${dress.cloth}`, isNear(dress.spine, dress.cloth, 60))]
  })
  tell('no errors with new covers', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

async function printedPages() {
  const { printed, epub } = items
  const page = await Page.open()
  const wordsOf = (n) => page.inside((_window, { reader }, n) => new Promise((done) => { const words = reader.text.words(n, ({ str }) => done(str)); if (words) done(words.str) }), n)
  await page.visit(`/read/${printed.id}`)
  await page.reading(printed.id)
  await atRest(page)
  await check('a book with the page numbers of its print uses them, and never in the middle of its text', async () => {
    const found = await page.inside((_window, { reader }) => { const n = reader.nums.page('30'); reader.goToPage(n); return { n, name: reader.pageName(n), before: reader.pageName(n - 1), pages: reader.meta.pages, last: reader.pageName(reader.meta.pages) } })
    await atRest(page)
    await page.picture('printed-pages')
    const text = await wordsOf(found.n)
    const covers = found.name.split('–').map(Number)
    return [is(`${found.name} is not the page with 30`, covers[0] <= 30 && covers.at(-1) >= 30), is(`page 30 begins before ${found.name}`, Number(found.before.split('–').at(-1)) < 30), is('a number stands in the text', !/\p{L} ?\b30\b ?\p{L}/u.test(text)), is('a number stands over or under the text', !/^\s*\d+(?:–\d+)?\s*$/m.test(text))]
  })
  await check('words that are picked up tell their printed page', async () => {
    const found = await page.inside(async (window, { reader }) => {
      const page = reader.nums.page('30')
      const words = await new Promise((done) => { const now = reader.text.words(page, done); if (now) done(now) })
      const lines = words.lines.filter(({ a, b }) => b - a > 30)
      const nameOf = ({ a, b }) => { reader.pick(page, words, a, b - 1); reader.offerPicked(); return window.document.querySelector('[data-ours="quote"]').textContent }
      const names = [nameOf(lines[0]), nameOf(lines.at(-1))]
      reader.dropPicked()
      return { names, all: reader.pageName(page) }
    })
    const [first, last] = [found.all.split('–')[0], found.all.split('–').at(-1)]
    return [same('the first line', found.names[0].split('–')[0], first), same('the last line', found.names[1].split('–').at(-1), last)]
  })
  await check('a book without such numbers keeps its own', async () => {
    await page.visit(`/read/${epub.id}`)
    await page.reading(epub.id)
    const found = await page.inside((window, { reader }) => ({ prints: reader.meta.text.prints, isMarked: window.document.body.hasAttribute('data-prints') }))
    return [same('what the reader found', found, { prints: 0, isMarked: false })]
  })
  await check('words that are picked up without a printed page have no empty button, and each icon is in the middle of its button', async () => {
    const middlePage = await page.inside((_window, { reader }) => { const n = Math.ceil(reader.meta.pages / 2); reader.goToPage(n); return n })
    await atRest(page)
    return page.inside(async (window, { reader }, n) => {
      const words = await new Promise((done) => { const now = reader.text.words(n, done); if (now) done(now) })
      const line = words.lines.find(({ a, b }) => b - a > 3)
      if (!line) return ['the page has no words']
      reader.pick(n, words, line.a, line.b - 1)
      reader.offerPicked()
      const middle = (el) => { const { left, width } = el.getBoundingClientRect(); return left + width / 2 }
      const shown = [...window.document.querySelectorAll('#picked > button')].filter((el) => el.checkVisibility())
      const wrong = shown.filter((el) => Math.abs(middle(el) - middle(el.firstElementChild)) > 0.5).map((el) => `the icon of “${el.ariaLabel}” is not in the middle`)
      if (!shown.length) wrong.push('the bar does not show')
      if (shown.some((el) => el.dataset.ours === 'quote')) wrong.push('the quotation button shows without a page')
      reader.dropPicked()
      return wrong
    }, middlePage)
  })
  tell('no errors in the book with printed numbers', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

async function links() {
  const { linked, linkedPdf } = items
  const page = await Page.open()
  const outside = 'https://example.org/tide?day=1'
  const wordsAt = (words) => page.until(`the words “${words}”`, (_window, { reader }, words) => {
    for (const n of Object.values(reader.spreadPages())) {
      const text = n && reader.text.words(n)
      const a = text ? text.str.indexOf(words) : -1
      const line = a < 0 ? null : text.lines.find((one) => a >= one.a && a < one.b)
      const place = line && reader.pagePx(n, (text.xs[a] + text.xe[a + words.length - 1]) / 2, (line.y0 + line.y1) / 2)
      if (place) return place
    }
    return null
  }, { ms: SLOW_MS, inside: true, values: [words] })
  const lit = async ([x, y]) => {
    const end = Date.now() + SLOW_MS
    for (let far = 1; Date.now() < end; far = -far) {
      await page.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: x + far, y })
      if (await page.inside((window) => window.document.getElementById('link-mark').classList.contains('on') && window.folio.canvas.style.cursor === 'pointer')) return true
      await wait(LOOK_AGAIN_MS)
    }
    return false
  }
  const press = ([x, y]) => Promise.all(['mousePressed', 'mouseReleased'].map((type) => page.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 })))
  const box = () => page.until('the box', () => { const el = document.querySelector('[role="alertdialog"]'); return el?.checkVisibility() && el.innerText }, { ms: SLOW_MS })
  const answer = async (name) => {
    await page.tap(`the button ${name}`, (name) => [...document.querySelectorAll('[role="alertdialog"] button')].find((el) => el.innerText.trim() === name), { values: [name] })
    await page.until('the book without the box', () => !document.querySelector('[role="alertdialog"]'))
  }
  const hereNow = () => page.inside((_window, { reader }) => Object.values(reader.spreadPages()))
  await page.visit(`/read/${linked.id}`)
  await page.reading(linked.id)
  await page.inside((_window, { reader }) => reader.goToPage(reader.meta.outline[0].page))
  await atRest(page)
  await check('a link in an EPUB shows itself under the pointer and leads to its words, and Back leads to the link', async () => {
    const from = await hereNow()
    const at = await wordsAt('the far lantern')
    const isLit = await lit(at)
    await page.picture('link')
    await press(at)
    await page.until('the way back', (window) => !window.document.getElementById('rb-back').hidden, { ms: SLOW_MS, inside: true })
    await atRest(page)
    await wordsAt('Here stands it')
    await page.picture('link-target')
    await page.inside((_window, folio) => folio.ui.pokeChrome())
    await page.tap('the way back', (window) => window.document.getElementById('rb-back'), { inside: true })
    await page.until('the page with the link', (_window, { reader }, from) => Object.values(reader.spreadPages()).join() === from && !reader.flights.length, { ms: SLOW_MS, inside: true, values: [from.join()] })
    return is('the link is not lit', isLit)
  })
  await check('an address outside is shown in full before it opens, and only Open opens it', async () => {
    await page.run(() => {
      window.opened = []
      document.addEventListener('click', (event) => { const link = event.target.closest?.('a[target="_blank"]'); if (!link) return; event.preventDefault(); window.opened.push(`${link.href} ${link.rel}`) }, true)
    })
    const from = await hereNow()
    const at = await wordsAt('the tide of today')
    const isLit = await lit(at)
    await press(at)
    const said = await box()
    await wait(400)
    await page.picture('link-outside')
    const behind = await page.run(() => {
      const picture = document.querySelector('body > .reader__behind canvas')
      if (!picture) return 'no picture of the book lies behind the box'
      const { data } = picture.getContext('2d').getImageData(0, 0, picture.width, picture.height)
      return new Set(Array.from({ length: 400 }, (_, k) => data[4 * Math.floor((k * data.length) / 1600)])).size > 8 ? [] : 'the picture behind the box is empty'
    })
    const plain = await page.run(() => [...document.querySelectorAll('[role="alertdialog"] button')].filter((el) => !el.hasAttribute('data-glass-pick')).map((el) => `${el.innerText || el.ariaLabel} does not light the glass`))
    await answer('Cancel')
    const left = await page.run(() => document.querySelectorAll('.reader__behind').length)
    const kept = await page.run(() => window.opened)
    await wait(500)
    await lit(at)
    await press(at)
    await box()
    await answer('Open')
    return [behind, plain, same('pictures that stay', left, 0), is('the link is not lit', isLit), is(`the box says ${said}`, said.replace(/\s/g, '').includes(outside)), same('after Cancel', kept, []), same('after Open', await page.run(() => window.opened), [`${outside} noopener noreferrer`]), same('the pages', await hereNow(), from)]
  })
  tell('no errors with links', page.problems.filter((text) => !EXPECTED.test(text)))
  await page.close()
  const phone = await Page.open({ width: 390, height: 780, phone: true })
  await check('a finger follows the links of a PDF, and a dead address is no link', async () => {
    await phone.visit(`/read/${linkedPdf.id}`)
    await phone.reading(linkedPdf.id)
    const show = async () => {
      await phone.inside((_window, { reader }) => reader.goToPage(3))
      await atRest(phone)
      await phone.until('page 3', (_window, { reader }) => reader.pageHere() === 3 && !!reader.pagePx(3, 0.25, 0.44), { ms: SLOW_MS, inside: true })
      await wait(1000)
    }
    const touch = async (u) => {
      const [x, y] = await phone.inside((_window, { reader }, u) => reader.pagePx(3, u, 1 - 360 / 648), u)
      return Promise.all([phone.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] }), phone.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })])
    }
    await show()
    await touch(110 / 432)
    await phone.until('page 20', (_window, { reader }) => reader.pageHere() === 20 && !reader.flights.length, { ms: SLOW_MS, inside: true })
    await atRest(phone)
    const isBackThere = await phone.inside((window) => window.document.getElementById('rb-back').checkVisibility())
    await phone.picture('phone-link-target')
    await show()
    await touch(230 / 432)
    const said = await phone.until('the box', () => { const el = document.querySelector('[role="alertdialog"]'); return el?.checkVisibility() && el.innerText }, { ms: SLOW_MS })
    await wait(400)
    await phone.picture('phone-link-outside')
    const fits = await phone.run(() => { const box = document.querySelector('[role="alertdialog"]').getBoundingClientRect(); return box.left >= 8 && box.right <= innerWidth - 8 && [...document.querySelectorAll('[role="alertdialog"] button')].every((el) => el.getBoundingClientRect().height >= 44) })
    await phone.tap('Cancel', () => [...document.querySelectorAll('[role="alertdialog"] button')].find((el) => el.innerText.trim() === 'Cancel'))
    await phone.until('the book without the box', () => !document.querySelector('[role="alertdialog"]'))
    await wait(600)
    await touch(350 / 432)
    await wait(600)
    return [is('no way back', isBackThere), is(`the box says ${said}`, said.replace(/\s/g, '').includes(outside)), is('the box or its buttons do not fit a finger', fits), same('boxes for a dead address', await phone.run(() => document.querySelectorAll('[role="alertdialog"]').length), 0)]
  })
  tell('no errors with links on a phone', phone.problems.filter((text) => !EXPECTED.test(text)))
  return phone.close()
}

async function samePage() {
  const { pdf, txt } = items
  const page = await Page.open(SMALL)
  const open = async (on = page, book = pdf) => {
    await on.visit(`/read/${book.id}`)
    await on.reading(book.id)
    await atRest(on)
    return pageNow(on)
  }
  const back = async (on = page) => {
    await on.inside((_window, folio, ms) => folio.ui.pokeChrome(ms), STEP_MS)
    await on.tap('the button Back', (window) => window.document.getElementById('rb-close'), { inside: true })
    await on.until('the library', () => !document.querySelector('.reader[data-view="book"][data-shown]'))
  }
  const go = async (way, on = page) => {
    const { leaf } = await pageNow(on)
    await WAYS[way](on)
    await on.until(`another page after ${way}`, (_window, { reader }, leaf) => reader.s !== leaf, { ms: SLOW_MS, inside: true, values: [leaf] })
    await atRest(on)
    return pageNow(on)
  }
  const again = async () => {
    await page.tap('the button Read', () => [...document.querySelectorAll('a')].find((a) => a.textContent.trim() === 'Read'))
    await page.reading(pdf.id)
    await atRest(page)
    return pageNow(page)
  }
  await open()
  for (const way of Object.keys(WAYS)) {
    await check(`a book opens again at the page that ${way} led to`, async () => {
      const left = await go(way)
      await back()
      return same('the page', await again(), left)
    })
  }
  await check('the page stays after a reload in the moment after a jump', async () => {
    await page.inside((_window, { reader }) => reader.goToPage(5))
    await atRest(page)
    const left = await pageNow(page)
    return same('the page', await open(), left)
  })
  await check('the button back to the page before still works, and its page is then the last one', async () => {
    const before = await pageNow(page)
    await go('the slider')
    await page.inside((_window, { ui }) => ui.pokeChrome())
    await page.tap('the button back to the page', (window) => window.document.getElementById('rb-back'), { inside: true })
    await page.until('the page before', (_window, { reader }, leaf) => reader.s === leaf, { ms: SLOW_MS, inside: true, values: [before.leaf] })
    await atRest(page)
    await back()
    return same('the page', await open(), before)
  })
  await check('a tab that dies leaves its page to the other devices', async () => {
    await page.rest()
    const dying = await Page.open(SMALL)
    await open(dying, txt)
    const left = await go('the slider', dying)
    const sent = await dying.account(txt.id, ({ spread }) => spread === left.leaf, SLOW_MS)
    dying.send('Page.crash').catch(() => {})
    const other = await Page.open(SMALL)
    const found = await open(other, txt)
    await other.close()
    return [sent, same('the page', found, left)]
  })
  await check('a look at the book on a computer does not move the page of the phone', async () => {
    const phone = await Page.open({ width: 390, height: 780, phone: true })
    await open(phone)
    await phone.inside((_window, { reader }) => reader.goToPage(17))
    await atRest(phone)
    const right = await phone.until('a page on the right', (_window, { reader }) => !reader.riding && reader.pageHere() % 2 === 1 && reader.pageHere(), { ms: SLOW_MS, inside: true })
    await back(phone)
    const sent = await phone.account(pdf.id, ({ spread }) => spread === 8, SLOW_MS)
    await phone.rest()
    await open()
    await back()
    await wait(SENT_MS)
    await page.rest()
    const found = await open(phone)
    await phone.close()
    return [sent, same('the page of the phone', found.page, right)]
  })
  tell('no errors on the way back to a page', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

const PIECE = 30
const PIECE_STEP = 10
const bare = (text) => text.toLowerCase().replace(/[^a-z0-9]/g, '')
const firstPieces = (text) => Array.from({ length: Math.floor(text.length / 5 / PIECE_STEP) }, (_, k) => text.slice(k * PIECE_STEP, k * PIECE_STEP + PIECE))
const isAt = (page, id) => page.until(`the book ${id.slice(36) || 'as text'}`, (window, folio, id) => folio.reader.isOpen && folio.reader.phase === 'reading' && !window.document.querySelector('.held') && folio.reader.meta.id === id, { ms: SLOW_MS, values: [id], inside: true })
const printOf = (page) => page.until('the words of the page', (_window, { reader }) => {
  const left = 2 * reader.s + reader.d.from - 1
  const texts = [left, left + 1].map((n) => reader.text.words(n)?.str)
  return texts.every((part) => part != null) && texts.join('\n')
}, { ms: SLOW_MS, inside: true })

async function twoForms() {
  const page = await Page.open()
  const { epub, designed } = items
  const pages = `${designed.id}.pages`
  const layouts = () => page.inside((window) => [...window.document.querySelectorAll('[data-forms] button')].map((el) => [el.textContent, el.getAttribute('aria-checked')]))
  const layout = (name) => page.tap(`the layout ${name}`, (window, _folio, name) => [...window.document.querySelectorAll('[data-forms] button')].find((el) => el.textContent === name), { inside: true, values: [name] })
  const marks = () => page.inside((_window, folio) => folio.reader.ink.marks.size)
  const readAsText = () => [...document.querySelectorAll('.reader button')].find((el) => el.textContent === 'Read as text')
  await check('the engine shows which EPUB needs its original pages', async () => {
    await page.visit(`/item/${designed.id}`)
    const files = await page.run(async () => Object.fromEntries((await (await fetch('/api/v2/client-state')).json()).state.items.map(({ id, file }) => [id, file.designed])))
    return [same('the EPUB with formulas', files[designed.id], true), same('the plain EPUB', files[epub.id], false)]
  })
  const opened = await check('while the pages are made, the cover is there and one tap opens the text', async () => {
    await page.visit(`/read/${designed.id}`)
    await page.until('the button Read as text', `() => !!(${readAsText})()`, { ms: SLOW_MS })
    await wait(400)
    await page.picture('making')
    await page.tap('the button Read as text', readAsText)
    await isAt(page, designed.id)
    return []
  })
  if (!opened) return page.close()
  let words = ''
  const changed = await check('the control for the type changes to the original pages, at the same words', async () => {
    for (let turns = 0; turns < 3; turns += 1) {
      await page.key('ArrowRight', 'ArrowRight', 39)
      await wait(900)
    }
    await page.inside((_window, { reader }) => reader.goToPage(Math.round(reader.d.pages * 0.4)))
    await atRest(page)
    words = bare(await printOf(page))
    await page.inside((_window, folio) => folio.ui.openType())
    const before = await layouts()
    await layout('Original pages')
    await wait(300)
    await page.picture('layout')
    writeFileSync(print, '')
    await isAt(page, pages)
    const there = bare(await printOf(page))
    await wait(600)
    await page.picture('pages')
    return [same('the layouts', before, [['Text', 'true'], ['Original pages', 'false']]), same('the layouts now', await layouts(), [['Text', 'false'], ['Original pages', 'true']]), is('the page starts at other words', firstPieces(words).some((piece) => there.includes(piece))), await looks(page, '#panel'), await strangers(page)]
  })
  if (!changed) return page.close()
  await check('a mark stays with the form in which it was made', async () => {
    await page.inside((_window, folio) => folio.ui.closePanel())
    await page.key('h', 'KeyH', 72)
    await page.until('the highlighter', (window) => window.document.getElementById('rb-yellow').getAttribute('aria-pressed') === 'true', { inside: true })
    await page.drag([620, 300], [800, 300])
    await page.until('the mark', (_window, folio) => folio.reader.ink.marks.size > 0, { inside: true })
    await page.key('h', 'KeyH', 72)
    const counts = []
    for (const [name, id] of [['Text', designed.id], ['Original pages', pages]]) {
      await page.inside((_window, folio) => folio.ui.openType())
      await layout(name)
      await isAt(page, id)
      await wait(800)
      counts.push(await marks())
    }
    return [same('the marks as text and in the original pages', counts, [0, 1]), await page.account(pages, ({ notes }) => notes)]
  })
  await check('the shelf shows such a book once', async () => {
    await page.inside((_window, folio) => folio.ui.closePanel())
    await page.visit('/read')
    await page.shelf()
    await page.until('the reader behind the shelf', (_window, folio) => folio?.metas.length, { ms: SLOW_MS, inside: true })
    const found = await page.inside((_window, folio) => folio.metas.filter(({ title }) => title === 'The Measure of the Tide').map(({ id }) => id))
    const shown = await page.run(() => [...document.querySelectorAll('.stand .cover__title')].filter((el) => el.textContent === 'The Measure of the Tide').length)
    return [same('the reader', found, [pages]), same('the shelf', shown, 1)]
  })
  tell('no errors with two forms', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

const LAMPS = [null, 'candle', 'oil', 'desk', 'fire', 'sun', 'rain']
const ROOMS = {
  book: [...LAMPS.map((lamp) => ({ wall: 'light', lamp })), ...['candle', 'rain'].map((lamp) => ({ wall: 'light', lamp, isDusk: true })), { wall: 'color', lamp: 'fire' }],
  shelf: [...LAMPS.map((lamp) => ({ wall: 'light', lamp })), ...['dark', 'color'].flatMap((wall) => [null, 'candle', 'fire', 'rain'].map((lamp) => ({ wall, lamp })))],
}
const LEAST_CONTRAST = { text: 4.2, icon: 2.8 }
const MOST_LEVELS_OFF = 8
const OUR_MARK = [255, 226, 60]

const setRoom = (page, { wall, lamp, isDusk = false }) => page.inside(async (_window, folio, wall, lamp, isDusk) => {
  const { lighting, palette, ui } = folio
  folio.setWall(wall)
  lighting.dark = isDusk
  for (const id of ['oil', 'desk', 'fire', 'sun', 'rain']) if (lighting.isOn(id)) lighting.toggle(id, false)
  if (lighting.candleLit) lighting.snuffCandle()
  if (lamp === 'candle') lighting.lightCandle(25)
  else if (lamp) lighting.toggle(lamp, true)
  for (let k = 0; k < 300; k += 1) {
    lighting.update(1 / 30)
    palette.update(1 / 30, lighting.evening)
  }
  for (let k = 0; k < 9 && !folio.reader.isOpen; k += 1) {
    await new Promise((done) => { setTimeout(done, 90) })
    palette.update(1 / 30, lighting.evening)
  }
  if (!folio.reader.isOpen) return
  ui.pokeChrome()
  ui.toggleLightPop(true)
  folio.invalidate()
}, wall, lamp, isDusk)

const clashes = (page, { wall, lamp, isDusk }, least, most) => page.inside((window, _folio, { wall, lamp, isDusk, least, most }) => {
  const { document: inner } = window
  const { seenAt, colorOf } = globalThis
  const { left, top } = inner.defaultView.frameElement.getBoundingClientRect()
  const look = inner.defaultView.getComputedStyle(inner.body)
  const token = (name) => colorOf(look.getPropertyValue(name)).slice(0, 3)
  const off = (a, b) => Math.max(...a.map((value, k) => Math.abs(value - b[k])))
  const wrong = []

  const tone = inner.body.dataset.tone
  if (wall === 'dark' || wall === 'color' || isDusk) { if (tone !== 'dark') wrong.push('the glass is not dark') }
  else if (!lamp && tone !== 'light') wrong.push('the glass is not light')
  const [r, , b] = token('--white')
  if (lamp ? (lamp === 'rain' ? r > b : lamp !== 'sun' && r - b < 8) : off([r, b], [255, 255]) > 0) wrong.push(`white is ${token('--white')}`)

  const slider = [...inner.querySelectorAll('#light-pop input[type="range"]')].find((el) => el.checkVisibility()).getBoundingClientRect()
  const paintAt = (share) => seenAt(left + slider.left + slider.width * share, top + slider.top + slider.height / 2)
  const ends = lamp ? [[0.05, '--blue'], [0.95, '--rail']] : [[0.05, '--blue']]
  for (const [share, name] of ends) if (off(paintAt(share), token(name)) > most) wrong.push(`the slider is ${paintAt(share)}, not ${token(name)}`)

  wrong.push(...globalThis.dimParts(inner, left, top, '#bar, #tray, #light-pop', least))

  return wrong
}, { wall, lamp, isDusk, least, most })

async function marks(page) {
  await page.inside((_window, { ui, reader }) => { ui.closePopovers(); reader.goToPage(6) })
  await atRest(page)
  await page.inside((_window, { reader }) => reader.lookFor('e'))
  const end = Date.now() + SLOW_MS
  let paints = []
  const areOurs = () => paints.some((paint) => OUR_MARK.every((value, k) => Math.abs(value - paint[k]) < 6))
  const paintsNow = (_window, folio) => {
    folio.invalidate()
    const counts = new Map()
    for (const { canvas } of folio.reader.ink.layers.values()) {
      const { data } = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height)
      for (let at = 0; at < data.length; at += 28) if (data[at + 3] > 100) counts.set(`${data.subarray(at, at + 3)}`, (counts.get(`${data.subarray(at, at + 3)}`) ?? 0) + 1)
    }
    return [...counts].filter(([, count]) => count > 200).map(([paint]) => paint.split(',').map(Number))
  }
  while (!areOurs() && Date.now() < end) {
    await wait(LOOK_AGAIN_MS)
    paints = await page.inside(paintsNow)
  }
  return is(`the marks are painted in ${paints.join(' and ') || 'nothing'}`, areOurs())
}

const shelfClashes = (page, { wall, lamp }, least) => page.run(({ wall, lamp, least }) => {
  const wrong = globalThis.dimParts(document, 0, 0, '.gh, .nook', least)
  const { dataset } = document.querySelector('.nook')
  const [r, , b] = globalThis.colorOf(getComputedStyle(document.querySelector('.nook__pill')).backgroundColor)
  if (wall !== 'light' && dataset.theme !== 'dark') wrong.push('the page is not dark')
  if (wall === 'light' && !lamp && dataset.theme !== 'light') wrong.push('the page is not light')
  if (!!document.querySelector('.nook__light') !== !!lamp) wrong.push('the wall does not show the lamp')
  return { wrong, warmth: r / b, shown: [r, b] }
}, { wall, lamp, least })

function isTinted({ wall, lamp }, warmth, usual) {
  if (!lamp) return wall === 'color' || warmth === 1
  if (lamp === 'sun') return true
  return lamp === 'rain' ? warmth <= usual : warmth > usual
}

async function shelfLights() {
  const page = await Page.open()
  const isThere = await check('the shelf is ready for its lights', async () => {
    await page.visit('/read')
    await page.shelf(2)
    await page.until('the reader behind the shelf', (_window, folio) => !!folio?.metas?.length, { ms: SLOW_MS, inside: true })
    await wait(LIGHT_MS)
    return pageGlass(page)
  })
  const usual = {}
  for (const room of isThere ? ROOMS.shelf : []) {
    const name = ['shelf', room.wall, room.lamp ?? 'daylight'].join(', ')
    await check(`our glass takes the light: ${name}`, async () => {
      await setRoom(page, room)
      await page.until('the light on the page', (lamp) => !!document.querySelector('.nook__light') === lamp && !document.documentElement.hasAttribute('data-turning'), { ms: SLOW_MS, values: [!!room.lamp] })
      await wait(900)
      await page.see(`light-${name.replaceAll(', ', '-')}`)
      const { wrong, warmth, shown } = await shelfClashes(page, room, LEAST_CONTRAST)
      if (!room.lamp) usual[room.wall] = warmth
      return [wrong, is(`the chosen group is ${shown}, and the same wall in daylight has ${usual[room.wall]?.toFixed(2)}`, isTinted(room, warmth, usual[room.wall] ?? 1))]
    })
  }
  await check('the menu of the shelf lights a lamp', async () => {
    await setRoom(page, { wall: 'light', lamp: null })
    await page.tap('the light', () => document.querySelector('.light-menu'))
    await wait(700)
    await page.tap('Candle', () => [...document.querySelectorAll('[role="menuitemradio"]')].find((el) => el.textContent === 'Candle'))
    await page.until('the light of the candle', () => document.querySelector('.nook__light')?.dataset.kind === 'near', { ms: SLOW_MS })
    return is('the reader has no candle', await page.inside((_window, { lighting }) => !!lighting.candleLit))
  })
  tell('no errors in any light of the shelf', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

async function lights() {
  const page = await Page.open()
  for (const [view, rooms] of [['book', ROOMS.book]]) {
    const isThere = await check('the reader is ready for its lights', async () => {
      await page.scheme('light', false)
      await page.visit(`/read/${items.pdf.id}`)
      await page.reading(items.pdf.id)
      return inGlass(page, '#bar')
    })
    if (!isThere) continue
    await check('the marks of a search have our colours', () => marks(page))
    for (const room of rooms) {
      const name = [view, room.wall, room.lamp ?? 'daylight', ...(room.isDusk ? ['dark pages'] : [])].join(', ')
      await check(`our glass takes the light: ${name}`, async () => {
        await setRoom(page, room)
        await isOpen(page, '#light-pop')
        await wait(LIGHT_MS)
        await page.until('the end of the turn', ({ document }, folio) => { folio.invalidate(); return !('turning' in document.body.dataset) && !document.querySelector('[data-glass-moving]') }, { ms: SLOW_MS, inside: true })
        await page.see(`light-${name.replaceAll(', ', '-').replaceAll(' ', '-')}`)
        return clashes(page, room, LEAST_CONTRAST, MOST_LEVELS_OFF)
      })
    }
  }
  tell('no errors in any light', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

const LEAST_TYPE_PX = 11
const PHONE_PAGES = 4
const printHere = (window, { reader }, after = 0, below = Infinity) => {
  const n = reader.pageHere()
  const rests = !reader.flights.length && !reader.fan && !reader.riding && Math.abs(reader.zoom - reader.zoomTarget) < 0.004 && reader.pan.distanceTo(reader.panTarget) < 0.02
  const lines = reader.text.words(n)?.lines
  if (n === after || reader.zoom >= below || !rests || !lines?.length) return null
  const [left, top] = reader.pagePx(n, Math.min(...lines.map(({ x0 }) => x0)), Math.min(...lines.map(({ y0 }) => y0)))
  const [right, foot] = reader.pagePx(n, Math.max(...lines.map(({ x1 }) => x1)), Math.max(...lines.map(({ y1 }) => y1)))
  const paper = reader.pageAt(reader.side, reader.zoom)
  const type = lines.map(({ h }) => h).sort((a, b) => a - b)[lines.length >> 1] * paper.h
  return { n, zoom: reader.zoom, type, isInside: left >= 0 && top >= 0 && right <= window.innerWidth && foot <= window.innerHeight, paper: paper.w <= window.innerWidth }
}

const hasFrame = ({ localStorage }, { reader }) => {
  const key = Object.keys(localStorage).find((name) => name.startsWith('library.print@'))
  return !!key && reader.meta.id in JSON.parse(localStorage.getItem(key))
}

async function fillsThePhone(page) {
  const seen = []
  await page.inside((_window, { reader }) => reader.goToPage(Math.round(reader.d.pages * 0.4)))
  await page.until('the frame of the print', hasFrame, { ms: SLOW_MS, inside: true })
  for (let k = 0; k < PHONE_PAGES; k += 1) {
    seen.push(await page.until('a page at rest', printHere, { ms: SLOW_MS, inside: true, values: [seen.at(-1)?.n ?? 0] }))
    await page.inside((_window, folio) => folio.reader.step(1))
  }
  await page.until('the page after them', printHere, { ms: SLOW_MS, inside: true, values: [seen.at(-1).n] })
  await page.inside((_window, { reader }) => { reader.zoomTarget = reader.zoom * 0.85; reader.settleView() })
  const whole = await page.until('the whole paper', printHere, { ms: SLOW_MS, inside: true, values: [0, seen[0].zoom - 0.01] })
  return [
    ...seen.flatMap(({ n, type, isInside }) => [...is(`the type of page ${n} has ${type.toFixed(1)} px`, type >= LEAST_TYPE_PX), ...is(`the print of page ${n} is cut`, isInside)]),
    ...is(`the view jumps from page to page: ${seen.map(({ zoom }) => zoom.toFixed(2)).join(', ')}`, seen.every(({ zoom }) => Math.abs(zoom - seen[0].zoom) < 0.02)),
    ...is('the whole paper does not come back into view', whole.paper),
  ]
}

async function phone() {
  const page = await Page.open({ width: 390, height: 780, phone: true })
  const opened = await check('a phone opens a book and keeps every bar on the screen', async () => {
    await page.visit(`/read/${items.pdf.id}`)
    await page.reading(items.pdf.id)
    const outside = await page.none((window, folio) => {
      folio.ui.pokeChrome()
      return ['.cap', '#tray'].flatMap((part) => [...window.document.querySelectorAll(part)]).filter((el) => el.checkVisibility()).filter((el) => {
        const box = el.getBoundingClientRect()
        return box.left < 0 || box.top < 0 || box.right > window.innerWidth + 1 || box.bottom > window.innerHeight + 1
      }).map((el) => `${el.id || el.className} is outside the screen`)
    })
    const plain = await inGlass(page, '#bar, #tray')
    await page.picture('phone')
    return [outside, plain, await looks(page, '.cap', '#tray'), await strangers(page)]
  })
  if (!opened) return page.close()
  await check('another browser of the member has the same place and mark', () => page.inside((_window, folio) => [folio.reader.meta.spread > 0 ? '' : 'the place is missing', folio.reader.ink.marks.size ? '' : 'the mark is missing'].filter(Boolean)))
  await check('the print of a PDF fills an upright phone', () => fillsThePhone(page))
  await check('a phone that is turned on its side and back keeps the page, and the book does not glide', async () => {
    const turn = async (width, height) => {
      await page.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: true })
      return page.until(`a screen of ${width} by ${height}`, (window, { reader, width: wide }, width) => window.innerWidth === width && wide === width && { zoom: reader.zoom, isSolo: reader.solo, isLate: Math.abs(reader.zoom - reader.zoomTarget) > 0.004, pages: Object.values(reader.spreadPages()) }, { ms: SLOW_MS, inside: true, values: [width] })
    }
    const before = await page.until('a page at rest', printHere, { ms: SLOW_MS, inside: true })
    const level = await turn(780, 390)
    await page.picture('phone-level')
    const upright = await turn(390, 780)
    const after = await page.until('the page after the turn', printHere, { ms: SLOW_MS, inside: true })
    return [
      is('the book glides to its new size', !level.isLate && !upright.isLate),
      same('one page on its side', level.isSolo, false),
      is(`page ${before.n} is not among ${level.pages}`, level.pages.includes(before.n)),
      same('the page', after.n, before.n),
      is('the print is cut after the turn', after.isInside),
    ]
  })
  await check('a tap on Back leads to the library', async () => {
    await page.inside((_window, folio) => folio.ui.pokeChrome())
    await page.tap('the button Back', (window) => window.document.getElementById('rb-close'), { inside: true })
    await page.until('the library', () => !document.querySelector('.reader[data-shown]'))
    return []
  })
  await check('the print of an EPUB fills an upright phone', async () => {
    await page.visit(`/read/${items.epub.id}`)
    await page.reading(items.epub.id)
    const wrong = await fillsThePhone(page)
    await page.picture('phone-epub')
    return wrong
  })
  await check('on a phone, a new strip shows the edge once, a slow drag shows it again, a quick one turns the page, and the note at the edge leads back', async () => {
    const looks = (what, on) => page.until(what, (_window, { reader }, on) => reader.isLooking === on && Math.abs(reader.pan.x - reader.panTarget.x) < 0.02, { inside: true, values: [on] })
    await page.inside((_window, { reader }) => reader.goToPage(19))
    await page.until('page 19', (_window, { reader }) => reader.pageHere() === 19, { ms: SLOW_MS, inside: true })
    await atRest(page)
    await page.inside((_window, { reader, ui }) => { reader.setTool('strip'); ui.restChrome() })
    const at = await page.onLine(3, 0.4)
    await page.swipe(at, at, 30)
    await page.until('the strip', (_window, { reader }) => reader.tabBoxes().length === 1, { inside: true })
    await page.inside((_window, { reader }) => reader.setTool('strip'))
    await looks('the edge by itself', true)
    const once = await page.strips()
    await page.picture('phone-edge')
    await looks('the page by itself', false)
    await page.swipe([300, 420], [170, 424], 900)
    await looks('the edge after a slow drag', true)
    const again = await page.strips()
    await page.swipe([120, 420], [260, 424], 140)
    await looks('the page after a quick swipe', false)
    const before = await page.inside((_window, { reader }) => reader.pageHere())
    await page.swipe([320, 420], [90, 420], 110)
    await page.until('the next page', (_window, { reader }, before) => reader.pageHere() === before + 1 && !reader.flights.length, { ms: SLOW_MS, inside: true, values: [before] })
    const turned = (await page.strips()).isLooking
    const notes = (what, place, count) => page.until(what, (window, _folio, place, count) => window.document.querySelectorAll(`#fringe .${place}`).length === count, { ms: SLOW_MS, inside: true, values: [place, count] })
    await notes('the note of an earlier page at the left edge', 'before', 1)
    await page.picture('phone-notes')
    await page.tap('the note at the edge', (window) => window.document.querySelector('#fringe .before'), { inside: true })
    await page.until('the page of the note', (_window, { reader }) => reader.pageHere() === 19 && !reader.flights.length, { ms: SLOW_MS, inside: true })
    await notes('the note at the edge of its own page', 'after', 1)
    return [same('the strip', once.films, 'tab'), same('at the edge', [once.tabs, again.tabs], [1, 1]), same('after the turn', turned, false)]
  })
  await check('original pages open on the other device with their mark, and fill the phone', async () => {
    await page.visit(`/read/${items.designed.id}`)
    await isAt(page, `${items.designed.id}.pages`)
    const marks = await page.until('the mark of the other device', (_window, folio) => folio.reader.ink.marks.size, { inside: true })
    const wrong = await fillsThePhone(page)
    await page.picture('phone-pages')
    return [same('the marks', marks, 1), wrong]
  })
  await check('the shelf fits the phone', async () => {
    await page.visit('/read')
    await page.shelf(3)
    await wait(900)
    await page.picture('phone-shelf')
    return [await pageGlass(page), await fitsThePage(page)]
  })
  tell('no errors on the phone', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

async function tablet() {
  const { pdf, txt, printed } = items
  const page = await Page.open()
  const inkAt = (n, u, v) => page.inside((_window, { reader }, n, u, v) => {
    const layer = reader.ink.layers.get(n)
    if (!layer) return 0
    reader.ink.flush()
    return layer.ctx.getImageData(Math.round(u * layer.canvas.width), Math.round(v * layer.canvas.height), 1, 1).data[3]
  }, n, u, v)
  const seen = async () => [await inkAt(3, 0.5, 0.5), await inkAt(3, 0.5, 0.25), await inkAt(3, 0.5, 0.4)].map((alpha) => alpha > 60)
  const isPressed = (wanted) => page.until(`the button ${wanted ? 'on' : 'off'}`, (window, _folio, wanted) => { const button = window.document.getElementById('rb-tablet'); return !button.hidden && button.getAttribute('aria-pressed') === String(wanted) }, { ms: SLOW_MS, inside: true, values: [wanted] })
  const press = async () => {
    await page.inside((_window, { ui }) => ui.pokeChrome())
    await page.tap('the button of the tablet notes', (window) => window.document.getElementById('rb-tablet'), { inside: true })
  }
  const own = () => page.inside((_window, { reader }) => reader.ink.marks.get(3)?.length ?? 0)
  await check('the notes of the tablet lie on their place in the page', async () => {
    await page.visit(`/read/${pdf.id}`)
    await page.reading(pdf.id)
    await page.inside((_window, { reader }) => reader.goToPage(3))
    await atRest(page)
    await isPressed(true)
    await page.until('the ink of the tablet', (_window, { reader }) => reader.ink.layers.has(3), { ms: SLOW_MS, inside: true })
    await wait(300)
    await page.picture('tablet-notes')
    const [half, tall] = [(200 * 72) / 227 / 432, (30 * 72) / 227 / 648]
    const corners = []
    for (const [side, up] of [[-1, -1], [-1, 1], [1, -1], [1, 1]]) for (const share of [0.96, 1.05]) corners.push(await inkAt(3, 0.5 + side * half * share, 0.25 + up * tall * 0.9) > 60)
    return [same('the ink', await seen(), [true, true, false]), same('the own marks', await own(), 0), same('the four corners of the highlight, inside and outside', corners, [true, false, true, false, true, false, true, false])]
  })
  await check('one tap hides them, a reload remembers it, and one more tap shows them', async () => {
    await press()
    await isPressed(false)
    const hidden = await seen()
    await page.visit(`/read/${pdf.id}`)
    await page.reading(pdf.id)
    await isPressed(false)
    await page.inside((_window, { reader }) => reader.goToPage(3))
    await atRest(page)
    const after = await seen()
    await press()
    await isPressed(true)
    await page.until('the ink of the tablet', (_window, { reader }) => reader.ink.layers.has(3), { ms: SLOW_MS, inside: true })
    return [same('the hidden ink', hidden, [false, false, false]), same('the ink after a reload', after, [false, false, false]), same('the ink', await seen(), [true, true, false])]
  })
  await check('own marks stay apart from the notes of the tablet', async () => {
    await page.inside((_window, { reader }) => {
      const { ink } = reader
      ink.begin(3, 'pen', 0.3, 0.8)
      ink.extend(0.5, 0.8)
      ink.extend(0.7, 0.8)
      ink.end()
      ink.saveNow()
    })
    await wait(600)
    const both = [await inkAt(3, 0.5, 0.8), ...(await seen())].map((alpha) => alpha === true || alpha > 60)
    const kept = await own()
    await page.inside((_window, { reader }) => { while (reader.ink.undoStack.length) reader.ink.undo() })
    return [same('the ink', both, [true, true, true, false]), same('the own marks', kept, 1), same('the own marks after undo', await own(), 0), same('the ink after undo', await seen(), [true, true, false])]
  })
  await check('a search in the book finds the words of the tablet and goes to the page', async () => {
    await page.inside((_window, { reader, ui }) => { reader.goToPage(20); ui.openBook('notes') })
    await atRest(page)
    const notes = await page.inside((window) => [...window.document.querySelectorAll('[data-pane="notes"] [data-note]')].map((row) => row.dataset.page))
    await page.inside((window) => { const field = window.document.getElementById('f-q'); field.value = 'lighthouse'; field.dispatchEvent(new window.Event('input', { bubbles: true })) })
    await page.until('the find of the tablet', (window) => window.document.querySelector('.from-tablet [data-page="3"]')?.checkVisibility(), { ms: SLOW_MS, inside: true })
    const wrong = [...(await strangers(page)), ...(await letters(page, '#panel'))]
    await page.picture('tablet-search')
    await page.tap('the find', (window) => window.document.querySelector('.from-tablet [data-page="3"]'), { inside: true })
    await atRest(page)
    const spread = await page.inside((_window, { reader }) => Object.values(reader.spreadPages()))
    return [wrong, is('the notes of the tablet are not in the list', notes.includes('3')), is('the page of the find is not open', spread.includes(3))]
  })
  await check('an EPUB has the notes at its own words, and small handwriting in the margin', async () => {
    await page.visit(`/read/${printed.id}`)
    await page.reading(printed.id)
    await isPressed(true)
    const spot = await page.until('the notes in the EPUB', (_window, { reader }) => {
      const found = [...reader.tabletPages()]
      const strokes = found.flatMap(([, { ink }]) => ink)
      return found.some(([, { films }]) => films.length) && strokes.length > 4 && found.find(([, { slips }]) => slips.length)?.[0]
    }, { ms: 4 * SLOW_MS, inside: true })
    await page.inside((_window, { reader }, n) => reader.goToPage(n), spot)
    await atRest(page)
    await page.until('the ink of the page', (_window, { reader }, n) => reader.ink.layers.has(n), { ms: SLOW_MS, inside: true, values: [spot] })
    await wait(400)
    await page.picture('tablet-epub')
    const wrong = await page.inside((_window, { reader }) => {
      const clean = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')
      const all = (part) => [...reader.tabletPages()].flatMap(([page, found]) => found[part].map((one) => ({ ...one, page })))
      const [films, slips] = [all('films'), all('slips')]
      const bad = []
      for (const { page, boxes, text } of films) {
        const words = reader.text.words(page)
        const said = words && boxes.map(({ x0, x1, y0, y1 }) => words.lines.filter(({ base }) => base > y0 && base < y1).map(({ a, b }) => [...words.str.slice(a, b)].filter((_, k) => (words.xs[a + k] + words.xe[a + k]) / 2 > x0 && (words.xs[a + k] + words.xe[a + k]) / 2 < x1).join('')).join('')).join(' ')
        if (said && text && !clean(text).startsWith(clean(said).slice(0, 20))) bad.push(`marked: ${said.slice(0, 60)}`)
      }
      for (const { page, x, y, wide, high } of slips) {
        const lines = reader.text.words(page)?.lines ?? []
        if (x < 0 || y < 0 || x + wide > 1 || y + high > 1) bad.push(`outside the page: ${[x, y, wide, high]}`)
        if (lines.some(({ x0, x1, y0, y1 }) => x < x1 && x + wide > x0 && y < y1 && y + high > y0)) bad.push('handwriting lies on the print')
      }
      return bad
    })
    return [same('the faults', wrong, []), same('the own marks', await page.inside((_window, { reader }) => reader.ink.marks.size), 0)]
  })
  await check('one tap on small handwriting shows it large, and the next one takes it away', async () => {
    const at = await page.inside((_window, { reader }) => {
      const [page, { slips: [{ x, y, wide, high }] }] = [...reader.tabletPages()].find(([, { slips }]) => slips.length)
      return reader.pagePx(page, x + wide / 2, y + high / 2)
    })
    const before = await page.inside((_window, { reader }) => reader.pageHere())
    await page.inside((_window, { reader }, x, y) => reader.tap(x, y, 'mouse'), ...at)
    const shown = await page.until('the slip', (window) => { const box = window.document.getElementById('tablet-slip'); if (!box?.checkVisibility()) return null; const { width, height, left, top, right, bottom } = box.getBoundingClientRect(); return { width, height, isInside: left >= 0 && top >= 0 && right <= window.innerWidth && bottom <= window.innerHeight } }, { inside: true })
    await wait(300)
    await page.picture('tablet-slip')
    await page.inside((_window, { reader }, x, y) => reader.tap(x, y, 'mouse'), ...at)
    const isGone = await page.inside((window) => !window.document.getElementById('tablet-slip').checkVisibility())
    return [is('the slip is too small', shown.width > 150 && shown.height > 90), is('the slip leaves the screen', shown.isInside), is('the slip stays', isGone), same('the page', await page.inside((_window, { reader }) => reader.pageHere()), before)]
  })
  await check('a book without tablet notes has no button', async () => {
    await page.visit(`/read/${txt.id}`)
    await page.reading(txt.id)
    await wait(600)
    return is('the button shows', await page.inside((window) => !window.document.getElementById('rb-tablet').checkVisibility()))
  })
  tell('no errors with the notes of the tablet', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

async function notebook() {
  const page = await Page.open()
  const lit = () => page.run(() => {
    const light = document.querySelector('.desk__light')
    const shrunk = (from, wide, high) => { const pen = Object.assign(document.createElement('canvas'), { width: wide, height: high }).getContext('2d'); pen.drawImage(from, 0, 0, wide, high); return [...pen.getImageData(0, 0, wide, high).data] }
    const [left, right] = [0, 4].map((at) => { const all = shrunk(light, 2, 1); return all.slice(at, at + 3) })
    const mean = (light.dataset.lit === undefined ? [255, 255, 255] : left.map((value, k) => (value + right[k]) / 2))
    return { mean, lean: right[1] - left[1] }
  })
  const button = (name) => page.tap(name, (name) => [...document.querySelectorAll('.light-panel button')].find((el) => el.ariaLabel === name), { values: [name] })
  const settled = () => page.until('the end of the change', (_window, { lighting }) => !lighting.active.some(({ settling }) => settling), { ms: SLOW_MS, inside: true })
  const isThere = await check('a notebook lies in the light of the reader', async () => {
    await page.visit(`/notes/${garden}`)
    await page.until('the light on the table', () => !!document.querySelector('.desk[data-live]') && document.querySelectorAll('.leaf canvas[data-drawn]').length === 3, { ms: SLOW_MS })
    await wait(LIGHT_MS)
    return same('the light of the day', (await lit()).mean, [255, 255, 255])
  })
  const pictured = () => page.run(() => { const { left, top, width, height } = document.querySelector('.leaf').getBoundingClientRect(); return [-200, 200].map((x) => window.seenAt(left + (width * (x + 810)) / 1620, top + (height * 1700) / 2160)) })
  const isPictured = ([[red, , less], [low, , blue]]) => red > less + 60 && blue > low + 60
  if (isThere) {
    await check('a picture that was put on a page lies in its place', async () => {
      await page.see('notebook-picture')
      const seen = await pictured()
      return is(`the picture has ${seen.join(' and ')}`, isPictured(seen))
    })
    await page.tap('the light', () => document.querySelector('.desk .light-menu'))
    await check('the panel has all lamps of the reader', async () => {
      await page.until('the panel', () => document.querySelector('.light-panel')?.checkVisibility(), { ms: SLOW_MS })
      return same('lamps', await page.run(() => document.querySelectorAll('.light-lamp').length), LAMPS.length - 1)
    })
    for (const [k, lamp] of LAMPS.slice(1).entries()) {
      await check(`a notebook takes the light: ${lamp}`, async () => {
        const press = () => page.tap(lamp, (k) => document.querySelectorAll('.light-lamp')[k], { values: [k] })
        await press()
        await page.until('the lamp', (_window, { lighting }, lamp) => lighting.isOn(lamp), { ms: SLOW_MS, inside: true, values: [lamp] })
        await wait(LIGHT_MS)
        await settled()
        await wait(400)
        await page.picture(`notebook-${lamp}`)
        const { mean, lean } = await lit()
        const [red, , blue] = mean
        const isNear = lamp === 'candle' || lamp === 'oil'
        await press()
        return [
          is(`the table has ${mean.map(Math.round)}`, Math.max(...mean) < 250 && Math.max(...mean) > 60),
          is('the light has the wrong colour', lamp === 'rain' ? red <= blue : red > blue),
          is(`the light leans by ${Math.round(lean)}`, isNear ? lean > 12 : lamp !== 'fire' || lean < -12),
        ]
      })
    }
    await check('after the last lamp it is day again', async () => {
      await page.until('the day', () => document.querySelector('.desk__light').dataset.lit === undefined, { ms: SLOW_MS })
      return []
    })
    await check('nothing covers a page that goes by, and the reader behind it rests', async () => {
      await page.tap('Candle', () => document.querySelectorAll('.light-lamp')[0])
      await wait(LIGHT_MS)
      await page.key('Escape', 'Escape', 27)
      await page.tap('a page', () => document.querySelector('.leaf'))
      await page.until('the page', () => !document.querySelector('.read')?.hasAttribute('data-flying') && !!document.querySelector('.read__leaf[data-here] .sheet__tile'), { ms: SLOW_MS })
      const over = await page.run(async () => {
        const strip = document.querySelector('.read__strip')
        strip.style.scrollSnapType = 'none'
        strip.scrollLeft = strip.children[1].offsetLeft / 2
        await new Promise((done) => { setTimeout(done, 500) })
        const seen = [...document.querySelectorAll('.read > :not(.read__veil, .read__strip, .read__number, .read__flyer)')].filter((el) => el.checkVisibility({ opacityProperty: true })).map((el) => el.className)
        strip.style.scrollSnapType = ''
        return seen
      })
      const work = await page.inside(async (window) => {
        let count = 0
        const watch = new window.MutationObserver((list) => { count += list.length })
        watch.observe(window.document.getElementById('library'), { subtree: true, attributes: true, childList: true })
        await new Promise((done) => { setTimeout(done, 1500) })
        watch.disconnect()
        return count
      })
      await page.key('Escape', 'Escape', 27)
      await page.until('the table', () => !document.querySelector('.read'), { ms: SLOW_MS })
      await page.tap('the light', () => document.querySelector('.desk .light-menu'))
      await page.tap('Candle', () => document.querySelectorAll('.light-lamp')[0])
      return [same('what lies over the page', over, []), is(`the hidden reader changed its glass ${work} times`, work < 5)]
    })
    await check('dark pages keep a highlight and a picture in sight', async () => {
      await button('Dark pages')
      await page.until('dark pages', () => document.querySelector('.desk').dataset.dark !== undefined, { ms: SLOW_MS })
      await wait(900)
      await page.see('notebook-dark')
      const [paper, marked] = await page.run(() => { const { left, top, width, height } = document.querySelector('.leaf').getBoundingClientRect(); return [0.6, 700 / 2160].map((down) => window.seenAt(left + width / 2, top + height * down)) })
      const seen = await pictured()
      await button('Dark pages')
      return [is(`the picture has ${seen.join(' and ')}`, isPictured(seen)), is(`the paper is ${paper}`, Math.max(...paper) < 60), is(`the highlight is ${marked}`, marked[1] > paper[1] + 30 && marked[1] > marked[2] + 15)]
    })
    await check('a book has the lamp of the notebook, and the reader gets its light back', async () => {
      await page.tap('oil', () => document.querySelectorAll('.light-lamp')[1])
      await wait(LIGHT_MS)
      await page.visit(`/read/${items.pdf.id}`)
      await page.reading(items.pdf.id)
      const found = await page.inside((_window, folio) => [folio.lighting.app === folio, folio.scene.children.includes(folio.lamps.group), folio.lighting.isOn('oil')])
      return same('app, lamps and oil lamp', found, [true, true, true])
    })
  }
  tell('no errors in a notebook', page.problems.filter((text) => !EXPECTED.test(text)))
  return page.close()
}

async function pressSign(page, id) {
  await page.inside((_window, { ui }) => ui.pokeChrome())
  await page.tap(`the sign ${id}`, (window, _folio, id) => window.document.getElementById(id), { inside: true, values: [id] })
}

async function openSettings(page, id) {
  await page.inside((_window, { ui }) => { ui.closePanel(); ui.pokeChrome() })
  const [x, y] = await page.until(`the sign ${id}`, (window, _folio, id) => {
    const button = window.document.getElementById(id)
    if (!button.checkVisibility()) return null
    const [box, frame] = [button, window.frameElement].map((el) => el.getBoundingClientRect())
    return [frame.left + box.left + box.width / 2, frame.top + box.top + box.height / 2]
  }, { inside: true, values: [id] })
  if (page.phone) {
    await page.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] })
    await wait(HOLD_MS)
    await page.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  } else for (const type of ['mousePressed', 'mouseReleased']) await page.send('Input.dispatchMouseEvent', { type, x, y, button: 'right', clickCount: 1 })
  await isOpen(page, '#panel')
}

const setIn = (page, selector, value) => page.inside((window, _folio, selector, value) => {
  const field = window.document.querySelector(`#panel ${selector}`)
  if (value === null) return field.click()
  field.value = value
  return field.dispatchEvent(new window.Event('change', { bubbles: true }))
}, selector, value ?? null)

async function translation() {
  const { pdf, epub, txt } = items
  const page = await Page.open()
  const press = (on = page) => pressSign(on, 'rb-translate')
  const shown = (what, to, on = page) => on.until(what, (window, folio, to) => {
    const { reader, translation } = folio
    const button = window.document.getElementById('rb-translate')
    const seen = Object.values(reader.solo ? [reader.pageHere()] : reader.spreadPages()).filter(Boolean)
    const isDrawn = ({ h, pending, tex } = {}) => !!tex && !!h && !pending
    if (button.hidden || button.getAttribute('aria-pressed') !== String(!!to) || button.hasAttribute('aria-busy') || !seen.every((n) => isDrawn(reader.pages.get(n)))) return null
    if (!to) return { lines: 0 }
    const leaves = seen.map((n) => translation.leaf(n))
    if (!leaves.every((leaf) => leaf?.isReady && leaf.to === to && leaf.placed)) return null
    const clean = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')
    const wrong = []
    for (const { placed: { lines, blocks, W, H } } of leaves) for (const block of blocks) {
      const own = lines.filter((line) => line.block === block)
      const said = clean(own.flatMap(({ boxes }) => boxes.map(({ text }) => text)).join(' '))
      const wanted = clean(block.whole.replace(/[^\W\d_]+/g, (word) => [...word].reverse().join('')))
      const isCut = block.from > 0 || block.to < block.whole.length
      if (isCut ? !said || !wanted.includes(said) : said !== wanted) wrong.push(`${said.slice(0, 40)} stands for ${wanted.slice(0, 40)}`)
      if (own.some(({ x0, x1, y }) => x0 < block.column.left * W - 3 || x1 > block.column.right * W + 3 || y < 0 || y > H)) wrong.push(`${said.slice(0, 40)} leaves its column`)
      if (own.some((line) => lines.some((other) => other !== line && other.x0 < line.x1 && line.x0 < other.x1 && Math.abs(other.y - line.y) < 0.7 * Math.min(other.size, line.size)))) wrong.push(`${said.slice(0, 40)} stands on another line`)
    }
    return { lines: leaves.reduce((sum, { placed }) => sum + placed.lines.length, 0), wrong }
  }, { ms: SLOW_MS, inside: true, values: [to] })
  const seen = async (name) => {
    await wait(900)
    await isPainted(page)
    await page.see(name)
    const boxes = await page.inside((_window, { reader }) => Object.values(reader.spreadPages()).filter(Boolean).map((n) => [reader.pagePx(n, 0.12, 0.2), reader.pagePx(n, 0.88, 0.8)]))
    return page.run((boxes) => boxes.flatMap(([[x0, y0], [x1, y1]]) => Array.from({ length: 1600 }, (_, k) => window.seenAt(x0 + ((x1 - x0) * (k % 40)) / 40, y0 + ((y1 - y0) * Math.floor(k / 40)) / 40))), boxes)
  }
  const far = (one, other) => one.filter((dot, k) => Math.abs(dot[0] - other[k][0]) > 24).length / one.length
  let plain = null
  const opened = await check('the first press asks for the language, and the translation stands in the lines of the page', async () => {
    await page.visit(`/read/${pdf.id}`)
    await page.reading(pdf.id)
    await page.inside((_window, { reader }) => reader.goToPage(4))
    await atRest(page)
    await shown('the original', null)
    plain = await seen('translation-off')
    const glass = await inGlass(page, '#bar')
    await press()
    await isOpen(page, '#panel')
    const asks = await page.inside((window) => ({ go: window.document.querySelector('#panel [data-go]')?.checkVisibility(), look: [...window.document.querySelectorAll('#panel [data-part="look"]')].some((part) => part.checkVisibility()), isOn: window.document.getElementById('rb-translate').getAttribute('aria-pressed') }))
    await setIn(page, 'select', 'fr')
    await page.picture('translation-direction')
    await page.tap('the button that translates', (window) => window.document.querySelector('#panel [data-go]'), { inside: true })
    const { lines, wrong } = await shown('the translation', 'fr')
    await page.inside((_window, { ui }) => ui.closePanel())
    const change = far(plain, await seen('translation-on'))
    return [glass, wrong, same('the first press', asks, { go: true, look: false, isOn: 'false' }), is('nothing stands on the page', lines > 20), is(`the page did not change (${change})`, change > 0.05), await strangers(page)]
  })
  if (!opened) return page.close()
  await check('a large first letter belongs to its paragraph, and does not make it large', async () => {
    const { first, sizes, left } = await page.inside((_window, { translation }) => {
      const { read: { blocks }, placed } = translation.leaf(5)
      return { first: { text: blocks[0].text, kind: blocks[0].kind, lines: blocks[0].lines.length }, sizes: placed.lines.map(({ size }) => size), left: placed.left.length }
    })
    return [is(`the page begins with ${JSON.stringify(first)}`, first.kind === 'body' && first.lines > 3 && /^\p{Lu}\p{Ll}{2}/u.test(first.text)), is(`the sizes are ${sizes}`, Math.max(...sizes) < 1.3 * Math.min(...sizes)), same('paragraphs in the original', left, 0)]
  })
  await check('the next press brings the same original back, and one more the translation', async () => {
    const before = await seen('translation-before')
    await press()
    await shown('the original', null)
    const off = far(plain, await seen('translation-off-again'))
    await press()
    await shown('the translation', 'fr')
    const on = far(before, await seen('translation-on-again'))
    return [is(`the original changed (${off})`, off < 0.01), is(`the translation changed (${on})`, on < 0.01)]
  })
  await check('a long press on a sentence shows its original', async () => {
    const at = await page.inside((_window, { reader, translation }) => {
      const n = reader.spreadPages().right ?? reader.pageHere()
      const { lines, W, H } = translation.leaf(n).placed
      const line = lines[Math.floor(lines.length / 2)]
      const box = line.boxes[1] ?? line.boxes[0]
      const share = line.block.said.shares.find(({ k }) => k === box.k)
      return { point: reader.pagePx(n, (box.x + box.w / 2) / W, (line.y - 0.3 * line.size) / H), text: line.block.whole.slice(...share.span).trim() }
    })
    const move = (type) => page.send('Input.dispatchMouseEvent', { type, x: at.point[0], y: at.point[1], button: 'left', buttons: 1, clickCount: 1 })
    await move('mousePressed')
    const said = await page.until('the original sentence', (window) => { const slip = window.document.getElementById('tablet-slip'); return slip?.checkVisibility() && slip.querySelector('p')?.textContent }, { inside: true })
    await page.picture('translation-sentence')
    await move('mouseReleased')
    await page.key('Escape', 'Escape', 27)
    return same('the sentence', said, at.text)
  })
  await check('a marker works on the original words, and the translation comes back after it', async () => {
    await page.inside((_window, { reader }) => reader.setTool('yellow'))
    await page.until('the original under the marker', (_window, { reader }) => Object.values(reader.spreadPages()).filter(Boolean).every((n) => { const { h, pending } = reader.pages.get(n) ?? {}; return h && !pending }), { ms: SLOW_MS, inside: true })
    const off = far(plain, await seen('translation-marker'))
    await page.inside((_window, { reader }) => reader.setTool(null))
    await shown('the translation', 'fr')
    return is(`another page lies under the marker (${off})`, off < 0.02)
  })
  await check('a right-click on the sign opens the settings, and each of them changes the page', async () => {
    await openSettings(page, 'rb-translate')
    const wrong = [await tooBig(page, '#panel'), await letters(page, '#panel'), await strangers(page), await inGlass(page, '#panel')]
    await page.see('translation-settings')
    const states = () => page.inside((_window, { reader, translation }) => { const { lines, images } = translation.leaf(reader.spreadPages().right ?? reader.pageHere()).placed; return { size: lines[0].size, images: images.length } })
    const first = await states()
    await setIn(page, '[data-k="size"]', 0.8)
    await shown('smaller letters', 'fr')
    const small = await states()
    await setIn(page, '[data-switch="both"]')
    await page.until('both texts', (_window, { reader, translation }) => translation.leaf(reader.spreadPages().right ?? reader.pageHere()).placed?.images.length, { ms: SLOW_MS, inside: true })
    await wait(600)
    await page.picture('translation-both')
    const both = await states()
    await setIn(page, '[data-switch="both"]')
    await setIn(page, '[data-k="size"]', 1)
    await shown('the translation', 'fr')
    return [...wrong, is(`the letters stay ${first.size}`, small.size < first.size), same('the images in place', first.images, 0), is('the original is gone', both.images > 20)]
  })
  await check('another language needs a second word, and a book has three changes', async () => {
    const state = () => page.inside((window) => {
      const { document } = window
      const seen = (part) => { const el = document.querySelector(`#panel ${part}`); return el?.checkVisibility() ? el.textContent.trim() : '' }
      return { says: seen('[data-part="sure"] p'), go: seen('[data-go]'), left: document.querySelectorAll('#panel .left .on').length, open: [...document.querySelectorAll('#panel select option')].filter(({ disabled }) => !disabled).map(({ value }) => value).sort() }
    })
    const change = async (to) => {
      await setIn(page, 'select', to)
      const asked = await state()
      await page.tap('the button that translates', (window) => window.document.querySelector('#panel [data-go]'), { inside: true })
      return [asked.says, (await shown(to, to)).wrong]
    }
    const before = await state()
    await setIn(page, 'select', 'es')
    const asked = await state()
    await page.picture('translation-change')
    await page.tap('the button Cancel', (window) => window.document.querySelector('#panel [data-stay]'), { inside: true })
    const stayed = [(await state()).go, (await shown('the translation', 'fr')).wrong]
    const changes = []
    for (const to of ['es', 'de', 'it']) changes.push(await change(to))
    const last = await state()
    await page.picture('translation-last-change')
    await setIn(page, 'select', 'fr')
    const { wrong } = await shown('the language before', 'fr')
    const refused = await page.inside((_window, { translation }) => translation.direct('ko'))
    await page.inside((_window, { ui }) => ui.closePanel())
    return [
      same('the changes at the start', before.left, 3), same('the question', [asked.says, asked.go], ['2 changes left after this one.', 'Translate into Español']), same('after Cancel', stayed, ['', []]),
      same('the changes', changes, [['2 changes left after this one.', []], ['One change left after this one.', []], ['This is the last change for this book.', []]]),
      same('the end', [last.left, last.open], [0, ['de', 'es', 'fr', 'it']]), wrong, same('a fourth change', refused, false),
    ]
  })
  await check('the next visit has the same translation, and another book its own state', async () => {
    await wait(1200)
    await page.visit(`/read/${pdf.id}`)
    await page.reading(pdf.id)
    const { wrong } = await shown('the translation', 'fr')
    await page.visit(`/read/${txt.id}`)
    await page.reading(txt.id)
    await shown('the original', null)
    return wrong
  })
  await check('an EPUB is translated in its own lines', async () => {
    await page.visit(`/read/${epub.id}`)
    await page.reading(epub.id)
    await page.inside((_window, { reader }) => reader.goToPage(9))
    await atRest(page)
    await page.inside((_window, { translation }) => translation.direct('fr'))
    const { lines, wrong } = await shown('the translation', 'fr')
    await page.picture('translation-epub')
    return [wrong, is('nothing stands on the page', lines > 10)]
  })
  await check('the first translation switches the X-ray on, and a member who takes it off keeps it off', async () => {
    const isOn = (what, isWanted) => page.until(what, (window, { xray }, isWanted) => window.document.getElementById('rb-xray').getAttribute('aria-pressed') === String(isWanted) && xray.isOn() === isWanted, { ms: SLOW_MS, inside: true, values: [isWanted] })
    const visit = async (id) => { await wait(1200); await page.visit(`/read/${id}`); await page.reading(id) }
    await isOn('the X-ray of the EPUB', true)
    await page.until('names in the language of the page', (_window, { reader, xray }) => xray.isSaid() && Object.values(reader.spreadPages()).filter(Boolean).some((n) => xray.linksOn(n).length), { ms: SLOW_MS, inside: true })
    await page.picture('translation-xray')
    await press()
    await shown('the original', null)
    await isOn('the X-ray of the original', true)
    await pressSign(page, 'rb-xray')
    await isOn('no X-ray', false)
    await press()
    await shown('the translation', 'fr')
    await isOn('still no X-ray', false)
    await visit(txt.id)
    await atRest(page)
    await page.until('the text of the next book', (_window, { translation }) => translation.isHere(), { ms: SLOW_MS, inside: true })
    await page.inside(async (window, folio) => {
      const { reader, translation } = folio
      const send = window.fetch
      window.fetch = async (path, ...how) => {
        const answer = await send.call(window, path, ...how)
        if (String(path).endsWith('/translation/direction')) await folio.resetText(reader.meta.id, reader.meta.text?.choice ?? {})
        return answer
      }
      await translation.begin()
      await translation.direct('fr')
      window.fetch = send
    })
    await page.until('another book in French, set again while the language was saved', (window, { translation }) => window.document.getElementById('rb-translate').getAttribute('aria-pressed') === 'true' && translation.bookChoice().to === 'fr', { ms: SLOW_MS, inside: true })
    await isOn('no X-ray in the next book', false)
    await visit(pdf.id)
    await isOn('the X-ray of the first book', true)
    await pressSign(page, 'rb-xray')
    await isOn('no X-ray in the first book', false)
    await pressSign(page, 'rb-xray')
    await isOn('the X-ray again', true)
    return []
  })
  tell('no errors in a translated book', page.problems.filter((text) => !EXPECTED.test(text)))
  await page.close()
  const small = await Page.open({ width: 360, height: 740, phone: true, theme: 'dark' })
  await check('a phone shows it too, with every button on the screen', async () => {
    await small.visit(`/read/${pdf.id}`)
    await small.reading(pdf.id)
    const { wrong } = await shown('the translation', 'fr', small)
    const outside = await small.none((window, folio) => {
      folio.ui.pokeChrome()
      return [...window.document.querySelectorAll('.cap, #tray, #bar .ib')].filter((el) => el.checkVisibility()).filter((el) => { const { left, right, width } = el.getBoundingClientRect(); return left < 0 || right > window.innerWidth + 1 || width < 36 }).map((el) => `${el.id || el.className} is outside the screen or too small`)
    })
    await small.picture('translation-phone')
    await openSettings(small, 'rb-translate')
    const settings = [await tooBig(small, '#panel'), await inGlass(small, '#panel'), await strangers(small)]
    await small.picture('translation-phone-settings')
    return [wrong, outside, ...settings, same('the translation after a long press', (await shown('the translation', 'fr', small)).wrong, [])]
  })
  tell('no errors with a translation on a phone', small.problems.filter((text) => !EXPECTED.test(text)))
  return small.close()
}

async function xray() {
  const { pdf, epub } = items
  const page = await Page.open()
  const marked = (what, isTold, on = page) => on.until(what, (window, { reader, xray, translation }, isTold) => {
    const button = window.document.getElementById('rb-xray')
    const pages = Object.values(reader.solo ? [reader.pageHere()] : reader.spreadPages()).filter(Boolean)
    const isDrawn = ({ h, pending, tex } = {}) => !!tex && !!h && !pending
    if (button.getAttribute('aria-pressed') !== 'true' || button.hasAttribute('aria-busy') || !pages.every((n) => isDrawn(reader.pages.get(n)))) return null
    if (isTold !== xray.isSaid() || isTold && (xray.book().to !== xray.direction() || !xray.items().every(({ said }) => said) || !pages.every((n) => translation.leaf(n)?.placed))) return null
    const marks = pages.flatMap((n) => xray.linksOn(n).map(({ boxes: [box] }) => reader.pagePx(n, (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)))
    return marks.length ? marks : null
  }, { ms: SLOW_MS, inside: true, values: [isTold] })
  const card = (on = page) => on.until('the card', (window) => {
    const el = window.document.getElementById('name-card')
    if (!el?.checkVisibility() || el.querySelector('.waits')) return null
    const { left, top, right, bottom } = el.getBoundingClientRect()
    return { name: el.querySelector('h2').textContent, first: el.querySelector('.first')?.textContent ?? '', is: el.querySelector('.is').textContent, ties: el.querySelectorAll('.ties button').length, facts: el.querySelectorAll('.facts button').length, isInside: left >= 0 && top >= 0 && right <= window.innerWidth && bottom <= window.innerHeight }
  }, { inside: true, ms: SLOW_MS })
  const tapAt = async (on, [x, y]) => {
    if (on.phone) return Promise.all([on.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] }), on.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })])
    await on.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y })
    return Promise.all(['mousePressed', 'mouseReleased'].map((type) => on.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 })))
  }
  const named = (text, isTold) => (isTold ? text.replace(/[^\W\d_]+/g, (word) => [...word].reverse().join('')) : text)
  const NAMES = { lantern: 'The light of the watch.', Orchard: 'The trees behind the wall.' }
  const rightly = ({ name, first, is: said, ties, facts, isInside }, isTold) => {
    const known = Object.keys(NAMES).find((one) => named(one, isTold) === name)
    return [is(`${name} is no name of the book`, !!known), same('the name in the book', first, isTold ? known : ''), same('who it is', said, named(NAMES[known] ?? '', isTold)), is(`${ties} ties and ${facts} places`, ties === 1 && facts > 0), is('the card leaves the screen', isInside)].flat()
  }
  const spread = () => page.inside((_window, { reader }) => Object.values(reader.spreadPages()).filter(Boolean).join())
  const unmarked = async (on = page) => {
    if (await on.inside((_window, { xray }) => xray.isOn())) await pressSign(on, 'rb-xray')
    await on.until('no marks', (window, { reader, xray }) => window.document.getElementById('rb-xray').getAttribute('aria-pressed') === 'false' && Object.values(reader.spreadPages()).filter(Boolean).every((n) => !xray.linksOn(n).length), { inside: true })
  }
  let marks = null
  const opened = await check('one press marks the names of the book on its pages', async () => {
    await page.visit(`/read/${pdf.id}`)
    await page.reading(pdf.id)
    await inTheOriginal(page)
    await page.inside((_window, { reader }) => reader.goToPage(12))
    await atRest(page)
    await unmarked()
    await pressSign(page, 'rb-xray')
    marks = await marked('the marks', false)
    await wait(600)
    await page.picture('xray-marks')
    return [is(`${marks.length} marks`, marks.length >= 2), await inGlass(page, '#bar'), await strangers(page)]
  })
  if (!opened) return page.close()
  await check('a tap on a name opens its card, and the page stays', async () => {
    const before = await spread()
    await tapAt(page, marks[0])
    const first = await card()
    await page.picture('xray-card')
    const wrong = [rightly(first, false), await strangers(page)]
    await page.tap('the other name', (window) => window.document.querySelector('#name-card .ties button'), { inside: true })
    const other = await page.until('the other card', (window, _folio, was) => { const now = window.document.querySelector('#name-card h2').textContent; return now !== was && now }, { inside: true, values: [first.name] })
    await page.tap('the button Back', (window) => window.document.querySelector('#name-card header .ib'), { inside: true })
    const back = await card()
    await page.key('Escape', 'Escape', 27)
    await page.until('no card', (window) => window.document.getElementById('name-card').hidden, { inside: true })
    return [...wrong, same('both names', [first.name, other].sort(), ['Orchard', 'lantern']), same('the first name', back.name, first.name), same('the pages', await spread(), before)]
  })
  const door = (at, on = page) => on.until(`a door that is ${at}`, (window, _folio, at) => {
    const el = window.document.querySelector('#name-card header .door')
    const inside = el?.querySelector('.sleeve > *')
    return el?.dataset.at === at && inside && (inside.tagName === 'CANVAS' || inside.complete) && { name: el.getAttribute('aria-label'), badge: !!el.querySelector('.badge svg'), wide: Math.round(el.getBoundingClientRect().width) }
  }, { inside: true, ms: SLOW_MS, values: [at] })
  const cardOf = async (on, name) => {
    await on.inside((window, { xray }, name) => xray.show(xray.items().find((item) => item.name === name).id, [window.innerWidth / 2, 120, 16]), name)
    return card(on)
  }
  await check('a work that is in the library stands in its card, and a tap opens it', async () => {
    await cardOf(page, 'Orchard')
    const found = await door('here')
    await wait(400)
    await page.picture('xray-door')
    const wrong = [same('the door', found, { name: `Read: ${epub.title}, ${epub.author}`, badge: false, wide: 62 }), await strangers(page)]
    await page.tap('the book', (window) => window.document.querySelector('#name-card .door'), { inside: true })
    await page.reading(epub.id)
    await page.visit(`/read/${pdf.id}`)
    await page.reading(pdf.id)
    await inTheOriginal(page)
    await page.inside((_window, { reader }) => reader.goToPage(12))
    await atRest(page)
    marks = await marked('the marks', false)
    return wrong
  })
  await check('the settings of the X-ray are ours, and hold a list of the names', async () => {
    await openSettings(page, 'rb-xray')
    await page.picture('xray-settings')
    const wrong = [await tooBig(page, '#panel'), await letters(page, '#panel'), await strangers(page), await inGlass(page, '#panel')]
    await setIn(page, '[data-switch="work"]')
    await page.until('one kind of names', (_window, { reader, xray }, most) => { const seen = Object.values(reader.spreadPages()).filter(Boolean).flatMap((n) => xray.linksOn(n)); return seen.length > 0 && seen.length < most }, { ms: SLOW_MS, inside: true, values: [marks.length] })
    await setIn(page, '[data-switch="work"]')
    const count = await page.inside((window) => window.document.querySelector('#panel .way .n').textContent)
    await setIn(page, '.way')
    const names = await page.until('the list', (window) => { const rows = [...window.document.querySelectorAll('#panel [data-list] b')]; return rows.length && rows.map(({ textContent }) => textContent).sort() }, { inside: true })
    await page.picture('xray-names')
    const inList = [await page.inside((window) => window.document.getElementById('panel-name').textContent), await tooBig(page, '#panel'), await strangers(page)]
    await page.tap('the way back', (window) => window.document.getElementById('panel-back'), { inside: true })
    const title = await page.inside((window) => window.document.getElementById('panel-name').textContent)
    await page.inside((_window, { ui }) => ui.closePanel())
    return [...wrong, same('the names', names, ['Orchard', 'lantern']), same('the number of names', count, String(names.length)), same('the titles', [inList[0], title], ['Names', 'X-ray']), ...inList.slice(1)]
  })
  await check('with a translation, the marks and the card speak its language, and a change brings the next one', async () => {
    const wrong = []
    for (const to of ['fr', 'es']) {
      await page.inside((_window, { translation }, to) => translation.direct(to), to)
      const [mark] = await marked(`the marks in ${to}`, true)
      await wait(600)
      await tapAt(page, mark)
      wrong.push(rightly(await card(), true))
      await page.picture(`xray-card-${to}`)
      await page.key('Escape', 'Escape', 27)
    }
    await pressSign(page, 'rb-translate')
    const [mark] = await marked('the marks in the original', false)
    await wait(600)
    await tapAt(page, mark)
    wrong.push(rightly(await card(), false))
    await page.key('Escape', 'Escape', 27)
    return wrong
  })
  await check('a published translation is found after a press, and the names follow it', async () => {
    const row = (at) => page.until(`the published translation (${at})`, (window, _folio, at) => {
      const door = window.document.querySelector('#panel .edition .door')
      return door?.checkVisibility() && door.dataset.at === at && { title: window.document.querySelector('.edition .t').textContent, old: [...window.document.querySelectorAll('.swaps span')].map(({ textContent }) => textContent), now: [...window.document.querySelectorAll('.swaps b')].map(({ textContent }) => textContent), credit: !!window.document.querySelector('#panel .credit') }
    }, { ms: SLOW_MS, inside: true, values: [at] })
    await page.inside((_window, { translation }) => translation.direct('de'))
    await marked('the marks in de', true)
    await openSettings(page, 'rb-translate')
    const before = await row('far')
    const wrong = [await tooBig(page, '#panel'), await letters(page, '#panel')]
    await page.see('published-before')
    await page.tap('the glowing loupe', (window) => window.document.querySelector('#panel .edition .door'), { inside: true })
    const after = await row('nowhere')
    await wait(700)
    await page.picture('published')
    wrong.push(await tooBig(page, '#panel'), await strangers(page), await inGlass(page, '#panel'))
    await page.until('the names in the X-ray', (_window, { xray }, now) => now.every((name) => xray.items().some(({ said }) => said?.name === name)), { ms: SLOW_MS, inside: true, values: [after.now] })
    await page.inside((_window, { ui }) => ui.closePanel())
    await pressSign(page, 'rb-translate')
    await marked('the marks in the original', false)
    return [...wrong, same('the row before the press', [before.old.length, before.credit], [0, false]), same('the corrected names', [after.old, after.now], [['drahcrO'], ['drahcry']]), same('the credit', after.credit, true)]
  })
  await check('the next press takes the marks away, and an EPUB has its own', async () => {
    await unmarked()
    await page.visit(`/read/${epub.id}`)
    await page.reading(epub.id)
    await inTheOriginal(page)
    await page.inside((_window, { reader }) => reader.goToPage(Math.round(reader.meta.pages * 0.5)))
    await atRest(page)
    await unmarked()
    await pressSign(page, 'rb-xray')
    const own = await marked('the marks in the EPUB', false)
    await wait(600)
    await page.picture('xray-epub')
    await tapAt(page, own[0])
    return rightly(await card(), false)
  })
  tell('no errors with the X-ray', page.problems.filter((text) => !EXPECTED.test(text)))
  await page.close()
  const small = await Page.open({ width: 360, height: 740, phone: true, theme: 'dark' })
  await check('a phone has the marks, the card and the settings', async () => {
    await small.visit(`/read/${epub.id}`)
    await small.reading(epub.id)
    const own = await marked('the marks on a phone', false, small)
    await wait(900)
    await tapAt(small, own[0])
    const wrong = rightly(await card(small), false)
    await small.picture('xray-phone-card')
    await cardOf(small, 'Orchard')
    wrong.push(same('the door to a book that is not here', await door('nowhere', small), { name: 'Add to vault: Orchard (Harbour Classics), Leila Haddad, 1987', badge: true, wide: 62 }))
    await small.picture('xray-phone-door')
    await small.inside((window) => window.dispatchEvent(new window.Event('resize')))
    await openSettings(small, 'rb-xray')
    await small.picture('xray-phone-settings')
    const settings = [await tooBig(small, '#panel'), await inGlass(small, '#panel'), await strangers(small)]
    return [...wrong, ...settings, same('the marks after a long press', (await marked('the marks', false, small)).length > 0, true)]
  })
  tell('no errors with the X-ray on a phone', small.problems.filter((text) => !EXPECTED.test(text)))
  return small.close()
}

const AFTER_PICK_MS = 400

async function beyond() {
  const { pdf, epub } = items
  const pickLine = (page) => page.inside(async (window, { reader }) => {
    const n = reader.pageHere()
    const words = await new Promise((done) => { const now = reader.text.words(n, done); if (now) done(now) })
    const { a, b } = words.lines.find(({ a, b }) => b - a > 30)
    reader.pick(n, words, a, b - 1)
    reader.offerPicked()
    return reader.pickedText()
  })
  const open = async (page) => {
    await page.visit(`/read/${pdf.id}`)
    await page.reading(pdf.id)
    await inTheOriginal(page)
    await page.inside((_window, { reader }) => reader.goToPage(12))
    await atRest(page)
    const text = await pickLine(page)
    await wait(AFTER_PICK_MS)
    await page.tap('the loupe over the words', (window) => window.document.querySelector('#picked [data-act="find"]'), { inside: true })
    await page.until('the line in this book', (window) => window.document.querySelectorAll('#f-finds > *').length > 0, { ms: SLOW_MS, inside: true })
    return text
  }
  const glow = (window) => window.document.querySelector('.find .glow')
  const found = (page) => page.until('the books with this line', (window) => {
    const all = [...window.document.querySelectorAll('#f-beyond figure')]
    return all.length && !window.document.querySelector('#f-beyond .waits') && all.map((el) => ({ hit: el.querySelector('b').textContent, title: el.querySelector('cite').textContent, at: el.querySelector('.source').dataset.at }))
  }, { ms: SLOW_MS, inside: true })
  const look = async (page) => [await tooBig(page, '#panel'), await letters(page, '#panel'), await strangers(page)]
  const page = await Page.open()
  await check('the second press of the loupe looks beyond the book, and each find shows the line', async () => {
    await open(page)
    const quiet = await page.inside((window) => [window.document.querySelector('.find .glow').getAttribute('aria-pressed'), window.document.getElementById('f-beyond').hidden])
    await page.tap('the glowing loupe', glow, { inside: true })
    const finds = await found(page)
    await wait(600)
    await page.picture('beyond')
    return [same('the glow before the press', quiet, ['false', true]), same('the books', finds.map(({ title, at }) => [title, at]), [['Night Ferries and Other Short Crossings of the Inner Sea', 'nowhere'], [epub.title, 'here']]), same('the line of our book', finds[1].hit.startsWith(knownLine.slice(0, 20)), true), ...await look(page)]
  })
  await check('the next press stays in the book, and a known line asks nothing', async () => {
    await page.tap('the glowing loupe', glow, { inside: true })
    const off = await page.inside((window) => window.document.getElementById('f-beyond').hidden)
    await page.tap('the glowing loupe', glow, { inside: true })
    return [same('the finds', off, true), same('the books', (await found(page)).length, 2)]
  })
  await check('a book of the library opens at the line', async () => {
    await page.tap('our book', (window) => window.document.querySelector('#f-beyond .source[data-at="here"]'), { inside: true })
    await page.reading(epub.id)
    const at = await page.until('the line in our book', (window, { reader, ui }) => reader.search?.hits?.length && { q: reader.search.q, panel: ui.panelMode, glows: !!window.document.querySelector('.find[data-glows]')?.checkVisibility() }, { ms: SLOW_MS, inside: true })
    await wait(600)
    await page.picture('beyond-opened')
    return [same('the words', knownLine.startsWith(at.q), true), same('the panel', at.panel, null), same('the glow', at.glows, false)]
  })
  tell('no errors beyond the book', page.problems.filter((text) => !EXPECTED.test(text)))
  await page.close()
  const small = await Page.open({ width: 360, height: 740, phone: true, theme: 'dark' })
  await check('a phone looks beyond the book too', async () => {
    await open(small)
    await small.tap('the glowing loupe', glow, { inside: true })
    const finds = await found(small)
    await wait(600)
    await small.picture('beyond-phone')
    return [same('the books', finds.length, 2), ...await look(small)]
  })
  tell('no errors beyond the book on a phone', small.problems.filter((text) => !EXPECTED.test(text)))
  return small.close()
}

const WORD_OF_ALL = 'lantern'

async function own() {
  const { pdf, epub, txt } = items
  const open = async (page, item, words) => {
    await page.visit(`/read/${item.id}`)
    await page.reading(item.id)
    await page.inside((_window, { ui }, words) => ui.openSearch(words), words)
  }
  const books = (page, least = 1) => page.until('our other books', (window, _app, least) => {
    const all = [...window.document.querySelectorAll('#f-own .volume')]
    return all.length >= least && all.map((el) => [el.querySelector('cite').textContent, [...el.querySelectorAll('b')].map((b) => b.textContent).join(' '), !!el.querySelector('.sleeve :is(img, canvas)')])
  }, { ms: SLOW_MS, inside: true, values: [least] })
  const settled = (page, item) => page.until('the find in the other book', (_window, { reader }) => reader.search?.at >= 0 && { q: reader.search.q, page: reader.search.hits[reader.search.at].n, here: reader.pageHere() }, { ms: SLOW_MS, inside: true }).then(async (at) => { await page.reading(item.id); return at })
  const look = async (page) => [await tooBig(page, '#panel'), await letters(page, '#panel'), await strangers(page)]
  const page = await Page.open()
  await check('a word that is all over this book leads to the other books too', async () => {
    await open(page, epub, WORD_OF_ALL)
    const pile = await page.until('the covers below', (window) => { const at = window.document.getElementById('f-pile'); return at.checkVisibility() && [at.getAttribute('aria-label'), at.querySelectorAll('.sleeve').length] }, { ms: SLOW_MS, inside: true })
    await page.picture('own')
    await page.tap('the covers below', (window) => window.document.getElementById('f-pile'), { inside: true })
    const all = await books(page)
    await wait(600)
    await page.picture('own-aside')
    const hides = await page.inside((window) => !window.document.getElementById('f-finds').checkVisibility())
    return [
      same('the button', /^In \d+ of your other books$/.test(pile[0]) && pile[1] > 0, true), same('this book makes room', hides, true), same('this book is not among them', all.some(([title]) => title === epub.title), false),
      same('the covers and the words', all.every(([, said, hasCover]) => hasCover && said.toLowerCase().includes(WORD_OF_ALL)), true), ...await look(page)]
  })
  await check('the button leads back, and a find opens its book at the word', async () => {
    await page.tap('the cover of this book', (window) => window.document.getElementById('f-pile'), { inside: true })
    const back = await page.inside((window) => window.document.getElementById('f-finds').checkVisibility())
    await page.tap('the covers below', (window) => window.document.getElementById('f-pile'), { inside: true })
    await page.tap('the text', (window, _app, title) => { const at = [...window.document.querySelectorAll('#f-own .volume')].find((el) => el.querySelector('cite').textContent === title); at?.scrollIntoView({ block: 'center' }); return at }, { inside: true, values: [txt.title] })
    const at = await settled(page, txt)
    await page.picture('own-opened')
    return [same('this book is back', back, true), same('the word', at.q.toLowerCase(), WORD_OF_ALL)]
  })
  await check('a line opens the other book at its page', async () => {
    await open(page, epub, knownPlace.line)
    const all = await books(page)
    await page.tap('the other book', (window) => window.document.querySelector('#f-own .volume'), { inside: true })
    const at = await settled(page, pdf)
    return [same('the book', all.map(([title]) => title), [pdf.title]), same('the page', at.page, knownPlace.page)]
  })
  await check('an address with a line opens the book there', async () => {
    await page.visit(`/read/${pdf.id}?page=${knownPlace.page}&line=${encodeURIComponent(knownPlace.line)}`)
    const at = await settled(page, pdf)
    return [same('the page', at.page, knownPlace.page), same('the address', await page.run(() => location.pathname + location.search), `/read/${pdf.id}`)]
  })
  await check('a work that can come stands on the shelf as a pale cover, and a press adds it and stops it', async () => {
    const address = await page.run(async () => {
      const { viewerId } = (await (await fetch('/api/v2/client-state')).json()).state
      const csrf = /(?:^|; )babel_csrf=([^;]*)/.exec(document.cookie)?.[1] ?? ''
      const ask = async (path, body, headers) => (await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) })).json()
      const { key } = await ask('/api/v2/desk/agents', { name: 'Claude Code' }, { 'X-CSRF-Token': decodeURIComponent(csrf), 'X-Library-Account': String(viewerId) })
      const tool = async (name, said) => (await ask('/api/v2/mcp', { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: said } }, { Authorization: `Bearer ${key}` })).result.structuredContent
      const { works } = await tool('search_catalogues', { words: ['night ferries'] })
      return (await tool('lay_on_the_shelf', { question: 'What is missing?', finds: works.map(({ work }) => ({ work, reason: 'It can come.' })) })).address
    })
    await page.visit(new URL(address).pathname + new URL(address).search)
    const states = () => [...document.querySelectorAll('.answer[data-open="true"] .adds__one')].map((one) => one.dataset.state)
    const cover = () => { const at = document.querySelector('.answer[data-open="true"] .adds__book'); at?.scrollIntoView({ block: 'center', behavior: 'instant' }); return at }
    await page.until('the pale covers', () => document.querySelectorAll('.answer[data-open="true"] .adds__one').length === 2, { ms: SLOW_MS })
    await wait(900)
    const first = await page.run(states)
    await page.picture('pale')
    await page.tap('the pale cover', cover)
    await page.until('the wait', () => !!document.querySelector('.adds__one[data-state="waits"] .adds__ring'), { ms: SLOW_MS })
    await wait(600)
    const stage = await page.run(() => document.querySelector('.adds__one[data-state="waits"] .adds__stage')?.textContent)
    const offLine = await page.run(() => {
      const middle = (name) => { const box = document.querySelector(`.answer[data-open="true"] .answer__head ${name}`).getBoundingClientRect(); return box.top + box.height / 2 }
      return Math.round(Math.abs(middle('.answer__ask > svg') - middle('> .more')))
    })
    await page.tap('the cover that waits', cover)
    await page.tap('the way out', () => document.querySelector('[role="menuitem"]'))
    await page.until('the plus again', () => !document.querySelector('.adds__one[data-state="waits"]'), { ms: SLOW_MS })
    return [same('at first', first, ['ready', 'ready']), same('the stage', stage, 'Waiting'), same('from the arrow to the line of its button', offLine, 0), same('after the press and the way out', await page.run(states), ['ready', 'ready']), same('the width', await page.run(() => document.documentElement.scrollWidth <= innerWidth), true)]
  })
  await check('an agent lays an answer on the shelf, and its line opens the book', async () => {
    const question = 'Which book has this line?'
    const answer = await page.run(async (book, line, question) => {
      const { viewerId } = (await (await fetch('/api/v2/client-state')).json()).state
      const csrf = /(?:^|; )babel_csrf=([^;]*)/.exec(document.cookie)?.[1] ?? ''
      const ask = async (path, body, headers) => (await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) })).json()
      const { key } = await ask('/api/v2/desk/agents', { name: 'Claude Code', mayLookBeyond: false }, { 'X-CSRF-Token': decodeURIComponent(csrf), 'X-Library-Account': String(viewerId) })
      const tool = async (name, said) => (await ask('/api/v2/mcp', { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: said } }, { Authorization: `Bearer ${key}` })).result
      const found = await tool('find_lines', { words: [`"${line}"`] })
      const refused = await tool('lay_on_the_shelf', { question, finds: [{ book, line: 'This line stands in no book of the library at all.', reason: 'It is made up.' }] })
      const laid = await tool('lay_on_the_shelf', { question, finds: [{ book, line, reason: 'It has the line.' }] })
      return { found: found.structuredContent.lines.map((one) => one.book), refused: refused.isError === true, address: laid.structuredContent?.address }
    }, pdf.id, knownPlace.line, question)
    const address = new URL(answer.address)
    await page.visit(address.pathname + address.search)
    const shown = await page.until('the answer', () => { const at = document.querySelector('.answer[data-open="true"]'); return at?.querySelector('.find__title') && [at.querySelector('.answer__words').textContent, at.querySelector('.find__title').textContent, at.querySelector('.find__reason').textContent] }, { ms: SLOW_MS })
    await wait(900)
    await page.picture('answer')
    await page.tap('the find', () => { const at = document.querySelector('.find__open'); at?.scrollIntoView({ block: 'center', behavior: 'instant' }); return at })
    const at = await settled(page, pdf)
    return [same('the search of the agent', answer.found, [pdf.id]), same('a line that is in no book', answer.refused, true), same('the answer', shown, [question, pdf.title, 'It has the line.']), same('the page', at.page, knownPlace.page)]
  })
  tell('no errors in our other books', page.problems.filter((text) => !EXPECTED.test(text)))
  await page.close()
  const small = await Page.open({ width: 360, height: 740, phone: true, theme: 'dark' })
  await check('a phone leads to the other books too', async () => {
    await open(small, epub, knownPlace.line)
    const all = await books(small)
    await wait(600)
    await small.picture('own-phone')
    return [same('the book', all.length, 1), ...await look(small)]
  })
  tell('no errors in our other books on a phone', small.problems.filter((text) => !EXPECTED.test(text)))
  return small.close()
}

async function pieces() {
  const { scan } = items
  const page = await Page.open()
  const path = `/read/${scan.id}`
  await page.send('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.mostRead = 0
    window.lent = 0
    for (const [{ prototype }, name, look] of [[Blob, 'arrayBuffer', function () { window.mostRead = Math.max(window.mostRead, this.size) }], [MessagePort, 'postMessage', (message) => { window.lent += message?.bytes?.byteLength ?? 0 }]]) {
      const own = prototype[name]
      prototype[name] = function (...how) { look.apply(this, how); return own.apply(this, how) }
    }` })
  const painter = () => page.until('the painter in the background', (window, { reader }) => {
    if (!reader.painters.length) return false
    const { prototype } = reader.painters[0].constructor
    if (window.painted) return true
    window.painted = []
    const { page } = prototype
    prototype.page = async function (how) {
      const picture = await page.call(this, how)
      if (picture) window.painted.push(how.n)
      return picture
    }
    return true
  }, { ms: SLOW_MS, inside: true })
  const paintedAt = async (n, name) => {
    await page.inside((_window, { reader }, n) => reader.goToPage(n), n)
    await atRest(page)
    const seen = await page.until('the pages from the painter', (window, { reader }) => {
      const pages = Object.values(reader.spreadPages()).filter(Boolean)
      return pages.every((n) => { const { h, pending, tex } = reader.pages.get(n) ?? {}; return tex && h && !pending && window.painted.includes(n) }) && pages.map((n) => [n, reader.pagePx(n, 0.5, 0.5)])
    }, { ms: SLOW_MS, inside: true })
    await wait(LIGHT_MS)
    await isPainted(page)
    await page.see(name)
    const colours = await page.run((seen) => seen.map(([n, [x, y]]) => [n, window.seenAt(x, y)]), seen)
    return colours.flatMap(([n, colour]) => is(`page ${n} is ${colour}`, colour.indexOf(Math.max(...colour)) === (n - 1) % 3 && Math.max(...colour) > 1.5 * Math.min(...colour)))
  }
  const read = () => page.inside((window) => ({ most: window.mostRead, lent: window.lent }))
  const inParts = ({ most, lent }) => [is(`${most} bytes were read at once`, most > 0 && most < scan.size / 8), is(`the painter got ${lent} bytes`, lent > 0 && lent < scan.size / 2)]
  const opened = await check('a large scan opens with a painter in the background, which gets only the pieces that it needs', async () => {
    await page.visit(path)
    await page.reading(scan.id)
    await painter()
    const wrong = await paintedAt(12, 'pieces-first')
    return [is(`the scan has only ${scan.size} bytes`, scan.size > 24e6), wrong, inParts(await read()).flat()]
  })
  if (!opened) return page.close()
  await check('a book above the limit of the engine gets no painter, so the memory of a phone is safe', async () => {
    const hired = await page.inside(async (_window, { reader }) => !!await reader.painters[0].constructor.hire({ size: 150e6 + 1 }, {}))
    return is('it has a painter', !hired)
  })
  await check('the copy in the browser opens in the same way', async () => {
    await page.until('the copy in the browser', (id, size) => new Promise((done, failed) => {
      const request = indexedDB.open('folio-library@1')
      request.onerror = () => failed(request.error)
      request.onsuccess = () => {
        const kept = request.result.transaction('files').objectStore('files').get(id)
        kept.onsuccess = () => { request.result.close(); done(kept.result?.blob?.size === size) }
      }
    }), { ms: SLOW_MS, values: [scan.id, scan.size] })
    await page.visit(path)
    await page.reading(scan.id)
    await painter()
    const wrong = await paintedAt(70, 'pieces-kept')
    const asked = await page.inside((window) => window.performance.getEntriesByType('resource').filter(({ name }) => name.endsWith('/download')).length)
    return [wrong, inParts(await read()).flat(), same('the downloads', asked, 0)]
  })
  tell('no errors and no words of the painter with a large scan', [...page.problems.filter((text) => !EXPECTED.test(text)), ...page.warnings])
  return page.close()
}

const STEPS = { desktop, covers, printedPages, links, samePage, twoForms, phone, shelfLights, lights, tablet, notebook, translation, xray, beyond, own, pieces }
const began = Date.now()
await run(parts.map((part) => STEPS[part]))
await within(STEP_MS, 'Chrome (end)', send('Browser.close')).catch(() => {})
console.log(`# ${counts.number - counts.failures} of ${counts.number} in ${Math.round((Date.now() - began) / 1000)} s`)
process.exit(counts.failures ? 1 : 0)
