import { InkLayer, TOOL_KIND } from '../js/ink.js'
import { PageTextures } from '../js/pagetex.js'
import { renderQueue } from '../js/pdfdoc.js'
import { hyphensFor } from '../js/type/hyphen.js'
import { alongLine } from '../js/words.js'
import { OPS } from '../vendor/pdfjs/pdf.min.mjs'
import { call } from './account.js'
import { isEast, setPage } from './fit.js'
import { evenSizes, isUneven, spotsOf } from './caps.js'
import { blocksOf, chain, inOrder, languageOf, moveLines, pieceOf, sharesOf } from './flow.js'
import { itemOf } from './forms.js'
import { drawMarks } from './nameline.js'
import { letGo, lineInk, overprint } from './overprint.js'
import { sign, tellOnce } from './signs.js'
import * as witness from './witness.js'
import { host } from './realm.js'
import * as slip from './slip.js'
import { faceFor, fontsOf, heightOf, isHeavy, load, recognise, remember, remembered, rulerFor, styleBlocks, styleInPrint, wordShapes } from './typeface.js'
import { closest, isTranslated, movedTo, ownWords, sentenceAt } from './placed.js'
import { inkMap, offsetsOf, straightened, tiltOf } from './straight.js'
import { isTypeSeen } from './visible.js'
import { wording } from './wording.js'

const HIGH = 1000
const WORDS_MS = 9000
const HOLD_MS = 420
const SAVE_MS = 700
const AGAIN_MS = 6000
const TURN_MS = 160
const AHEAD = [1, 2]
const MOST_PAGES = 40
const STUDY_LINES = 26
const TONES = 'folio.translation.tones'
const TONE_SHARE = 0.35
const TONES_LEAST = 4
const TONES_MOST = 80
const START = { layout: 'place', face: 'auto', ink: 'print', heads: true, notes: true, captions: true, size: 1, faint: 0.6, pairs: {}, xray: {}, books: {} }
const PARTS = { head: 'heads', note: 'notes', caption: 'captions' }
export const ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.6 5.9h9.2M8.2 3.7v2.2M11 5.9c-.8 3.6-3.4 6.4-7 8M5.4 8.9c1 2.2 3 4.1 5.5 5"/><path d="m11.6 20.4 4.1-10.2 4.1 10.2M13 17.1h5.4"/></svg>'

const PATTERNS = new URL('../assets/type/hyph-en.txt', import.meta.url).href

const wait = (ms) => new Promise((done) => setTimeout(done, ms))

const keptTones = () => { try { return JSON.parse(localStorage.getItem(TONES)) ?? {} } catch { return {} } }

export const translation = { app: null, said: null, choice: { ...START }, listeners: new Set() }

export function matched(languages, wanted) {
  const known = languages.map(({ id }) => id)
  for (const one of wanted) {
    const plain = String(one).replace('_', '-')
    if (/^zh\b/i.test(plain)) return /hant|tw|hk|mo/i.test(plain) ? 'zh-Hant' : 'zh-Hans'
    if (/^(?:no|nn|nb)\b/i.test(plain)) return 'nb'
    const found = known.find((id) => id.toLowerCase() === plain.toLowerCase()) ?? known.find((id) => id === plain.split('-')[0].toLowerCase())
    if (found) return found
  }
  return null
}

export const sameTongue = (one, other) => !!one && !!other && one.split('-')[0] === other.split('-')[0]

