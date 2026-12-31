const EAST = new Set(['zh-Hans', 'zh-Hant', 'ja', 'ko'])
const RIGHT_FIRST = new Set(['ar', 'he', 'fa'])
const NO_SPACES = new Set(['th'])
const WIDE = /[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/
const HANGUL = /[\uac00-\ud7af]/
const NOTE_CLOSER = -0.42
const NOTES = '⁰¹²³⁴⁵⁶⁷⁸⁹'
const CLOSE = NOTES + '，。、；：！？）》」』】〉”’…—·,.;:!?)]}»›％%ー々〻ゝゞぁぃぅぇぉっゃゅょァィゥェォッャュョヶๆฯ'
const OPEN = '（《「『【〈“‘([{«‹'
const HALF_CLOSE = '，。、；：）》」』】〉”’'
const HALF_OPEN = '（《「『【〈“‘'
const QUOTED = '“”‘’…—'
const DASH = '——'
const LATIN = /[\p{Script=Latin}\p{N}]/u
const BACKWARD = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]/
const SPACE = { w: 0.25, more: 0.17, less: 0.075 }
const TIED = { w: 0.19, more: 0.02, less: 0.04 }
const TRACK = { w: 0, more: 0.09, less: 0.012 }
const JOINED = { w: 0, more: 0.006, less: 0 }
const WITHOUT_SPACES = { w: 0, more: 0.012, less: 0 }
const BESIDE_LATIN = { w: 0.2, more: 0.1, less: 0.08 }
const HYPHEN_COST = 700
const LOOSEST = 4
const WIDEST = 3 * LOOSEST
const LEAST_LAST = 1.6
const FULL = { wide: 0.75, narrow: 1.7 }
const LEADING = { east: [1.34, 1.92], west: [1.09, 1.5] }
const SIZES = Array.from({ length: 26 }, (_, k) => 1 - 0.02 * k)
const LARGER = [1.02, 1.04, 1.06, 1.08, 1.1, 1.12, 1.14]
const FACTOR = { eastOfWest: 0.98, westOfEast: 1.06, lift: 0.9, middle: 0.43 }
const INDENT_EAST = 2
const COMMON = 0.3
const EVEN = 1.06
const NEAR_REGION = 2.4
const ALIKE = 0.07
const ANCHORED = [0.72, 0.5]
const LEADS = [1, 1.05, 1.12, 1.25, 1.5, 3]
const BOTH = { from: 0.9, to: 0.46, step: 0.02, own: 1.16, said: 1.14, west: 0.94, even: 0.9, least: 0.55, odd: 0.12, gap: 0.29, wider: { space: 0.5, letter: 0.36 } }

export const isEast = (to) => EAST.has(to)
export const isRightFirst = (to) => RIGHT_FIRST.has(to)

const glue = (kind, extra) => ({ glue: true, ...kind, ...extra })

const besideEachOther = (before, next) => (HALF_CLOSE.includes(before) && (HALF_CLOSE.includes(next) || HALF_OPEN.includes(next)) || HALF_OPEN.includes(before) && HALF_OPEN.includes(next) ? -0.5 : 0)

function bitsOf(word, isChinese, isJoined) {
  const letters = [...word]
  const isWide = letters.map((letter, k) => (WIDE.test(letter) && !HANGUL.test(letter)) || isChinese && QUOTED.includes(letter) && !(LATIN.test(letters[k - 1] ?? '') && LATIN.test(letters[k + 1] ?? '')))
  const bits = []
  letters.forEach((letter, k) => {
    if (isJoined && isWide[k] && isWide[k - 1] && bits.at(-1).text + letter === DASH) bits.at(-1).text = DASH
    else if (isWide[k] || !k || isWide[k - 1]) bits.push({ text: letter, isWide: isWide[k] })
    else bits.at(-1).text += letter
  })
  return bits
}

