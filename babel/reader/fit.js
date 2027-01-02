import { breakLines, breakPart, CLOSE, isEast, isRightFirst, OPEN, placeLine, tokensOf, WIDEST } from './lines.js'

export { breakLines, isEast, isRightFirst, placeLine, tokensOf }

const WIDE = /[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/
const HANGUL = /[\uac00-\ud7af]/
const LATIN = /[\p{Script=Latin}\p{N}]/u
const BACKWARD = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/
const LEADING = { east: { least: 1.34, open: 1.46, usual: 1.92 }, west: { least: 1.09, open: 1.21, usual: 1.5 }, sizes: [0.74, 0.88] }
const SIZES = Array.from({ length: 26 }, (_, k) => 1 - 0.02 * k)
const LARGER = [1.02, 1.04, 1.06, 1.08, 1.1, 1.12, 1.14]
const FACTOR = { eastOfWest: 0.98, westOfEast: 1.06, lift: 0.9, middle: 0.43 }
const INDENT_EAST = 2
const COMMON = 0.3
const EVEN = 1.06
const NEAR_REGION = 2.4
const ALIKE = 0.07
const TONED = 9
const NARROW = 11.5
const TURNED = 1.6
const ENTRY = { gap: 0.9, dots: 0.4, least: 0.8 }
const SAME_TYPE = 0.06
const ANCHORED = [0.72, 0.5]
const INK = { up: 0.74, down: 0.1 }
const CLASH = { across: 0.6, down: 0.2, dear: 3, same: 0.5, short: 24 }
const LEADS = [1, 1.05, 1.12, 1.25, 1.5, 3]
const BOTH = { from: 0.9, to: 0.46, step: 0.02, own: 1.16, said: 1.14, west: 0.94, even: 0.9, least: 0.55, odd: 0.12, gap: 0.29, wider: { space: 0.5, letter: 0.36 } }

const overlap = (one, other) => Math.min(one.x1, other.x1) - Math.max(one.x0, other.x0)

export function regionsOf(blocks) {
  const regions = []
  for (const block of blocks) {
    const last = regions.at(-1)
    const before = last?.blocks.at(-1)
    if (before?.isDown && block.isDown && before.tier.y0 === block.tier.y0 && before.tier.x1 === block.tier.x1) {
      last.blocks.push(block)
      continue
    }
    const isSame = before && !block.isEntry && !before.isEntry && !block.isEdge && !before.isEdge && !block.isDown && block.kind !== 'head' && block.kind === before.kind
      && block.style === before.style && Math.abs((block.inset ?? 0) - (before.inset ?? 0)) < 0.01 && Math.abs(block.h / before.h - 1) < ALIKE && block.y0 > before.y0 && overlap(block, before) > 0.3 * Math.min(block.x1 - block.x0, before.x1 - before.x0)
      && block.lines[0].base - before.lines.at(-1).base < NEAR_REGION * pitchOf(before)
    if (isSame) last.blocks.push(block)
    else regions.push({ kind: block.kind, blocks: [block] })
  }
  return regions
}

function pitchOf({ lines, h }) {
  const steps = lines.slice(1).map(({ base }, k) => base - lines[k].base).filter((step) => step > 0)
  return steps.length ? steps.sort((a, b) => a - b)[steps.length >> 1] : 1.25 * h
}

function measured(region, { W, H }) {
  const { blocks } = region
  const lines = blocks.flatMap((block) => block.lines)
  const pitches = blocks.filter(({ lines: own }) => own.length > 1).map(pitchOf)
  const pitch = H * (pitches.length ? pitches.sort((a, b) => a - b)[pitches.length >> 1] : pitchOf(blocks[0]))
  const columns = blocks.map(({ column }) => column)
  const [left, right] = [Math.min(...lines.map(({ x0 }) => x0)), Math.max(...lines.map(({ x1 }) => x1))]
  const isWhole = blocks.some(({ align }) => align === 'left')
  const x0 = W * (isWhole ? Math.min(left, ...columns.map((column) => column.left)) : left)
  const x1 = W * (isWhole ? Math.max(right, ...columns.map((column) => column.right)) : right)
  return { x0, x1, first: H * lines[0].base, last: H * Math.max(...lines.map(({ base }) => base)), count: lines.length, pitch, h: H * blocks[0].h * (blocks[0].scale ?? 1), top: H * Math.min(...lines.map(({ y0 }) => y0)), foot: H * Math.max(...lines.map(({ y1 }) => y1)) }
}

const WIDE_SHARE = (text) => (text.match(/[\u2e80-\u9fff\uac00-\ud7af]/g)?.length ?? 0) / Math.max(1, text.length)
const isEastern = (block) => WIDE_SHARE(block.text) > 0.4

function sizeFor({ blocks: [block] }, { to, size }) {
  const from = isEastern(block)
  const [own, next] = block.heights ?? [FACTOR.middle, FACTOR.middle]
  if (from && isEast(to)) return size
  if (from) return size * (FACTOR.westOfEast + FACTOR.lift * (FACTOR.middle - next))
  if (isEast(to)) return size * (FACTOR.eastOfWest + FACTOR.lift * (own - FACTOR.middle))
  return size * Math.min(1.15, Math.max(0.85, own / next))
}

function gapsIn({ blocks }, pitch, H) {
  return blocks.map((block, k) => (k ? Math.max(0, (H * (block.lines[0].base - blocks[k - 1].lines.at(-1).base)) / pitch - 1) : 0)).map((gap) => (gap > 0.25 ? gap : 0))
}

const partsOf = ({ block, shares }) => shares.map(({ text, k }) => ({ text, k, isBreak: block.kind === 'verse' }))

const FLOWS = new Set(['body', 'head', 'verse'])
const FLOW = { near: 3.4, apart: [0.72, 1.8], alike: [0.94, 1.06], even: 1.03, share: 0.25, head: 1.18, usual: 1.021, quoted: 0.7 }
const HEAD_SIZES = [[0, [1, 0.96, 0.92, 0.88, 0.84]], [1, [1, 0.94, 0.88, 0.82]]]
const RAGGED = { window: 0.5, share: 0.45, least: 5 }

export function isRagged(blocks, { W, H }, kind = 'body') {
  const gaps = []
  for (const block of blocks) {
    if (block.kind !== kind || block.align !== 'left' || block.isDown || block.isEntry || block.lines.length < 3 || isEastern(block)) continue
    const em = (block.h * H) / W
    for (const { x1 } of block.lines.slice(0, -1)) gaps.push((block.column.right - x1) / em)
  }
  if (gaps.length < RAGGED.least) return false
  const beside = Math.max(...gaps.map((from) => gaps.filter((gap) => gap >= from && gap <= from + RAGGED.window).length))
  return beside < RAGGED.share * gaps.length
}

function endBeside({ blocks }, { x1, first, last, h }, { W, H, beside = [] }) {
  const own = Math.max(...blocks.flatMap(({ lines }) => lines.map((line) => W * line.x1)))
  const isLevel = ({ base }) => H * base > first - 0.5 * h && H * base < last + 0.5 * h
  const starts = beside.filter((other) => !blocks.includes(other) && !other.isDown && W * other.x0 >= own && W * other.x0 < x1 && other.lines.some(isLevel)).map(({ x0 }) => W * x0)
  return starts.length ? Math.max(own, Math.min(...starts) - h) : x1
}

function itemOf(region, how) {
  const { W, to, hyphens } = how
  const [first] = region.blocks
  const measure = how.ruler(first)
  const isHead = region.kind === 'head'
  const isSet = first.align === 'left'
  const isVerse = region.kind === 'verse'
  const at = measured(region, how)
  const base = at.h * sizeFor(region, how)
  if (!isSet) {
    at.x0 = Math.min(at.x0, W * first.column.left)
    at.x1 = Math.max(at.x1, W * first.column.right)
  } else {
    if (isHead) at.x1 = Math.max(at.x1, W * first.column.right)
    at.x1 = endBeside(region, at, how)
  }
  const isNarrow = !isEast(to) && at.x1 - at.x0 < NARROW * base
  const isRag = isVerse || !isHead && isSet && (!isEast(to) || to === 'ko') && (isNarrow || !!how.ragged?.[region.kind])
  return {
    region, at, isHead, isRag, isVerse, isSet, measure, base, wide: at.x1 - at.x0, gaps: gapsIn(region, at.pitch, how.H), laid: new Map(),
    rows: region.blocks.map((block) => ({ block, tokens: tokensOf(partsOf(block.said), { to, measure, hyphens: isHead || !isSet ? null : hyphens, isCut: !isHead && !isRag && isSet }) })),
  }
}

function layItem(item, scale, { W, to }) {
  if (item.isHead) return (item.head ??= layHead(item))
  if (!item.laid.has(scale)) {
    const size = item.base * scale
    const { wide, measure, isRag, isVerse, isSet, at } = item
    const paragraphs = item.rows.map(({ block, tokens }) => {
      const indent = block.from > 0 || !isSet ? 0 : block.indent * W > 0.4 * at.h ? (isEast(to) && to !== 'ko' ? INDENT_EAST : Math.min((block.indent * W) / size, 0.4 * (wide / size))) : 0
      return { block, lines: breakLines(tokens, wide / size, { indent, isFull: block.to < block.whole.length, measure, isRag, hang: isVerse ? TURNED : 0, isBalanced: !isSet }) }
    })
    item.laid.set(scale, { size, paragraphs, count: paragraphs.reduce((sum, { lines }) => sum + lines.length, 0) })
  }
  return item.laid.get(scale)
}

function layHead({ rows, base, wide, measure, at }) {
  let made = null
  for (const [more, sizes] of HEAD_SIZES) for (const scale of sizes) {
    const size = base * scale
    const paragraphs = rows.map(({ block, tokens }) => ({ block, lines: breakLines(tokens, wide / size, { measure, isBalanced: true }) }))
    made = { size, paragraphs, count: paragraphs.reduce((sum, { lines }) => sum + lines.length, 0) }
    if (made.count <= at.count + more) return made
  }
  return made
}

const isOver = (one, other) => overlap(one, other) > 0.3 * Math.min(one.x1 - one.x0, other.x1 - other.x0)

function goesOn(before, next, { H, others = [] }) {
  const [last, first] = [before.blocks.at(-1), next.blocks[0]]
  if (!FLOWS.has(next.kind) || !FLOWS.has(before.kind) || first.isDown || last.isDown || first.isEdge || last.isEdge || first.isEntry || last.isEntry) return false
  const [foot, top] = [last.lines.at(-1).base, first.lines[0].base]
  if (top <= foot || !isOver(first, last)) return false
  const pitch = Math.max(pitchOf(last), pitchOf(first), 1.2 * Math.max(last.h, first.h))
  return H * (top - foot) < FLOW.near * H * pitch && !others.some((line) => line.base > foot + 0.2 * last.h && line.base < top - 0.6 * first.h && isOver(line, last))
}

function flowOf(items, how) {
  const { to } = how
  const bodies = items.filter(({ isHead }) => !isHead)
  const main = bodies.reduce((best, item) => (item.at.count > best.at.count ? item : best), bodies[0])
  const toneOf = ({ at }) => at.pitch / at.h
  const alike = (item) => Math.min(FLOW.alike[1], Math.max(FLOW.alike[0], toneOf(item) / toneOf(main)))
  const extras = items.map((item, k) => (k ? Math.max(0, item.at.first - items[k - 1].at.last - (item.isHead ? main.at.pitch : item.at.pitch)) : 0))
  const room = items.at(-1).at.last - items[0].at.first
  const extra = extras.reduce((sum, one) => sum + one, 0)
  const { least, open, usual } = LEADING[isEast(to) ? 'east' : 'west']
  const lowest = (scale) => {
    const [tight, wide] = LEADING.sizes
    return Math.max(least, Math.min(least + (open - least) * Math.min(1, Math.max(0, (scale - tight) / (wide - tight))), main.at.pitch / main.base))
  }
  const high = Math.max(usual, Math.min((main.at.pitch / main.base) * 1.03, 2.4))

  function solve(scale, cap = Infinity) {
    const laid = items.map((item) => layItem(item, scale, how))
    let [fixed, free] = [0, 0]
    laid.forEach(({ size, count }, k) => {
      const item = items[k]
      const gaps = item.gaps.reduce((sum, gap) => sum + gap, 0)
      if (item.isHead) {
        fixed += (count - 1) * FLOW.head * size
        free += k ? main.base * scale : 0
      } else free += (count - (k ? 0 : 1) + gaps) * size * alike(item)
    })
    const low = lowest(scale)
    const lead = (stretch) => (free > 0 ? (room - fixed - stretch * extra) / free : Infinity)
    const natural = lead(1)
    let leading = Math.min(natural, high, cap)
    let stretch = 1
    if (natural < low && lead(FLOW.apart[0]) >= low) leading = low
    if (extra > 0 && leading !== natural) stretch = Math.min(FLOW.apart[1], Math.max(FLOW.apart[0], (room - fixed - leading * free) / extra))
    return { scale, laid, leading, stretch, natural, low, fits: lead(FLOW.apart[0]) >= low, count: laid.reduce((sum, { count }) => sum + count, 0) }
  }

  function find(most = Math.min(LARGER.at(-1), FLOW.usual * (how.usual ?? Infinity))) {
    if (items.length === 1 && main.at.count === 1) {
      for (const scale of SIZES) if (layItem(main, scale, how).count === 1) return solve(scale)
      return solve(SIZES.at(-1))
    }
    const sizes = SIZES.filter((scale) => scale <= most)
    let [from, to] = [0, sizes.length - 1]
    while (from < to) {
      const middle = (from + to) >> 1
      if (solve(sizes[middle]).fits) to = middle
      else from = middle + 1
    }
    let made = solve(sizes[from])
    if (from || made.natural <= high || made.count < 2) return made
    for (const scale of LARGER.filter((scale) => scale <= most)) {
      const larger = solve(scale)
      if (larger.natural < larger.low) break
      made = larger
      if (larger.natural <= high) break
    }
    return made
  }

  function draw({ scale, laid, leading, stretch }) {
    const lines = []
    let y = items[0].at.first
    items.forEach((item, k) => {
      const { size, paragraphs } = laid[k]
      const { at, wide, isHead, isRag, isSet, gaps } = item
      const own = isHead ? FLOW.head * size : leading * size * alike(item)
      if (k) y += stretch * extras[k] + (isHead ? leading * main.base * scale : own)
      paragraphs.forEach(({ block, lines: rows }, n) => {
        if (n) y += (1 + gaps[n]) * own
        rows.forEach((line, m) => {
          if (m) y += own
          const isFilled = isSet && !isHead && !isRag && (!line.isLast || !!line.isEven)
          lines.push(...drawn(placeLine(line, wide / size, { align: block.align, isSet: isFilled }), { block, x: at.x0, y, wide, size, to }))
        })
      })
    })
    return { lines, images: [] }
  }

  return { find, solve, draw, main, lines: bodies.reduce((sum, { at }) => sum + at.count, 0) }
}

function common(sets, name, even = EVEN) {
  const sorted = sets.filter(({ count, [name]: value }) => count > 1 && value).sort((one, other) => one[name] - other[name])
  const whole = sorted.reduce((sum, { count, wide = 1 }) => sum + count * wide, 0)
  let passed = 0
  return sorted.find(({ count, wide = 1 }) => (passed += count * wide) >= COMMON * whole)?.[name] * even
}

function drawn({ boxes, x0, x1 }, { block, x, y, wide, size, to }) {
  if (!boxes.length) return []
  const placed = boxes.map((box) => ({ text: box.text, k: box.k, isWide: box.isWide, w: box.w * size, x: x + box.x * size }))
  const line = { block, y, size, x0: x + x0 * size, x1: x + x1 * size, boxes: placed }
  if (!isRightFirst(to)) return [line]
  const both = 2 * x + wide
  return [{ ...line, x0: both - line.x1, x1: both - line.x0, boxes: mirrored(placed, both) }]
}

const isLatin = ({ text }) => LATIN.test(text) && !BACKWARD.test(text)

function mirrored(boxes, both) {
  const turned = boxes.map((box) => ({ ...box, text: /\p{Script=Latin}/u.test(box.text) ? box.text : `\u200f${box.text}\u200f`, x: both - box.x - box.w }))
  for (let from = 0; from < turned.length; from += 1) {
    let to = from
    while (to < turned.length && isLatin(turned[to])) to += 1
    if (to - from > 1) {
      const run = turned.slice(from, to)
      const edges = run.at(-1).x + run[0].x + run[0].w
      for (const box of run) box.x = edges - box.x - box.w
    }
    from = Math.max(from, to - 1)
  }
  return turned
}

const UPRIGHT = { '，': '︐', '、': '︑', '。': '︒', '：': '︓', '；': '︔', '！': '︕', '？': '︖', '…': '︙', '—': '︱', '（': '︵', '）': '︶', '《': '︽', '》': '︾', '〈': '︿', '〉': '﹀', '「': '﹁', '」': '﹂', '『': '﹃', '』': '﹄', '【': '︻', '】': '︼', '“': '﹃', '”': '﹄', '‘': '﹁', '’': '﹂', 'ー': '丨' }

export function setDown(region, how) {
  const { W, H, to } = how
  const { blocks } = region
  const measure = how.ruler(blocks[0])
  const beside = (text, isWide) => (isWide || /^\d{1,2}$/.test(text) ? 1 : measure(text))
  const { tier } = blocks[0]
  const columns = blocks.flatMap((block) => block.lines)
  const centres = columns.map(({ x0, x1 }) => (W * (x0 + x1)) / 2)
  const [first, last] = [Math.max(...centres), Math.min(...centres)]
  const base = H * blocks[0].h * (blocks[0].scale ?? 1) * sizeFor(region, how)
  const [top, high] = [H * tier.y0, H * (tier.y1 - tier.y0)]
  const pitch = columns.length > 1 ? (first - last) / (columns.length - 1) : 1.7 * base
  let made = null
  for (const scale of SIZES) {
    const size = base * scale
    const parts = blocks.map((block) => ({ block, lines: breakLines(tokensOf(partsOf(block.said), { to, measure: beside, isJoined: false }), high / size, { indent: block.from || !block.indent ? 0 : Math.min(2, Math.round((block.indent * H) / size)), isFull: block.to < block.whole.length, measure: beside }) }))
    const count = parts.reduce((sum, { lines }) => sum + lines.length, 0)
    made = { size, parts, leading: count > 1 ? (first - last) / (count - 1) : pitch }
    if (made.leading >= 1.32 * size || count === 1) break
  }
  const leading = Math.min(made.leading, Math.max(1.9 * made.size, 1.05 * pitch))
  let x = first
  return made.parts.flatMap(({ block, lines }) => lines.map((line) => {
    const isSet = !line.isLast || !!line.isEven
    const { boxes } = placeLine(line, high / made.size, { isSet })
    const own = { block, isDown: true, x, size: made.size, boxes: boxes.map((box) => ({ text: UPRIGHT[box.text] ?? box.text, k: box.k, isWide: box.isWide || /^\d{1,2}$/.test(box.text), w: box.w * made.size, y: top + box.x * made.size })) }
    x -= leading
    return own
  })).filter(({ boxes }) => boxes.length)
}

export function boundsOf(line, box) {
  if (line.isDown) return { x0: line.x - 0.5 * line.size, x1: line.x + 0.5 * line.size, y0: box.y, y1: box.y + box.w }
  return { x0: box.x, x1: box.x + box.w, y0: line.y - 0.86 * line.size, y1: line.y + 0.24 * line.size }
}

export function roomBelow(block, blocks, H, others = []) {
  const next = [...blocks.filter((other) => other !== block), ...others].filter((other) => other.y0 > block.y1 - 0.004 && overlap(block, other) > 0).map(({ y0 }) => y0)
  return H * (Math.min(1, ...next, block.y1 + 3 * block.h) - block.y1)
}

function roomBeside(block, blocks) {
  const level = blocks.filter((other) => other !== block && Math.abs(other.lines[0].base - block.lines[0].base) < 0.5 * block.h)
  const after = Math.min(...level.filter(({ x0 }) => x0 >= block.x1).map(({ x0 }) => x0 - 0.012), Infinity)
  const before = Math.max(...level.filter(({ x1 }) => x1 <= block.x0).map(({ x1 }) => x1 + 0.012), -Infinity)
  return { before, after, isAlone: !level.length }
}

export function setAnchored(block, blocks, how, cap = Infinity) {
  const { W, H, to } = how
  const measure = how.ruler(block)
  const region = { blocks: [block] }
  const at = measured(region, how)
  const beside = roomBeside(block, blocks)
  const isMiddle = block.align === 'middle' && beside.isAlone
  const x0 = isMiddle ? Math.min(at.x0, W * block.column.left) : W * block.x0
  const { until, leader } = block.isEntry && !isRightFirst(to) ? block.lines[0] : {}
  const limit = until ? until - (ENTRY.gap * at.h) / W : block.isEntry || !beside.isAlone ? Math.min(beside.after, Math.max(block.x1, block.isEntry ? block.x1 : block.column.right)) : Math.max(block.column.right, block.x1)
  const x1 = isMiddle ? Math.max(at.x1, W * block.column.right) : W * limit
  const wide = Math.max(x1 - x0, W * (block.x1 - block.x0))
  const base = at.h * sizeFor(region, how)
  const tokens = tokensOf(partsOf(block.said), { to, measure, isCut: false })
  const room = roomBelow(block, blocks, H, how.others)
  const pitch = Math.max(at.pitch, 1.16 * at.h)
  const most = block.isEntry || block.isEdge ? 1 : at.count + Math.floor(Math.max(0, room - 0.5 * at.h) / pitch)
  let [lines, size] = [[], base]
  for (const scale of [...SIZES, 0.45, 0.4, 0.35]) {
    size = base * scale
    if (size > cap) continue
    lines = breakLines(tokens, wide / size, { measure, isLoose: true, isBalanced: !block.isEntry })
    if (lines.length <= (scale > ANCHORED[0] ? at.count : most) && lines.every(({ natural }) => natural * size < 1.004 * wide)) break
  }
  const step = lines.length > at.count ? Math.max(1.12 * size, Math.min(pitch, (at.last - at.first + room) / Math.max(1, lines.length - 1))) : at.pitch
  let y = at.first + (Math.max(0, at.count - lines.length) * at.pitch) / 2
  const align = isMiddle ? 'middle' : block.align === 'right' ? 'right' : 'left'
  return lines.flatMap((line) => {
    const row = drawn(placeLine({ ...line, indent: 0 }, wide / size, { align, isSet: false }), { block, x: x0, y, wide, size, to })
    y += step
    return leader ? row.map((one) => ({ ...one, leader: dotsAfter(one, { leader, until }, how) })) : row
  })
}

const dotsAfter = ({ x1, size }, { leader, until }, { W }) => ({ from: x1 + ENTRY.dots * size, last: leader.x1 * W, step: leader.step * W, until: until * W - ENTRY.dots * size })

function setEntries(entries, blocks, how) {
  const made = entries.map((block) => setAnchored(block, blocks, how))
  const sizes = made.map((lines, k) => (lines[0]?.size ?? 0) / entries[k].h)
  const usual = Math.max(ENTRY.least * Math.max(...sizes), Math.min(...sizes))
  return made.map((lines, k) => (sizes[k] > 1.001 * usual ? setAnchored(entries[k], blocks, how, 1.001 * usual * entries[k].h) : lines))
}

function wordsOfBlock({ block, shares }, { words, W, H }) {
  const parts = []
  for (const share of shares) {
    const own = []
    let word = null
    for (let i = share.a; i < share.b; i += 1) {
      const spot = block.at[i]
      const letter = block.text[i]
      const line = block.lines.findIndex(({ a, b }) => spot >= a && spot < b)
      if (line < 0 || /\s/.test(letter)) { word = null; continue }
      const isWide = WIDE.test(letter) && !HANGUL.test(letter)
      if (!word || word.line !== line || isWide || word.isWide) {
        const isJoined = word && (word.line !== line || isWide || word.isWide)
        own.push(word = { line, letter: isWide ? letter : '', isWide, isJoined: !!isJoined, k: share.k, x0: words.xs[spot], x1: words.xe[spot], y0: block.lines[line].y0, y1: block.lines[line].y1, base: block.lines[line].base })
      } else word.x1 = Math.max(word.x1, words.xe[spot])
    }
    for (const one of own) Object.assign(one, { from: block.lines[one.line], h: block.lines[one.line].h, px: (one.x1 - one.x0) * W, up: (one.base - one.y0) * H, down: (one.y1 - one.base) * H })
    parts.push({ share, own: own.filter(({ px }) => px > 0) })
  }
  return parts.filter(({ own }) => own.length)
}

function underneath(tokens, spans, em) {
  const whole = spans.reduce((sum, { x0, x1 }) => sum + x1 - x0, 0)
  const need = tokens.reduce((sum, { w }) => sum + w, 0) * em
  let best = null
  for (const lead of LEADS) {
    const made = shareOut(tokens, spans, em, { need, whole, lead })
    if (!best || made.most < best.most) best = made
    if (best.most <= 1) break
  }
  return best
}

function shareOut(tokens, spans, em, { need, whole, lead }) {
  const pace = Math.max(1, need / whole)
  const rows = []
  let at = 0
  let used = 0
  let given = 0
  spans.forEach((span, n) => {
    given += span.x1 - span.x0
    const isLast = n === spans.length - 1
    const goal = need * Math.min(1, (lead * given) / whole)
    const row = []
    let x = 0
    while (at < tokens.length) {
      const token = tokens[at]
      const wide = token.w * em
      if (!isLast && !row.length && !token.glue && x + wide > 1.02 * (span.x1 - span.x0)) break
      const isOver = !isLast && token.canBreak && (used >= goal - 0.3 * em || x + wide + (tokens[at + 1]?.w ?? 0) * em > (span.x1 - span.x0) * pace + 0.2 * em)
      if (isOver) { at += 1; used += wide; break }
      row.push({ ...token, x })
      x += wide
      used += wide
      at += 1
    }
    rows.push({ span, row: row.filter((token) => !token.glue), long: x })
  })
  return { rows, most: Math.max(0, ...rows.map(({ span, long }) => long / Math.max(1e-6, span.x1 - span.x0))) }
}

export function setBoth(region, blocks, how, most = { k: Infinity, em: Infinity }) {
  const { H, to } = how
  const measure = how.ruler(region.blocks[0])
  const at = measured(region, how)
  const wide = at.x1 - at.x0
  const last = region.blocks.at(-1)
  const extra = region.kind === 'body' ? 0 : Math.max(0, roomBelow(last, blocks, H, how.others) - 0.35 * at.h)
  const height = at.foot - at.top + Math.min(extra, 1.2 * at.h * at.count)
  const parts = region.blocks.map((block) => ({
    block, indent: block.align === 'left' && !block.from ? block.indent * how.W : 0,
    sentences: wordsOfBlock(block.said, how).map((one) => {
      const wide = one.own.reduce((sum, { px }) => sum + px, 0)
      const spaces = one.own.filter(({ isJoined }, n) => n && !isJoined).length
      const joints = one.own.filter(({ isWide }) => isWide).length
      const need = tokensOf([{ text: one.share.text, k: one.share.k }], { to, measure }).reduce((sum, token) => sum + (token.w ?? 0), 0)
      return { ...one, wide, spaces, joints, need }
    }),
  })).filter(({ sentences }) => sentences.length)
  if (!parts.length) return { lines: [], images: [] }
  const spread = ({ wide: own, spaces, joints, need }, k, em) => {
    const plain = (own + BOTH.gap * at.h * spaces) * k
    const most = (spaces * BOTH.wider.space + joints * BOTH.wider.letter) * at.h * k
    return { plain, more: Math.min(most, Math.max(0, need * em * 1.03 - plain)) }
  }
  const rowsFor = (k, em) => parts.reduce((sum, { indent, sentences }) => sum + Math.max(1, Math.ceil((indent * k + sentences.reduce((all, one) => { const { plain, more } = spread(one, k, em); return all + plain + more + BOTH.gap * at.h * k }, 0)) / (0.98 * wide))), 0)
  const [ownHeight, nextHeight] = region.blocks[0].heights ?? [FACTOR.middle, FACTOR.middle]
  const seen = isEastern(region.blocks[0]) ? 1 : 1 + FACTOR.lift * (ownHeight - FACTOR.middle)
  const narrow = (isEast(to) ? 1 : BOTH.west - FACTOR.lift * (nextHeight - FACTOR.middle)) * seen * how.size
  let best = null
  for (let k = BOTH.from; k >= BOTH.to; k -= BOTH.step) {
    for (let share = 1.02; share >= 0.5; share -= 0.04) {
      const em = share * at.h * k * narrow
      if (rowsFor(k, em) * (BOTH.own * at.h * k + BOTH.said * em) > height) continue
      const worth = Math.min(at.h * k * seen, (em * 1.12) / how.size)
      if (!best || worth > best.worth) best = { k, em, worth }
      break
    }
  }
  best ??= { k: BOTH.to, em: 0.7 * at.h * BOTH.to }
  best = { k: Math.min(best.k, most.k), em: Math.min(best.em, most.em * at.h) }
  const lay = ({ k, em }) => {
    const rows = []
    for (const { block, indent, sentences } of parts) {
      const tokens = []
      for (const one of sentences) {
        const { more } = spread(one, k, em)
        const units = one.spaces * BOTH.wider.space + one.joints * BOTH.wider.letter
        const unit = units ? more / units : 0
        one.own.forEach((word, n) => {
          const isApart = n === 0 || !word.isJoined
          const isTied = !!word.letter && CLOSE.includes(word.letter) || !!one.own[n - 1]?.letter && OPEN.includes(one.own[n - 1].letter)
          const w = (n === 0 ? BOTH.gap * at.h * k : isApart ? BOTH.gap * at.h * k + unit * BOTH.wider.space : 0) + (n && one.own[n - 1].isWide ? unit * BOTH.wider.letter : 0)
          if (tokens.length) tokens.push({ glue: true, canBreak: (isApart || word.isWide) && !isTied, w, more: isApart ? 0.18 * at.h * k : word.isWide ? 0.05 * at.h * k : 0, less: isApart ? 0.035 * at.h * k : 0 })
          tokens.push({ word, share: one.share, w: word.px * k })
        })
      }
      const lines = breakPart(tokens, wide, indent * k, { isFull: false })
      rows.push(...lines.map((line, n) => ({ block, ...line, tokens: tokens.slice(line.from, line.to), isEnd: n === lines.length - 1 })))
    }
    return rows
  }
  for (let tries = 0; tries < 8; tries += 1) {
    best.rows = lay(best)
    best.slot = height / best.rows.length
    best.own = BOTH.own * at.h * best.k
    if (best.own + BOTH.said * best.em <= 1.005 * best.slot) break
    best = { ...best, k: 0.97 * best.k, em: 0.965 * best.em }
  }
  const { k, rows, slot, own } = best
  const images = []
  const spans = new Map()
  rows.forEach(({ block, tokens, ratio, indent, isLast }, n) => {
    const isSet = block.align === 'left' && !isLast
    const rate = Math.min(isSet ? WIDEST : 0, ratio)
    const long = tokens.reduce((sum, token) => sum + token.w + (token.glue ? (rate >= 0 ? rate * token.more : rate * token.less) : 0), 0)
    const lead = Math.max(0, slot - own - BOTH.said * best.em) / 2
    const base = at.top + n * slot + lead + 0.84 * at.h * k
    let x = at.x0 + (block.align === 'middle' ? (wide - long) / 2 : block.align === 'right' ? wide - long : indent)
    for (const token of tokens) {
      if (token.glue) { x += token.w + (rate >= 0 ? rate * token.more : rate * token.less); continue }
      const { word, share } = token
      images.push({ word, x, y: base, k })
      const name = `${region.blocks.indexOf(block)} ${share.k}`
      if (!spans.has(name)) spans.set(name, { block, share, spans: [] })
      const list = spans.get(name).spans
      if (list.at(-1)?.n === n) list.at(-1).x1 = x + token.w
      else list.push({ n, x0: x, x1: x + token.w, base })
      x += token.w
    }
  })
  let em = Math.max(0.3 * at.h, best.em)
  const reach = (list) => list.map((span, n) => (n === list.length - 1 ? { ...span, x1: Math.max(span.x1, nextStart(spans, span, at.x1) - 0.3 * at.h * k) } : span))
  const all = [...spans.values()].map((one) => ({ ...one, spans: reach(one.spans) }))
  for (const one of all) one.tokens = tokensOf([{ text: one.share.text, k: one.share.k }], { to, measure }).filter(({ isEnd }) => !isEnd)
  const full = em
  for (let share = 1; share >= BOTH.least; share -= 0.03) {
    em = share * full
    if (all.filter(({ tokens, spans: list }) => BOTH.even * underneath(tokens, list, em).most > 1).length <= BOTH.odd * all.length) break
  }
  const lines = []
  for (const { block, tokens, spans: list } of all) {
    let size = em
    let made = underneath(tokens, list, size)
    while (made.most > 1 && size > 0.5 * em) {
      size *= 0.97
      made = underneath(tokens, list, size)
    }
    const { rows: found } = made
    for (const { span, row, long } of found) {
      if (!row.length) continue
      const isMiddle = block.align === 'middle'
      const start = isMiddle ? (span.x0 + span.x1 - long) / 2 : span.x0
      const y = span.base + 0.3 * at.h * k + 0.9 * em
      lines.push({ block, y, size, x0: start, x1: start + long, boxes: row.map((box) => ({ text: box.text, k: box.k, isWide: box.isWide, w: box.w * size, x: start + box.x })) })
    }
  }
  if (isRightFirst(to)) for (const line of lines) line.boxes = mirrored(line.boxes, line.x0 + line.x1)
  return { lines, images, k, em: em / at.h, count: at.count }
}

function nextStart(spans, { n, x1 }, edge) {
  let next = edge
  for (const { spans: list } of spans.values()) for (const span of list) if (span.n === n && span.x0 > x1 - 1 && span.x0 < next) next = span.x0
  return next
}

function follow(lines, images, at) {
  for (const line of lines) {
    if (line.isDown) continue
    const dx = at(line.y)
    line.x0 += dx
    line.x1 += dx
    for (const box of line.boxes) box.x += dx
  }
  for (const image of images) image.x += at(image.y)
}

function isQuoted(region, before, next) {
  const [first] = region.blocks
  const [last] = before.blocks
  return region.kind === 'caption' && next && before.kind === 'body' && next.kind === 'body' && first.align === 'left' && first.h > FLOW.quoted * last.h && region.blocks.reduce((sum, { lines }) => sum + lines.length, 0) > 1
}

function flowsOf(regions, how) {
  const flows = []
  let open = null
  regions.forEach((region, k) => {
    const before = open?.at(-1)
    const joins = before && (goesOn(before, region, how) || isQuoted(region, before, regions[k + 1]) && goesOn(before, { ...region, kind: 'body' }, how) && goesOn({ ...region, kind: 'body' }, regions[k + 1], how))
    if (joins) open.push(joins && region.kind === 'caption' ? { ...region, kind: 'body', isQuote: true } : region)
    else flows.push(open = [region])
  })
  return flows
}

function setFlows(flows) {
  const groups = []
  for (const flow of flows) {
    const [{ h, kind }] = flow.main.region.blocks
    const group = groups.find((other) => other.kind === kind && Math.abs(h / other.h - 1) < ALIKE)
    if (group) group.all.push(flow)
    else groups.push({ kind, h, all: [flow] })
  }
  for (const { all } of groups) {
    for (const flow of all) flow.made = flow.find()
    if (all.length < 2) continue
    const most = common(all.map(({ made, main }) => ({ ...made, wide: main.wide ** 2 })), 'scale', 1.001) || undefined
    for (const flow of all) if (most && flow.made.scale > most) flow.made = flow.find(most)
    const longest = Math.max(...all.map(({ made }) => made.count))
    const cap = FLOW.even * Math.min(...all.filter(({ made }) => made.count > 2 && made.count >= FLOW.share * longest).map(({ made }) => made.leading), Infinity)
    for (const flow of all) if (flow.made.leading > cap) flow.made = flow.solve(flow.made.scale, cap)
  }
}

const emOf = ({ h, scale = 1 }) => h * scale
const lettersOf = (some) => some.reduce((sum, { text }) => sum + text.length, 0)

function middleBy(blocks, valueOf) {
  let left = lettersOf(blocks) / 2
  const sorted = [...blocks].sort((one, other) => valueOf(one) - valueOf(other))
  return valueOf(sorted.find(({ text }) => (left -= text.length) <= 0) ?? sorted.at(-1))
}

function evenScales(blocks, em) {
  const running = blocks.filter(({ kind, isDown, isEntry }) => kind === 'body' && !isDown && !isEntry)
  if (!running.length) return null
  const usual = middleBy(running, ({ scale = 1 }) => scale)
  for (const block of running) if (Math.abs((block.scale ?? 1) / usual - 1) < SAME_TYPE) block.scale = usual
  const own = middleBy(running, emOf)
  if (em && Math.abs(em / own - 1) < SAME_TYPE) for (const block of running) block.scale = (block.scale ?? 1) * (em / own)
  return own
}

const inkOf = ({ x0, x1, y, size }) => ({ x0, x1, y0: y - INK.up * size, y1: y + INK.down * size, size })
const printOf = ({ lines, h }, { W, H }) => lines.map((line) => ({ x0: W * line.x0, x1: W * line.x1, y0: H * (line.base - INK.up * h), y1: H * (line.base + INK.down * h), size: H * h }))

const roomOf = (marks) => ({ x0: Math.min(...marks.map(({ x0 }) => x0)), x1: Math.max(...marks.map(({ x1 }) => x1)), y0: Math.min(...marks.map(({ y0 }) => y0)), y1: Math.max(...marks.map(({ y1 }) => y1)), size: marks[0].size })

function isOn(one, other) {
  const least = Math.min(one.size, other.size)
  return Math.min(one.x1, other.x1) - Math.max(one.x0, other.x0) > CLASH.across * least && Math.min(one.y1, other.y1) - Math.max(one.y0, other.y0) > CLASH.down * least
}

const meet = (some, others) => some.reduce((sum, one) => sum + others.filter((other) => isOn(one, other)).length, 0)

function clashes(rows) {
  const found = new Map()
  const add = (block, other) => { if (!found.has(block)) found.set(block, new Set()); found.get(block).add(other) }
  const all = [...rows]
  all.forEach(([block, own], k) => {
    if (own.some((one, n) => own.slice(n + 1).some((other) => Math.abs(one.y0 - other.y0) > 0.01 && isOn(one, other)))) add(block, block)
    for (const [other, theirs] of all.slice(k + 1)) if (meet(own, theirs)) { add(block, other); add(other, block) }
  })
  return found
}

function setAtHome(blocks, how) {
  const column = { left: Math.min(...blocks.map(({ x0 }) => x0)), right: Math.max(...blocks.map(({ x1 }) => x1)) }
  const align = blocks.every((block) => block.align === 'middle') ? 'middle' : 'left'
  const main = blocks.reduce((most, block) => (block.text.length > most.text.length ? block : most))
  const { h, scale, heights } = main
  const homes = new Map(blocks.map((block) => [{ ...block, h, scale, heights, align, column, inset: 0, indent: block.lines.length > 1 ? block.indent : 0 }, block]))
  const flow = flowOf([itemOf({ kind: 'body', blocks: [...homes.keys()] }, { ...how, ruler: () => how.ruler(main) })], how)
  return flow.draw(flow.find(1)).lines.map((line) => ({ ...line, block: homes.get(line.block) }))
}

const bitsOf = (text) => {
  const plain = text.replace(/[^\p{L}\p{N}]/gu, '').toLowerCase()
  return new Set(Array.from({ length: Math.max(1, plain.length - 2) }, (_, k) => plain.slice(k, k + 3)))
}

function isTwice(block, other, print) {
  const own = bitsOf(block.text)
  const theirs = bitsOf(own.size > CLASH.short ? other.text : other.lines.filter((_, k) => meet([print.get(other)[k]], print.get(block))).map(({ text }) => text).join(' '))
  return [...own].filter((bit) => theirs.has(bit)).length >= CLASH.same * own.size
}

function apart(blocks, lines, how) {
  const upright = lines.filter(({ isDown }) => !isDown)
  const rows = new Map()
  for (const line of upright) rows.set(line.block, [...(rows.get(line.block) ?? []), line])
  const ink = new Map([...rows].map(([block, own]) => [block, own.map(inkOf)]))
  let found = clashes(ink)
  if (!found.size) return { lines, left: [] }
  const print = new Map(blocks.map((block) => [block, printOf(block, how)]))
  const isUnder = (block, other) => meet(print.get(block), print.get(other)) > 0 && !isTwice(block, other, print) && !isTwice(other, block, print)
  const put = (group) => {
    const made = setAtHome(group, how)
    for (const block of group) {
      rows.set(block, made.filter((line) => line.block === block))
      ink.set(block, rows.get(block).map(inkOf))
    }
  }
  const home = new Set()
  for (let some = [...found.keys()]; some.length; some = [...clashes(ink).keys()].filter((block) => !home.has(block))) {
    for (const block of some) {
      home.add(block)
      put([block])
    }
  }
  const groups = new Map()
  for (const [block, others] of clashes(ink)) {
    for (const other of others) {
      if (other === block || !isUnder(block, other)) continue
      const group = new Set([...(groups.get(block) ?? [block]), ...(groups.get(other) ?? [other])])
      for (const one of group) groups.set(one, group)
    }
  }
  const together = (group) => put([...group].sort((one, other) => one.lines[0].base - other.lines[0].base))
  for (const group of new Set(groups.values())) together(group)
  const isInside = (block, other) => meet([roomOf(print.get(other))], print.get(block)) > 0 && meet(ink.get(other), print.get(block)) > 0 && !isTwice(block, other, print) && !isTwice(other, block, print)
  const shared = new Map()
  for (const [block, others] of clashes(ink)) {
    for (const other of others) {
      if (other === block || !isInside(block, other)) continue
      const group = new Set([block, other].flatMap((one) => [...(shared.get(one) ?? groups.get(one) ?? [one])]))
      for (const one of group) shared.set(one, group)
    }
  }
  const isWithin = (block, group) => { const room = roomOf([...group].flatMap((one) => print.get(one))); return print.get(block).every((line) => isOn(room, line)) }
  for (const group of new Set(shared.values())) {
    const before = [...rows].map(([block, own]) => [block, own, ink.get(block)])
    for (let isOpen = true; isOpen;) {
      together(group)
      const still = clashes(ink)
      const touched = [...group].flatMap((block) => [...(still.get(block) ?? [])])
      const more = touched.filter((block) => !group.has(block) && isWithin(block, group))
      isOpen = more.length > 0
      for (const block of more) group.add(block)
      if (isOpen || !touched.length) continue
      for (const [block, own, marks] of before) {
        rows.set(block, own)
        ink.set(block, marks)
      }
    }
  }
  const left = []
  const leave = (block) => { rows.delete(block); ink.delete(block); left.push(block) }
  const worth = ([block, others]) => block.text.length / others.size
  while ((found = clashes(ink)).size) leave([...found].sort((one, other) => worth(one) - worth(other))[0][0])
  for (let k = 0; k < left.length; k += 1) {
    const under = print.get(left[k])
    for (const [block, own] of [...ink]) {
      const isLost = isUnder(left[k], block)
      if (isLost || block.text.length < CLASH.dear * left[k].text.length && !meet(print.get(block), under) && meet(own, under)) leave(block)
    }
  }
  return { lines: [...lines.filter(({ isDown }) => isDown), ...[...rows.values()].flat()], left }
}

export function setPage(blocks, how) {
  const set = blocks.filter(({ said }) => said?.shares.length)
  const em = evenScales(set, how.em)
  const ragged = { body: isRagged(blocks, how), note: isRagged(blocks, how, 'note'), caption: isRagged(blocks, how, 'caption') }
  const isBoth = ({ blocks: [first] }) => how.layout === 'both' && !first.isDown && !first.lines.some(({ left }) => left)
  const own = { ...how, ragged, beside: set }
  const parts = flowsOf(regionsOf(set), how).flatMap((regions) => {
    if (regions.some(isBoth)) return regions.map((region) => ({ region, both: true }))
    const [first] = regions[0].blocks
    if (regions.length === 1 && (first.isDown || first.isEntry || first.isEdge || regions[0].kind === 'head' || first.lines.length === 1 && regions[0].blocks.length === 1 && first.kind !== 'body')) {
      if (first.isEntry && !first.isDown) return [{ entry: first }]
      return [{ made: { lines: first.isDown && isEast(how.to) ? setDown(regions[0], how) : setAnchored(first, blocks, how), images: [] } }]
    }
    if (regions.every(({ kind }) => kind === 'head')) return regions.map(({ blocks: [block] }) => ({ made: { lines: setAnchored(block, blocks, how), images: [] } }))
    return [{ flow: flowOf(regions.map((region) => itemOf(region, own)), own) }]
  })
  const entries = parts.filter(({ entry }) => entry)
  setEntries(entries.map(({ entry }) => entry), blocks, how).forEach((lines, k) => { entries[k].made = { lines, images: [] } })
  setFlows(parts.filter(({ flow }) => flow).map(({ flow }) => flow))
  for (const part of parts) if (part.flow) part.made = part.flow.draw(part.flow.made)
  const both = parts.filter((part) => part.both)
  for (const part of both) part.made = setBoth(part.region, blocks, how)
  const pairs = both.filter(({ made }) => made.k)
  const kinds = new Map()
  for (const part of pairs) { const name = `${part.region.kind} ${Math.round(Math.log(part.region.blocks[0].h) / ALIKE)}`; kinds.set(name, [...(kinds.get(name) ?? []), part]) }
  for (const all of kinds.values()) {
    if (all.length < 2) continue
    const sets = all.map(({ made }) => made)
    const most = { k: common(sets, 'k') || Infinity, em: common(sets, 'em') || Infinity }
    for (const part of all) part.made = setBoth(part.region, blocks, how, most)
  }
  const main = parts.filter(({ flow }) => flow?.main.region.kind === 'body').map(({ flow }) => flow).sort((one, other) => other.lines - one.lines)[0]
  const tone = main && main.lines >= TONED ? { scale: main.made.scale, leading: main.made.leading, lines: main.lines, em } : null
  const images = parts.flatMap(({ made }) => made.images)
  const { lines, left } = how.layout === 'both' ? { lines: parts.flatMap(({ made }) => made.lines), left: [] } : apart(set, parts.flatMap(({ made }) => made.lines), own)
  const drift = set.find((block) => block.drift)?.drift ?? 0
  if (drift) follow(lines, images, (y) => drift * (y / how.H - 0.5) * how.W)
  return { lines, images, tone, left }
}