export function connect(folio) {
  translation.app = folio
  folio.translation = translation
  const app = folio
  const { reader, ui } = app
  const own = sign({ id: 'rb-translate', icon: ICON, before: document.getElementById('rb-bookmark'), press, settings: () => translation.open?.() })
  let book = null
  let isAsleep = false
  let saving = null
  let told = 0
  const dressing = new WeakMap()
  witness.connect(() => book && { item: book.item, visit: book.visit, to: target(), layout: translation.choice.layout, shape: witness.pageShape() }, { enabled: host?.police === true })
  const texts = wording({
    ask: (body) => call('POST', '/translation/text', body),
    pause: wait,
    say: (message) => {
      if (!message || Date.now() - told < 20_000) return
      told = Date.now()
      ui.toast(message, 5000)
    },
  })

  const heard = () => { for (const listener of translation.listeners) listener() }
  const isEnabled = () => !!translation.said?.enabled
  const bookChoice = (mine = book) => (mine && translation.choice.books[mine.item]) || {}
  const target = () => bookChoice().to ?? null
  const isWanted = (mine = book) => !!mine && isEnabled() && !!bookChoice(mine).on && !!bookChoice(mine).to && !sameTongue(mine.tongue, bookChoice(mine).to)
  const isShown = () => isWanted() && !isAsleep
  const isHere = (mine) => book === mine && reader.isOpen && reader.visit === mine.visit
  const place = () => reader.d.Wp / reader.d.Hp

  let unsaved = {}
  function send(tries = 0) {
    const patch = unsaved
    saving = null
    unsaved = {}
    call('PUT', '/translation/choice', patch).catch((failure) => {
      if (tries > 2 || failure.status && failure.status < 500) return console.warn('translation', failure.message)
      unsaved = joined(patch, unsaved)
      saving ??= setTimeout(send, AGAIN_MS, tries + 1)
    })
  }
  const joined = (one, other) => ({
    ...one, ...other, ...(one.xray || other.xray ? { xray: { ...one.xray, ...other.xray } } : {}),
    ...(one.books || other.books ? { books: Object.fromEntries([...new Set([...Object.keys(one.books ?? {}), ...Object.keys(other.books ?? {})])].map((name) => [name, { ...one.books?.[name], ...other.books?.[name] }])) } : {}),
  })
  function save(patch) {
    unsaved = joined(unsaved, patch)
    clearTimeout(saving)
    saving = setTimeout(send, SAVE_MS)
  }

  let beginning = null
  const begin = () => (beginning ??= learn().finally(() => { if (!translation.said) beginning = null }))

  async function learn() {
    try {
      const said = await call('GET', '/translation/choice')
      translation.said = said
      translation.choice = joined({ ...START, ...said.choice }, unsaved)
    } catch (failure) {
      if (failure.status !== 404) console.warn('translation', failure.message)
      return null
    }
    return translation.said
  }

  function wear() {
    const isBusy = isWanted() && visible().some((n) => { const leaf = book.pages.get(n); return !leaf || !leaf.isReady && !leaf.isOver })
    own.show({ isHidden: !book || !isEnabled(), isOn: isWanted(), isBusy, name: isWanted() ? 'Show the original' : 'Translate' })
    heard()
  }

  const visible = () => (reader.isOpen && reader.phase !== 'closing' ? Object.values(reader.solo ? { here: reader.pageHere() } : reader.spreadPages()).filter(Boolean) : [])

  const wordsOn = (page) => new Promise((done) => {
    if (page < 1 || page > reader.meta.pages) return done(null)
    const limit = setTimeout(done, WORDS_MS, null)
    const tell = (words) => { clearTimeout(limit); done(words ?? null) }
    const words = reader.text?.words(page, tell)
    if (words) tell(words)
  })

  const isPrintedType = (sheet) => sheet.getOperatorList().then((steps) => isTypeSeen(steps, OPS, sheet.view), () => !!reader.press)

  async function linesOn(n) {
    const words = await wordsOn(n)
    if (!isUneven(words)) return words && inOrder(words)
    const sheet = await reader.doc.getPage(n)
    return inOrder(evenSizes(words, spotsOf((await sheet.getTextContent()).items, sheet.getViewport({ scale: 1 }), place())))
  }

  async function readLeaf(mine, n) {
    const [before, words, after] = await Promise.all([linesOn(n - 1), linesOn(n), linesOn(n + 1)])
    if (!isHere(mine) || !words) return null
    const sheet = await reader.doc.getPage(n)
    const isTyped = await isPrintedType(sheet)
    const fonts = await fontsOf(sheet, { isTyped })
    const blocks = chain(blocksOf(words), before && blocksOf(before), after && blocksOf(after))
    const measure = isTyped ? (text, font) => ruler(faceFor(font.id ? font : { ...font, id: 'times' }, 'en', 'auto', translation.said.faces.ready))(text) : null
    if (measure) await Promise.all([...new Set(fonts.items.map(({ fontName }) => fontName))].map((name) => { const font = fonts.fontAt(name); return font.id && load(faceFor(font, 'en', 'auto', translation.said.faces.ready), 'aeghnost', translation.said.faces.address) }))
    styleBlocks(blocks, { ...fonts, viewport: sheet.getViewport({ scale: 1 }), place: place(), measure })
    const lettersOf = (some) => some.reduce((sum, { text }) => sum + text.length, 0)
    const isNamed = isTyped && lettersOf(blocks.filter(({ font }) => font?.id)) > 0.5 * lettersOf(blocks)
    if (!mine.tongue) {
      mine.tongue = languageOf(blocks.map(({ text }) => text).join('\n'))
    }
    return { words, blocks, isTyped: isNamed }
  }

  const rulers = new Map()
  function ruler(face) {
    if (!rulers.has(face.name)) rulers.set(face.name, rulerFor(face))
    return rulers.get(face.name)
  }

  const takesPart = ({ kind }) => !PARTS[kind] || translation.choice[PARTS[kind]] !== false

  function leafOf(mine, n) {
    if (!mine.pages.has(n)) {
      if (mine.pages.size >= MOST_PAGES) {
        const far = [...mine.pages.keys()].sort((a, b) => Math.abs(b - n) - Math.abs(a - n))[0]
        mine.pages.delete(far)
      }
      mine.pages.set(n, { n, read: null, isReady: false, isOver: false, sheet: null })
    }
    return mine.pages.get(n)
  }

  const shareOf = (n) => Math.min(1, Math.max(0, (n - 0.5) / Math.max(1, reader.meta?.pages ?? 1)))

  async function read(mine, n) {
    const leaf = leafOf(mine, n)
    leaf.reading ??= readLeaf(mine, n).then((found) => { leaf.read ??= found; if (!found) leaf.reading = null; return leaf.read }, (failure) => { leaf.reading = null; throw failure })
    return leaf.reading
  }

  async function bring(mine, n, { ahead = false, fresh = false, late = false } = {}) {
    const leaf = leafOf(mine, n)
    const to = target()
    if (leaf.busy === to && !fresh) {
      if (!ahead) leaf.isUrgent = true
      return leaf.done
    }
    leaf.busy = to
    leaf.isOld = false
    leaf.done = (async () => {
      try {
        await read(mine, n)
        if (!leaf.read || !isHere(mine)) { leaf.isOver = true; return }
        leaf.isEmpty = !leaf.read.blocks.length
        const blocks = leaf.read.blocks.filter(takesPart)
        const wanted = () => isHere(mine) && isWanted(mine) && target() === to && mine.pages.get(n) === leaf
        const isWhole = await texts.bring(blocks.map(pieceOf), { book: mine.item, to, ahead, fresh, late, at: shareOf(n), isWanted: wanted })
        if (!wanted() || late && !isWhole) return
        leaf.isReady = isWhole
        leaf.isOver = !isWhole
        leaf.sheet = null
        leaf.to = to
        repaint([n])
      } catch (failure) {
        leaf.isOver = true
        console.warn('translation', failure.message)
        if (isHere(mine) && visible().includes(n) && Date.now() - told > 20_000) {
          told = Date.now()
          ui.toast(failure.status === 503 ? failure.message : 'The translation could not be loaded.', 5000)
        }
      } finally {
        if (leaf.busy === to) leaf.busy = null
        wear()
      }
    })()
    return leaf.done
  }

  const isDone = (leaf) => leaf && leaf.to === target() && (leaf.isReady || leaf.isOver)

  let looking = null
  function lookAround() {
    clearTimeout(looking)
    if (!book || !isWanted()) return wear()
    looking = setTimeout(() => {
      const mine = book
      if (!mine || !isHere(mine) || !isWanted()) return
      const here = visible()
      if (!here.length) return
      const long = here.length
      const later = AHEAD.flatMap((step) => here.map((n) => n + step * long))
      const back = here.map((n) => n - long)
      for (const n of here) if (!isDone(mine.pages.get(n))) void bring(mine, n)
      wear()
      Promise.allSettled(here.map((n) => mine.pages.get(n)?.done)).then(() => {
        if (!isHere(mine) || !isWanted()) return
        if (mine.isNew && here.every((n) => mine.pages.get(n)?.isEmpty)) ui.toast(here.length > 1 ? 'These pages have no text.' : 'This page has no text.')
        mine.isNew = false
        for (const n of [...later, ...back]) {
          const leaf = mine.pages.get(n)
          if (n > 0 && n <= reader.meta.pages && (!isDone(leaf) || leaf.isOld)) void bring(mine, n, { ahead: true, late: !!leaf?.isOld })
        }
      })
    }, TURN_MS)
  }

  function study(leaf, { data, width, height }) {
    const { blocks, words } = leaf.read
    const whole = { x0: 0, y0: 0, x1: 1, y1: 1 }
    const lines = blocks.flatMap((block) => block.lines.map((line) => ({ block, line })))
    const step = Math.max(1, Math.floor(lines.length / STUDY_LINES))
    const shapes = new Map(blocks.map((block) => [block, []]))
    lines.forEach(({ block, line }, k) => {
      const isHead = block.kind !== 'body'
      if (!isHead && k % step) return
      const ink = lineInk(data, width, height, whole, line, words.lines)
      if (ink) shapes.get(block).push(...wordShapes(words.str.slice(line.a, line.b), ink, (k) => [words.xs[line.a + k] * width - ink.x0, words.xe[line.a + k] * width - ink.x0]))
    })
    return { shapes, high: height }
  }

  function dotsIn(leaf, picture) {
    const { width, height } = picture
    const flat = picture.data ? picture : { data: picture.getContext('2d').getImageData(0, 0, width, height).data, width, height }
    if (!leaf.read.isTyped && !leaf.isLevel) {
      leaf.isLevel = true
      const { words, blocks } = leaf.read
      const map = inkMap(flat)
      const tilt = tiltOf(map, words.lines)
      leaf.read = { ...leaf.read, tilt, words: moveLines(blocks, words, offsetsOf(map, words.lines, tilt)) }
    }
    let made = null
    return () => (made ??= leaf.read.tilt ? straightened(flat, leaf.read.tilt) : flat)
  }

  async function nameTheFace(mine, leaf, { shapes, high }) {
    const { ready, address } = translation.said.faces
    const { blocks } = leaf.read
    const body = blocks.filter(({ kind }) => kind === 'body').flatMap((block) => shapes.get(block))
    mine.face ??= remembered(mine.item)
    if (!mine.face) {
      const found = await recognise(body.length >= 4 ? body : [...shapes.values()].flat(), address, ready, mine.tongue === 'ja' ? 'jp' : mine.tongue === 'ko' ? 'kr' : 'sc')
      if (found) {
        mine.face = found.id
        if (found.isSure) remember(mine.item, found.id)
      }
    }
    const id = mine.face ?? (isEast(mine.tongue ?? '') ? 'song' : 'times')
    const eastern = mine.tongue === 'ja' ? 'jp' : mine.tongue === 'ko' ? 'kr' : 'sc'
    const usual = body.length ? styleInPrint(body, id, eastern) : null
    leaf.weight = usual ? Math.min(0.016, Math.max(0, 0.05 * (usual.heavy - 1.04))) : 0.004
    const bodyScale = usual ? usual.em / (high * middleOf(blocks.filter(({ kind }) => kind === 'body').map(({ h }) => h))) : 1
    for (const block of blocks) {
      const own = shapes.get(block)
      const style = own.length > (block.kind === 'head' ? 0 : 2) ? styleInPrint(own, id, eastern) : null
      const scale = style ? style.em / (high * block.h) : bodyScale
      Object.assign(block, { font: { id, italic: !!style?.italic && own.length > 1, bold: !!style && !!usual && block.kind !== 'body' && isHeavy(style.heavy, usual.heavy) }, scale: scale > 0.6 && scale < 1.6 ? scale : 1 })
    }
  }

  const middleOf = (values) => [...values].sort((a, b) => a - b)[values.length >> 1] ?? 0

  const toneName = ({ to, size, layout }) => `${to} ${size} ${layout} ${translation.choice.face}`

  function usualTone(mine, how) {
    const name = toneName(how)
    const tones = [...(mine.tones?.get(name)?.values() ?? [])]
    if (!tones.length) return keptTones()[`${mine.item} ${name}`] ?? {}
    const at = (of, share) => tones.map(of).sort((a, b) => a - b)[Math.floor(share * (tones.length - 1))]
    return { usual: at(({ scale }) => scale, TONE_SHARE), em: at(({ em }) => em, 0.5) }
  }

  function keepTone(mine, how, n, tone) {
    if (!tone) return
    mine.tones ??= new Map()
    const name = toneName(how)
    if (!mine.tones.has(name)) mine.tones.set(name, new Map())
    mine.tones.get(name).set(n, tone)
    if (mine.tones.get(name).size < TONES_LEAST) return
    const { [`${mine.item} ${name}`]: _, ...others } = keptTones()
    try { localStorage.setItem(TONES, JSON.stringify(Object.fromEntries([...Object.entries(others).slice(1 - TONES_MOST), [`${mine.item} ${name}`, usualTone(mine, how)]]))) } catch {}
  }

  async function arrange(mine, leaf, picture) {
    const to = target()
    const { choice, said } = translation
    const { ready, address } = said.faces
    const isWholePage = picture && !picture.piece
    const dots = isWholePage && (!leaf.read.isTyped && !leaf.isStudied || choice.layout === 'both' && !leaf.own) ? dotsIn(leaf, picture) : null
    if (dots && !leaf.read.isTyped && !leaf.isStudied) {
      leaf.isStudied = true
      await nameTheFace(mine, leaf, study(leaf, dots()))
      reader.closeup.clear()
    }
    if (dots && choice.layout === 'both' && !leaf.own) leaf.own = ownWords(leaf.read, dots())
    const blocks = leaf.read.blocks.filter(takesPart).map((block) => {
      const text = texts.of(to, pieceOf(block))
      return text && isTranslated(block, text) ? { ...block, style: `${block.font?.id} ${block.font?.bold} ${block.font?.italic}`, said: { block, shares: sharesOf(block, text) } } : null
    }).filter((block) => block?.said.shares.length)
    for (const block of blocks) block.said.block = block
    const faces = new Map()
    for (const block of blocks) {
      const face = faceFor(block.font?.id ? block.font : { ...block.font, id: isEast(mine.tongue ?? '') ? 'song' : 'times' }, to, choice.face, ready)
      faces.set(block, face)
    }
    const needed = new Map()
    const sources = new Map(blocks.map((block) => [block, faceFor(block.font?.id ? block.font : { ...block.font, id: 'times' }, 'en', 'auto', ready)]))
    for (const face of sources.values()) needed.set(`x ${face.name}`, { face, text: 'x' })
    for (const [block, face] of faces) needed.set(face.name, { face, text: (needed.get(face.name)?.text ?? '') + block.said.shares.map(({ text }) => text).join('') })
    await Promise.all([...needed.values()].map(({ face, text }) => load(face, `${text}-`, address)))
    for (const block of blocks) block.heights = [heightOf(sources.get(block)), heightOf(faces.get(block))]
    const hyphens = isEast(to) ? null : await hyphensFor(to, (name) => fetch(PATTERNS.replace('-en.', `-${name}.`)).then((answer) => { if (!answer.ok) throw new Error('no patterns'); return answer.text() }))
    const set = new Set(blocks.flatMap(({ lines }) => lines))
    const others = leaf.read.words.lines.filter((line) => !set.has(line) && ![...set].some((one) => one.a <= line.a && one.b >= line.a))
    const how = { W: HIGH * place(), H: HIGH, to, size: choice.size, layout: choice.layout, words: leaf.own ?? leaf.read.words, others, hyphens, ruler: (block) => ruler(faces.get(block)) }
    const made = setPage(blocks, { ...how, ...usualTone(mine, how) })
    keepTone(mine, how, leaf.n, made.tone)
    const left = made.left.flatMap(({ lines }) => lines)
    return { W: how.W, H: how.H, tilt: leaf.read.tilt ?? 0, ...made, blocks: blocks.filter((block) => !made.left.includes(block)), others: [...others, ...left], faceOf: (block) => faces.get(block) }
  }

  async function dress(picture, n) {
    const mine = book
    const now = turnOf(n)
    const isStale = () => turnOf(n) !== now || !isHere(mine)
    const made = isPlaced(n) ? await print(mine, picture, n, isStale) : { picture, isOriginal: true }
    if (!made || isStale()) return null
    await mark(mine, picture, n, made.isOriginal)
    if (!made.isOriginal && !picture.piece) witness.saw({ n, sheet: made, blocks: made.blocks, picture })
    return isStale() ? null : made
  }

  async function mark(mine, picture, n, isOriginal) {
    const leaf = mine.pages.get(n)
    if (!leaf?.read || !translation.names?.isOn(n)) return
    const isScan = !leaf.read.isTyped
    if (isOriginal && isScan && !leaf.isLevel && picture.piece) return
    const dots = isOriginal && !picture.piece ? () => dotsIn(leaf, picture)() : null
    const made = translation.names.marks(n, { leaf, sheet: isOriginal ? null : leaf.placed, dots, faceRuler: (block) => ruler(leaf.placed.faceOf(block)), W: HIGH * place(), H: HIGH })
    if (made?.length) drawMarks(picture, made, { W: HIGH * place(), H: HIGH, tilt: isOriginal ? leaf.read.tilt ?? 0 : leaf.placed.tilt ?? 0, ink: translation.names.ink() })
  }

  async function print(mine, picture, n, isStale) {
    const leaf = mine?.pages.get(n)
    if (picture.piece && !leaf.read.isTyped && !leaf.isStudied) return { picture, isOriginal: true }
    leaf.sheet ??= arrange(mine, leaf, picture)
    let sheet = null
    try { sheet = await leaf.sheet } catch (failure) {
      leaf.sheet = null
      leaf.isReady = false
      leaf.isOver = true
      console.warn('translation', failure)
      return { picture, isOriginal: true }
    }
    if (isStale()) return null
    leaf.placed = sheet
    if (!sheet.blocks.length) return { picture, isOriginal: true }
    const { press, d } = reader
    const native = picture.native ?? reader.pages.get(n)?.native
    const softness = leaf.read.isTyped ? 0 : Math.min(2, Math.max(0, Math.round(native ? (picture.height / (native * (picture.piece ? picture.piece.y1 - picture.piece.y0 : 1))) * 0.8 - 0.3 : 1)))
    try {
      await overprint(picture, sheet, { faceOf: sheet.faceOf, ink: translation.choice.ink, faint: translation.choice.faint, stroke: leaf.read.isTyped && press ? (press.spread / d.Hp) * HIGH : 0, softness, weight: leaf.read.isTyped ? 0 : leaf.weight ?? 0.004, isScan: !leaf.read.isTyped, isStale })
    } catch (failure) {
      if (failure.message !== 'stale') throw failure
      return null
    }
    return isStale() ? null : { picture, isOriginal: false }
  }

  const isPlaced = (n) => { const leaf = book?.pages.get(n); return isShown() && !!leaf?.isReady && leaf.to === target() && !!leaf.read }
  const isDressed = (n) => isPlaced(n) || !!translation.names?.isOn(n)

  const { send: carry } = PageTextures.prototype
  PageTextures.prototype.send = function (picture, waited, there, once = false) {
    const n = picture.page
    if (!n || !book || this !== reader.carrier) return carry.call(this, picture, waited, there, once)
    const { turn } = picture
    const land = once ? there : (tex) => { if (isLate({ page: n, turn })) tex.dispose(); else there(tex) }
    if (!isDressed(n)) return carry.call(this, picture, waited, land, once)
    const at = { width: picture.width, height: picture.height }
    if (!dressing.has(picture)) dressing.set(picture, dress(picture, n).catch((failure) => { console.warn('translation', failure); return null }))
    dressing.get(picture).then((made) => {
      if (made) carry.call(this, picture.data ? { ...picture, ...at } : picture, waited, land, once)
      else if (once) there({ dispose: () => {} })
    })
  }

  const turnOf = (n) => book?.turns.get(n) ?? 0
  const isLate = ({ page, turn }) => turn !== undefined && turn !== turnOf(page)

  const showPage = reader.showPage.bind(reader)
  reader.showPage = (n, picture, height) => {
    picture.page = n
    picture.turn ??= turnOf(n)
    if (!isLate(picture)) return showPage(n, picture, height)
    if (picture.getContext) picture.width = picture.height = 1
  }
  const push = renderQueue.push.bind(renderQueue)
  renderQueue.push = (job) => {
    const { run, page, thumb, key } = job
    if (thumb) return push(job)
    const turn = turnOf(page)
    return push({ ...job, key: `${key}:${turn}`, run: async (...how) => { const picture = await run(...how); return picture && Object.assign(picture, { page, turn }) } })
  }

  function repaint(pages) {
    if (!reader.isOpen) return
    const again = []
    for (const n of pages) {
      book?.turns.set(n, turnOf(n) + 1)
      const rec = reader.pages.get(n)
      if (!rec) continue
      if (rec.h || rec.pending) again.push([n, rec.h || rec.pending])
      rec.h = 0
      rec.pending = 0
      reader.ink?.invalidate(n)
    }
    if (!again.length) return
    reader.closeup.clear()
    const seen = visible()
    for (const [n, high] of again.sort(([a], [b]) => seen.includes(b) - seen.includes(a))) reader.requestPage(n, seen.includes(n) ? 0 : 2, high)
    if (reader.search) reader.markFinds()
    app.invalidate()
  }

  const repaintAll = () => repaint([...reader.pages.keys()].filter((n) => book?.pages.get(n)?.isReady || translation.names?.isOn(n)))

  function rearrange() {
    if (book) for (const leaf of book.pages.values()) leaf.sheet = null
    repaintAll()
  }

  function toggle(isOn = !isWanted()) {
    if (!book) return
    translation.choice.books = { ...translation.choice.books, [book.item]: { ...bookChoice(), on: isOn } }
    book.isNew = isOn
    save({ books: { [book.item]: { on: isOn } } })
    slip.close()
    wear()
    repaintAll()
    lookAround()
  }

  async function direct(to) {
    const mine = book
    if (!mine || sameTongue(to, mine.tongue)) return false
    const before = bookChoice(mine)
    try {
      const { book: made } = await call('POST', '/translation/direction', { book: mine.item, to, ...(mine.tongue ? { from: mine.tongue } : {}) })
      translation.choice.books = { ...translation.choice.books, [mine.item]: { ...bookChoice(mine), ...made } }
      if (mine.tongue) translation.choice.pairs = { ...translation.choice.pairs, [mine.tongue]: to }
    } catch (failure) {
      ui.toast(failure.message, 5000)
      return false
    }
    if (book?.item !== mine.item) return true
    book.tongue ??= mine.tongue
    if (before.to !== to) for (const leaf of book.pages.values()) Object.assign(leaf, { isReady: false, isOver: false, sheet: null, placed: null, to: null, busy: null })
    toggle(true)
    tellOnce(ui)
    return true
  }

  function change(patch) {
    translation.choice = joined(translation.choice, patch)
    save(patch)
    if (['heads', 'notes', 'captions'].some((name) => name in patch)) {
      if (book) for (const leaf of book.pages.values()) if (leaf.isReady) Object.assign(leaf, { isReady: false, to: null })
      rearrange()
      return lookAround()
    }
    rearrange()
    wear()
  }

  function again() {
    const mine = book
    if (!mine || !isWanted()) return
    for (const n of visible()) {
      const leaf = mine.pages.get(n)
      if (leaf) Object.assign(leaf, { isReady: false, isOver: false, to: null })
      void bring(mine, n, { fresh: true })
    }
    wear()
  }

  function renew({ isNow = false } = {}) {
    if (!book) return
    for (const leaf of book.pages.values()) leaf.isOld = leaf.isReady && leaf.to === target()
    if (isNow) for (const n of visible()) if (book.pages.get(n)?.isOld) void bring(book, n, { late: true })
    lookAround()
  }

  function suggested() {
    const { languages } = translation.said
    const wanted = navigator.languages?.length ? navigator.languages : [navigator.language]
    const others = wanted.filter((one) => !book?.tongue || !sameTongue(matched(languages, [one]), book.tongue))
    return matched(languages, others)
  }

  function keepName(patch) {
    if ('on' in patch) {
      translation.choice.books = { ...translation.choice.books, [book.item]: { ...bookChoice(), xray: patch.on } }
      translation.choice.xray = { ...translation.choice.xray, ...patch }
      return save({ books: { [book.item]: { xray: patch.on } }, xray: patch })
    }
    translation.choice.xray = { ...translation.choice.xray, ...patch }
    save({ xray: patch })
  }

  Object.assign(translation, {
    target, toggle, direct, change, again, renew, suggested, begin, visible, repaint, keepName, learnTheTongue, shareOf, isEnabled, isPlaced,
    isWanted: () => isWanted(), isShown: () => isShown(), tongue: () => book?.tongue ?? null, isHere: () => !!book && isEnabled(), leaf: (n) => book?.pages.get(n) ?? null,
    book: () => book, bookChoice: () => bookChoice(), read: (n) => (book ? read(book, n) : Promise.resolve(null)), refine: (leaf, lines, dots) => ownWords({ words: leaf.read.words, blocks: [{ lines }] }, dots),
  })

  async function learnTheTongue() {
    if (!book || book.tongue) return
    const mine = book
    for (const n of visible()) {
      const words = await wordsOn(n)
      if (!isHere(mine) || mine.tongue) return
      mine.tongue = words && languageOf(words.str)
    }
  }

  function press() {
    if (!book || !isEnabled()) return
    if (isWanted()) return toggle(false)
    if (!target() || sameTongue(target(), book.tongue)) return translation.open?.()
    toggle(true)
    tellOnce(ui)
  }

  const readText = reader.readText.bind(reader)
  reader.readText = (doc) => {
    readText(doc)
    const { visit, meta } = reader
    book = { visit, item: itemOf(meta.id), tongue: null, pages: new Map(), turns: new Map(), face: null }
    wear()
    void begin().then(async () => {
      if (book?.visit !== visit) return
      if (bookChoice().to) await learnTheTongue()
      if (book?.visit !== visit) return
      wear()
      lookAround()
    })
  }
  const close = reader.close.bind(reader)
  reader.close = (...how) => {
    book = null
    clearTimeout(looking)
    letGo()
    wear()
    return close(...how)
  }
  const updateBar = reader.updateBar.bind(reader)
  let seen = ''
  reader.updateBar = (...how) => {
    updateBar(...how)
    const now = book ? `${book.visit} ${visible().join(' ')}` : ''
    if (now === seen) return
    seen = now
    lookAround()
  }

  const setTool = reader.setTool.bind(reader)
  reader.setTool = (tool) => {
    setTool(tool)
    const isNow = !!reader.tool
    if (isNow === isAsleep) return
    isAsleep = isNow
    slip.close()
    if (isWanted()) repaintAll()
    heard()
  }

  const placedOn = (page) => {
    const leaf = isShown() ? book?.pages.get(page) : null
    return leaf?.isReady && leaf.to === target() && leaf.placed ? leaf : null
  }

  const armHold = reader.armHold.bind(reader)
  reader.armHold = (hit, p) => {
    const leaf = hit && !reader.tool && !reader.fan && placedOn(hit.page)
    const found = leaf && sentenceAt(leaf.placed, hit.u, hit.v)
    if (!found) return armHold(hit, p)
    clearTimeout(reader.holdT)
    reader.holdT = setTimeout(() => {
      if (!reader.active || reader.phase !== 'reading' || reader.pointers.size !== 1 || !reader.pointers.has(p.id) || Math.hypot(p.x - p.x0, p.y - p.y0) > 9) return
      if (reader.gesture?.mode === 'turn') reader.releaseDrag(true)
      reader.gesture = { mode: 'original' }
      slip.openText(found.text, [p.x, p.y], { lang: book?.tongue, name: 'The original' })
    }, HOLD_MS)
  }

  const setFinds = InkLayer.prototype.setFinds
  InkLayer.prototype.setFinds = function (finds) {
    if (this !== reader.ink) return setFinds.call(this, finds)
    const moved = new Map([...finds].map(([page, boxes]) => {
      const leaf = placedOn(page)
      return [page, leaf ? boxes.flatMap((box) => movedTo(leaf, box).map((one) => ({ ...one, on: box.on }))) : boxes]
    }))
    return setFinds.call(this, moved)
  }
  const { redraw } = InkLayer.prototype
  InkLayer.prototype.redraw = function (page) {
    const leaf = this === reader.ink ? placedOn(page) : null
    const own = leaf && this.marks.get(page)
    if (!own?.some((stroke) => stroke.t && TOOL_KIND[stroke.tool] === 'marker')) return redraw.call(this, page)
    const shown = own.flatMap((stroke) => (stroke.t && TOOL_KIND[stroke.tool] === 'marker' ? closest(leaf, stroke, alongLine) : [stroke]))
    this.marks.set(page, shown)
    try { return redraw.call(this, page) } finally { this.marks.set(page, own) }
  }

  wear()
}