function cutsOf(text, hyphens) {
  const cuts = []
  for (const { 0: part, index } of text.matchAll(/[^-–—/]+[-–—/]*/gu)) {
    const [head] = /^[^\p{L}]*/u.exec(part)
    const word = part.slice(head.length).replace(/[^\p{L}]+$/u, '')
    if (hyphens && word.length > 4) for (const at of hyphens.points(word)) cuts.push({ at: index + head.length + at, isSoft: true })
    const end = index + part.length
    if (end < text.length && /\p{L}[-–—/]+$/u.test(part) && /^\p{L}{2}/u.test(text.slice(end))) cuts.push({ at: end, isSoft: false })
  }
  return cuts.sort((one, other) => one.at - other.at)
}

export function tokensOf(parts, { to, measure, hyphens = null, isJoined = true }) {
  const tokens = []
  const segmenter = NO_SPACES.has(to) && typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(to, { granularity: 'word' }) : null
  let last = null
  const add = ({ text, isWide }, k) => {
    if (last && !tokens.at(-1).glue) {
      const wideBefore = last.isWide
      const isNote = NOTES.includes(isWide ? last.text.at(-1) : text[0])
      const squeeze = wideBefore && isWide ? besideEachOther(last.text, text) : wideBefore && isNote && HALF_CLOSE.includes(last.text) ? NOTE_CLOSER : 0
      const canBreak = !(isWide && CLOSE.includes(text[0])) && !(CLOSE.includes(text[0]) && !isWide) && !OPEN.includes(last.text.at(-1))
      const kind = wideBefore !== isWide && !isNote && /[\p{L}\p{N}.%)]/u.test(isWide ? last.text.at(-1) : text[0]) && /[\p{L}《「『（]/u.test(isWide ? text : last.text) ? BESIDE_LATIN : wideBefore || isWide ? TRACK : segmenter ? WITHOUT_SPACES : JOINED
      tokens.push(glue(kind, { w: kind.w + squeeze, canBreak, isFixed: !wideBefore && !isWide }))
    }
    const cuts = isWide ? [] : cutsOf(text, hyphens)
    const box = { text, k, w: text === DASH ? 2 : measure(text, isWide), isWide, cuts, tail: isWide && HALF_CLOSE.includes(text) ? 0.5 : 0, head: isWide && HALF_OPEN.includes(text) ? 0.5 : 0 }
    tokens.push(box)
    last = box
  }
  parts.forEach(({ text, k, isBreak }, at) => {
    if (isBreak && at) {
      tokens.push({ isEnd: true })
      last = null
    }
    const plain = text.replace(/\s+/g, ' ').replace(/(?<=\p{L})'(?=\p{L}|\s|$)/gu, '’').trim()
    const words = isEast(to) && to !== 'ko' ? plain.replace(/([\u2e80-\u9fff\uff00-\uff60]) (?=[\p{L}\p{N}\u2e80-\u9fff\uff00-\uff60])|([\p{L}\p{N}]) (?=[\u2e80-\u9fff\uff00-\uff60])/gu, '$1$2') : plain
    if (last && !tokens.at(-1).glue && !(isEast(to) && to !== 'ko' && (WIDE.test(last.text) || WIDE.test(words[0] ?? '')))) tokens.push(glue(SPACE, { canBreak: true }))
    words.split(' ').forEach((word, n) => {
      if (n && last) {
        const isTied = /^[»:;!?]/.test(word) || /«$/.test(last.text)
        if (!tokens.at(-1).glue) tokens.push(glue(isTied ? TIED : SPACE, { canBreak: !isTied }))
      }
      for (const bit of segmenter ? [...segmenter.segment(word)].map(({ segment }) => ({ text: segment, isWide: false })) : bitsOf(word, to.startsWith('zh'), isJoined)) add(bit, k)
    })
  })
  while (tokens.at(-1)?.glue) tokens.pop()
  return tokens
}

function withHyphens(tokens, measure) {
  const found = []
  for (const token of tokens) {
    if (!token.cuts?.length) { found.push(token); continue }
    let from = 0
    for (const { at, isSoft } of token.cuts) {
      const text = token.text.slice(from, at)
      found.push({ ...token, text, w: measure(text), cuts: [] }, { glue: true, w: 0, more: 0, less: 0, canBreak: true, isJoint: true, hyphen: isSoft ? measure('-') : 0 })
      from = at
    }
    const text = token.text.slice(from)
    found.push({ ...token, text, w: measure(text), cuts: [] })
  }
  return found
}

