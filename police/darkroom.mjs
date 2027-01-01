import { spawn } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { until, wait, within } from '../tools/reader_answers.mjs'

const { base, chrome, profile, measure, pages } = JSON.parse(readFileSync(0, 'utf8'))
const SLOW_MS = 45_000
const REST_MS = 300
const AT_ONCE = 3
const WIDTH = 900
const QUALITY = 0.82
const SHAPES = { desk: { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false }, phone: { width: 390, height: 844, deviceScaleFactor: 2, mobile: true } }

const browser = spawn(chrome, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows', '--disable-background-timer-throttling', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'], windowsHide: true })
process.once('exit', () => browser.kill('SIGKILL'))
const address = await within(SLOW_MS, 'Chrome (start)', new Promise((found, failed) => {
  let said = ''
  browser.stderr.on('data', (part) => { said += part; const match = said.match(/ws:\/\/\S+/); if (match) found(match[0]) })
  browser.once('exit', () => failed(new Error(`Chrome did not start: ${said.slice(-400)}`)))
}))
const line = new WebSocket(address)
await within(SLOW_MS, 'Chrome (connection)', new Promise((open, failed) => { line.onopen = open; line.onerror = () => failed(new Error('Chrome does not answer')) }))
const asked = new Map()
const heard = new Map()
let count = 0
line.onmessage = ({ data }) => {
  const { id, result, error, method, params, sessionId } = JSON.parse(data)
  if (!id) return heard.get(sessionId)?.(method, params)
  const [done, failed] = asked.get(id)
  asked.delete(id)
  if (error) failed(new Error(error.message)); else done(result)
}
const send = (method, params = {}, sessionId = undefined) => within(SLOW_MS, method, new Promise((done, failed) => { count += 1; asked.set(count, [done, failed]); line.send(JSON.stringify({ id: count, method, params, sessionId })) }))

const ruler = readFileSync(measure, 'utf8').replace(/^export /gm, '')

async function open({ session, shape }) {
  const { browserContextId } = await send('Target.createBrowserContext')
  await send('Storage.setCookies', { browserContextId, cookies: [{ name: 'babel_session', value: session, url: base, httpOnly: true, sameSite: 'Lax' }] })
  const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId })
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
  const errors = new Set()
  heard.set(sessionId, (method, params) => {
    if (method === 'Runtime.exceptionThrown') errors.add((params.exceptionDetails.exception?.description ?? params.exceptionDetails.text).slice(0, 300))
    if (method !== 'Runtime.consoleAPICalled' || params.type !== 'error' && !['translation', 'page'].includes(params.args[0]?.value)) return
    const text = params.args.map((part) => part.value ?? part.description).join(' ')
    if (!text.includes('cancelled')) errors.add(text.slice(0, 300))
  })
  const say = (method, params) => send(method, params, sessionId)
  for (const domain of ['Page', 'Runtime']) await say(`${domain}.enable`)
  await say('Emulation.setDeviceMetricsOverride', SHAPES[shape])
  if (shape === 'phone') await say('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 })
  await say('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }, { name: 'prefers-reduced-motion', value: 'reduce' }] })
  await say('Page.addScriptToEvaluateOnNewDocument', { source: "try { localStorage.setItem('babel.live.privacy.v1', '1') } catch {}" })
  const run = async (job, ...values) => {
    const { result, exceptionDetails } = await say('Runtime.evaluate', { expression: `(${job})(${values.map((value) => JSON.stringify(value)).join(',')})`, awaitPromise: true, returnByValue: true })
    if (exceptionDetails) throw new Error((exceptionDetails.exception?.description ?? exceptionDetails.text).split('\n')[0])
    return result.value
  }
  const inside = (job, ...values) => run(`(...values) => { const { contentWindow } = document.querySelector('.reader__frame'); return (${job})(contentWindow.folio, contentWindow, ...values) }`, ...values)
  const reach = (what, job, ...values) => until(what, () => inside(job, ...values), { ms: SLOW_MS, every: 100, describe: async () => `${await inside(stateOf, values[0])} ${[...errors].slice(-2).join(' | ')}` })
  return { errors, say, run, inside, reach, close: () => send('Target.disposeBrowserContext', { browserContextId }) }
}

const stateOf = ({ reader, translation }, _window, n) => {
  const { tex, h, pending } = reader.pages.get(n) ?? {}
  const { to, isReady, isOver, placed, busy } = translation.leaf(n) ?? {}
  return JSON.stringify({ at: reader.pageHere(), tex: !!tex, h, pending, waiting: reader.carrier.jobs.length, to, isReady, isOver, busy, isPlaced: !!placed })
}

const isAtRest = ({ reader, translation }, _window, n, to) => {
  const page = reader.pages.get(n)
  const leaf = translation.leaf(n)
  return leaf?.to === to && leaf.isReady && !!leaf.placed && !!page?.tex && page.h > 0 && !page.pending && !reader.carrier.jobs.length
}

const pictureOf = ({ reader, renderer }, window, n, width, quality) => {
  const { tex } = reader.pages.get(n)
  if (!renderer.properties.get(tex).__webglTexture) renderer.initTexture(tex)
  const gl = renderer.getContext()
  const { W, H } = tex.userData.W ? tex.userData : { W: tex.image.width, H: tex.image.height }
  const before = gl.getParameter(gl.FRAMEBUFFER_BINDING)
  const own = gl.createFramebuffer()
  gl.bindFramebuffer(gl.FRAMEBUFFER, own)
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, renderer.properties.get(tex).__webglTexture, 0)
  const dots = new Uint8Array(W * H * 4)
  gl.readPixels(0, 0, W, H, gl.RGBA, gl.UNSIGNED_BYTE, dots)
  gl.bindFramebuffer(gl.FRAMEBUFFER, before)
  gl.deleteFramebuffer(own)
  const full = new window.OffscreenCanvas(W, H)
  full.getContext('2d').putImageData(new window.ImageData(new Uint8ClampedArray(dots.buffer), W, H), 0, 0)
  const small = window.document.createElement('canvas')
  small.width = Math.min(width, W)
  small.height = Math.round(H * small.width / W)
  const pen = small.getContext('2d')
  pen.fillStyle = '#fff'
  pen.fillRect(0, 0, small.width, small.height)
  pen.translate(0, small.height)
  pen.scale(1, -1)
  pen.imageSmoothingQuality = 'high'
  pen.drawImage(full, 0, 0, small.width, small.height)
  return small.toDataURL('image/jpeg', quality).split(',')[1]
}