function breakPart(tokens, wide, indent, { isFull = false, isLoose = false } = {}) {
  const boxes = tokens.length
  const sums = { w: [0], more: [0], less: [0] }
  for (const { w = 0, more = 0, less = 0 } of tokens) {
    sums.w.push(sums.w.at(-1) + w)
    sums.more.push(sums.more.at(-1) + more)
    sums.less.push(sums.less.at(-1) + less)
  }
  const spots = [{ at: 0, cost: 0, from: null, line: 0 }]
  const ends = []
  for (let k = 0; k < boxes; k += 1) if (tokens[k].glue && tokens[k].canBreak) ends.push(k)
  ends.push(boxes)
  for (const end of ends) {
    const isLast = end === boxes
    let best = null
    for (let s = spots.length - 1; s >= 0; s -= 1) {
      const spot = spots[s]
      const room = wide - (spot.at === 0 ? indent : 0)
      const last = tokens[end - 1]
      const natural = sums.w[end] - sums.w[spot.at] + (isLast ? 0 : tokens[end].hyphen ?? 0) - (last?.tail ?? 0) - (tokens[spot.at]?.head ?? 0)
      const less = sums.less[end] - sums.less[spot.at]
      const slack = room - natural
      if (slack < -less - 1e-6) {
        if (best || natural > 2.2 * room) break
        if (spot.at !== spots.at(-1).at) continue
      }
      const more = sums.more[end] - sums.more[spot.at]
      let ratio = slack >= 0 ? (more > 0 ? slack / more : slack > 0.02 ? WIDEST : 0) : (less > 0 ? slack / less : -1)
      let cost = 0
      if (isLast && !isFull) {
        ratio = Math.min(0, ratio)
        cost = natural < LEAST_LAST && spot.at ? 4000 : 0
      }
      cost += (10 + 100 * Math.min(WIDEST, Math.abs(ratio)) ** 3) ** (isLoose ? 1 : 1.2) + (tokens[end]?.hyphen ? HYPHEN_COST : 0) + (slack < -less - 1e-6 ? 1e7 : 0)
      if (!best || spot.cost + cost < best.cost) best = { at: end + (isLast ? 0 : 1), end, cost: spot.cost + cost, from: spot, ratio, isLast, natural }
    }
    if (best) spots.push(best)
  }
  const lines = []
  for (let spot = spots.at(-1); spot?.from; spot = spot.from) lines.unshift({ from: spot.from.at, to: spot.end, ratio: spot.ratio, hasHyphen: !!tokens[spot.end]?.hyphen, isLast: spot.isLast, natural: spot.natural, indent: spot.from.at === 0 ? indent : 0 })
  return lines
}

export function breakLines(tokens, wide, { indent = 0, isFull = false, measure, isLoose = false }) {
  const parts = [[]]
  for (const token of tokens) token.isEnd ? parts.push([]) : parts.at(-1).push(token)
  return parts.filter((part) => part.length).flatMap((part, k, all) => {
    const split = withHyphens(part, measure)
    const own = k ? 0 : indent
    const full = isFull && k === all.length - 1 ? breakPart(split, wide, own, { isFull: true, isLoose }) : null
    const isGood = full && Math.max(...full.map(({ ratio }) => ratio)) < (split[0].isWide ? FULL.wide : FULL.narrow)
    return (isGood ? full.map((line) => ({ ...line, isEven: true })) : breakPart(split, wide, own, { isLoose })).map((line) => ({ ...line, tokens: split.slice(line.from, line.to) }))
  })
}