const sheetOf = ({ translation }, _window, n) => {
  const short = (value) => (typeof value === 'number' ? Math.round(value * 1e4) / 1e4 : value)
  const some = (from, names) => Object.fromEntries(names.filter((name) => from[name] !== undefined && from[name] !== null).map((name) => [name, short(from[name])]))
  const { read, placed } = translation.leaf(n)
  const PLACE = ['x0', 'x1', 'y0', 'y1', 'base', 'h']
  const whose = (block) => read.blocks.findIndex((one) => one === block || one.lines[0] === block?.lines?.[0])
  return {
    source: {
      isTyped: read.isTyped, tilt: read.tilt ?? 0,
      lines: read.words.lines.map((line) => ({ text: read.words.str.slice(line.a, line.b), ...some(line, PLACE) })),
      blocks: read.blocks.map((block) => ({ ...some(block, ['kind', 'align', 'column', 'indent', 'from', 'to', ...PLACE]), font: block.font?.id, rows: block.lines.length, text: block.text })),
    },
    set: {
      W: placed.W, H: placed.H,
      lines: placed.lines.map((line) => ({ block: whose(line.block), ...some(line, ['x0', 'x1', 'x', 'y', 'size', 'isDown']), text: (line.boxes ?? []).map((box) => box.text).join('') })),
      kept: placed.others.map((line) => ({ text: read.words.str.slice(line.a, line.b), ...some(line, PLACE) })),
      left: (placed.left ?? []).map(whose),
    },
  }
}

async function develop({ item, page, to, layout, shape, out, session }) {
  const began = Date.now()
  let n = page
  let numbers = null
  let tab = null
  const errors = []
  try {
    tab = await open({ session, shape })
    await tab.say('Page.navigate', { url: `${base}/read/${item}` })
    await until('the book', () => tab.run((item) => { const folio = document.querySelector('.reader__frame')?.contentWindow?.folio; return !!folio?.reader?.isOpen && folio.reader.phase === 'reading' && folio.reader.meta.id === item }, item), { ms: SLOW_MS, every: 100, describe: async () => [...tab.errors].slice(-2).join(' | ') })
    n = await tab.inside(({ reader }, _window, page) => ((page - 1) % (reader.meta.pages || page)) + 1, page)
    await tab.inside(async ({ reader, translation }, _window, n, layout) => {
      reader.goToPage(n)
      await translation.begin()
      if (layout !== translation.choice.layout) translation.change({ layout })
    }, n, layout)
    const answer = await tab.reach(`the translation into ${to}`, async ({ translation }, _window, _n, to) => {
      await translation.learnTheTongue()
      return await translation.direct(to) ? 'yes' : translation.tongue()
    }, n, to)
    if (answer !== 'yes') return { page: n, numbers: null, errors: [`a book in ${answer} has no translation into ${to}`], seconds: (Date.now() - began) / 1000, isFinal: true }
    await tab.reach(`page ${n}`, isAtRest, n, to)
    await wait(REST_MS)
    await tab.reach(`page ${n}`, isAtRest, n, to)
    numbers = await tab.inside(`({ translation }, _window, n) => { ${ruler}; const sheet = translation.leaf(n).placed; return numbersOf(sheet, sheet.blocks) }`, n)
    writeFileSync(out, Buffer.from(await tab.inside(pictureOf, n, WIDTH, QUALITY), 'base64'))
    writeFileSync(out.replace(/\.jpg$/, '.json'), JSON.stringify(await tab.inside(sheetOf, n)))
  } catch (failure) { errors.push(failure.message.slice(0, 400)) } finally { await tab?.close().catch(() => {}) }
  return { page: n, numbers, errors: [...errors, ...tab?.errors ?? []], seconds: (Date.now() - began) / 1000 }
}

const made = []
const left = pages.map((page, at) => [page, at])
await Promise.all(Array.from({ length: AT_ONCE }, async () => {
  for (let next = left.shift(); next; next = left.shift()) made[next[1]] = await develop(next[0])
}))
for (const [at, page] of pages.entries()) if (!made[at].numbers && !made[at].isFinal) made[at] = await develop(page)
process.stdout.write(`${JSON.stringify(made)}\n`, () => process.exit(0))