export function placeLine({ tokens, ratio, hasHyphen, indent }, wide, { align = 'left', isSet = true } = {}) {
  const last = tokens.length - 1
  const rate = Math.min(isSet ? WIDEST : 0, ratio)
  let x = -(tokens[0]?.head ?? 0)
  const boxes = []
  tokens.forEach((token, k) => {
    if (token.glue) {
      x += token.w + (rate >= 0 ? rate * token.more : rate * token.less)
      return
    }
    const before = boxes.at(-1)
    if (before && !before.isWide && !token.isWide && tokens[k - 1]?.isJoint) {
      before.text += token.text
      before.w += token.w
    } else boxes.push({ ...token, x })
    x += token.w
  })
  if (hasHyphen && boxes.length) boxes.at(-1).text += '-'
  const long = x - (tokens[last]?.tail ?? 0)
  const shift = align === 'middle' ? (wide - long) / 2 : align === 'right' ? wide - long : indent
  for (const box of boxes) box.x += shift
  return { boxes, x0: shift, x1: shift + long }
}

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
  return { x0, x1, first: H * lines[0].base, last: H * lines.at(-1).base, count: lines.length, pitch, h: H * blocks[0].h * (blocks[0].scale ?? 1), top: H * Math.min(...lines.map(({ y0 }) => y0)), foot: H * Math.max(...lines.map(({ y1 }) => y1)) }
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

export function setRegion(region, how, most = LARGER.at(-1)) {
  const { W, H, to, hyphens } = how
  const measure = how.ruler(region.blocks[0])
  const at = measured(region, how)
  const wide = at.x1 - at.x0
  const base = at.h * sizeFor(region, how)
  const east = isEast(to)
  const rows = region.blocks.map((block) => ({ block, tokens: tokensOf(partsOf(block.said), { to, measure, hyphens }) }))
  const gaps = gapsIn(region, at.pitch, H)
  const spare = gaps.reduce((sum, gap) => sum + gap, 0)
  const [low, usual] = LEADING[east ? 'east' : 'west']
  const own = (at.pitch / base) * 1.03
  const high = Math.max(usual, Math.min(own, 2.4))
  const room = region.blocks[0].isDown ? at.foot - at.top - base : at.last - at.first
  const lay = (scale) => {
    const size = base * scale
    const paragraphs = rows.map(({ block, tokens }) => {
      const isCarried = block.from > 0
      const indent = isCarried || block.align !== 'left' ? 0 : block.indent * W > 0.4 * at.h ? (east && to !== 'ko' ? INDENT_EAST : Math.min((block.indent * W) / size, 0.4 * (wide / size))) : 0
      return { block, lines: breakLines(tokens, wide / size, { indent, isFull: block.to < block.whole.length, measure }) }
    })
    const count = paragraphs.reduce((sum, { lines }) => sum + lines.length, 0)
    const steps = count - 1 + spare
    return { size, paragraphs, count, leading: steps > 0 ? room / steps : at.pitch }
  }
  let made = null
  if (at.count === 1 && !region.blocks[0].isDown) {
    for (const scale of SIZES) {
      made = lay(scale)
      if (made.count === 1) break
    }
  } else {
    for (const scale of SIZES.filter((scale) => scale <= most)) {
      made = lay(scale)
      if (made.leading >= low * made.size || made.count === 1) break
    }
    if (made.size === base && made.leading > high * made.size && made.count > 1) {
      for (const scale of LARGER.filter((scale) => scale <= most)) {
        const larger = lay(scale)
        if (larger.leading < low * larger.size) break
        made = larger
        if (larger.leading <= high * larger.size) break
      }
    }
  }
  const leading = Math.min(made.leading, high * made.size)
  let y = region.blocks[0].isDown ? at.top + 0.92 * made.size : at.first
  const lines = []
  made.paragraphs.forEach(({ block, lines: own }, n) => {
    y += gaps[n] * leading
    own.forEach((line) => {
      const align = block.align === 'left' ? 'left' : block.align
      const placed = placeLine(line, wide / made.size, { align, isSet: align === 'left' && (!line.isLast || !!line.isEven) })
      lines.push(...drawn(placed, { block, x: at.x0, y, wide, size: made.size, to }))
      y += leading
    })
  })
  return { lines, images: [], scale: made.size / base, count: made.count }
}

function common(sets, name) {
  const sorted = sets.filter(({ count, [name]: value }) => count > 1 && value).sort((one, other) => one[name] - other[name])
  const whole = sorted.reduce((sum, { count }) => sum + count, 0)
  let passed = 0
  return sorted.find(({ count }) => (passed += count) >= COMMON * whole)?.[name] * EVEN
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

export function setAnchored(block, blocks, how) {
  const { W, H, to } = how
  const measure = how.ruler(block)
  const region = { blocks: [block] }
  const at = measured(region, how)
  const beside = roomBeside(block, blocks)
  const isMiddle = block.align === 'middle' && beside.isAlone
  const x0 = isMiddle ? Math.min(at.x0, W * block.column.left) : W * block.x0
  const limit = block.isEntry || !beside.isAlone ? Math.min(beside.after, Math.max(block.x1, block.isEntry ? block.x1 : block.column.right)) : Math.max(block.column.right, block.x1)
  const x1 = isMiddle ? Math.max(at.x1, W * block.column.right) : W * limit
  const wide = Math.max(x1 - x0, W * (block.x1 - block.x0))
  const base = at.h * sizeFor(region, how)
  const tokens = tokensOf(partsOf(block.said), { to, measure, hyphens: null })
  const room = roomBelow(block, blocks, H, how.others)
  const pitch = Math.max(at.pitch, 1.16 * at.h)
  const most = block.isEntry || block.isEdge ? 1 : at.count + Math.floor(Math.max(0, room - 0.5 * at.h) / pitch)
  let [lines, size] = [[], base]
  for (const scale of [...SIZES, 0.45, 0.4, 0.35]) {
    size = base * scale
    lines = breakLines(tokens, wide / size, { measure, isLoose: true })
    if (lines.length <= (scale > ANCHORED[0] ? at.count : most)) break
  }
  const step = lines.length > at.count ? Math.max(1.12 * size, Math.min(pitch, (at.last - at.first + room) / Math.max(1, lines.length - 1))) : at.pitch
  let y = at.first + (Math.max(0, at.count - lines.length) * at.pitch) / 2
  const align = isMiddle ? 'middle' : block.align === 'right' ? 'right' : 'left'
  return lines.flatMap((line) => {
    const row = drawn(placeLine({ ...line, indent: 0 }, wide / size, { align, isSet: false }), { block, x: x0, y, wide, size, to })
    y += step
    return row
  })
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

export function setPage(blocks, how) {
  const set = blocks.filter(({ said }) => said?.shares.length)
  const regions = regionsOf(set).map((region) => {
    const [first] = region.blocks
    if (first.isDown && isEast(how.to)) return { made: { lines: setDown(region, how), images: [] } }
    if (how.layout === 'both' && !first.isDown && !first.lines.some(({ left }) => left)) return { region, way: 'both', lay: (most) => setBoth(region, blocks, how, most) }
    const isAnchored = region.kind === 'head' || first.isEntry || first.isEdge || region.blocks.length === 1 && first.lines.length === 1 && first.kind !== 'body'
    return isAnchored ? { made: { lines: setAnchored(first, blocks, how), images: [] } } : { region, way: 'place', lay: (most) => setRegion(region, how, most) }
  })
  const groups = []
  for (const one of regions.filter(({ lay }) => lay)) {
    one.made = one.lay()
    const [{ h, kind }] = one.region.blocks
    const group = groups.find((other) => other.way === one.way && other.kind === kind && Math.abs(h / other.h - 1) < ALIKE)
    if (group) group.all.push(one)
    else groups.push({ way: one.way, kind, h, all: [one] })
  }
  for (const { way, all } of groups.filter(({ all }) => all.length > 1)) {
    const sets = all.map(({ made }) => made)
    const most = way === 'both' ? { k: common(sets, 'k') || Infinity, em: common(sets, 'em') || Infinity } : common(sets, 'scale') || undefined
    for (const one of all) one.made = one.lay(most)
  }
  const [lines, images] = [regions.flatMap(({ made }) => made.lines), regions.flatMap(({ made }) => made.images)]
  const drift = set.find((block) => block.drift)?.drift ?? 0
  if (drift) follow(lines, images, (y) => drift * (y / how.H - 0.5) * how.W)
  return { lines, images, erased: set.flatMap(({ lines: own }) => own) }
}
