const EAST = new Set(['zh-Hans', 'zh-Hant', 'ja', 'ko'])
const RIGHT_FIRST = new Set(['ar', 'he', 'fa'])
const NO_SPACES = new Set(['th'])
const WIDE = /[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/
const HANGUL = /[\uac00-\ud7af]/
const NOTE_CLOSER = -0.42
const NOTES = '⁰¹²³⁴⁵⁶⁷⁸⁹'
export const CLOSE = NOTES + '，。、；：！？）》」』】〉”’…—·,.;:!?)]}»›％%ー々〻ゝゞぁぃぅぇぉっゃゅょァィゥェォッャュョヶๆฯ'
export const OPEN = '（《「『【〈“‘([{«‹'
const HALF_CLOSE = '，。、；：）》」』】〉”’'
const HALF_OPEN = '（《「『【〈“‘'
const QUOTED = '“”‘’…—'
const DASH = '——'
const LATIN = /[\p{Script=Latin}\p{N}]/u
const SPACE = { w: 0.25, more: 0.17, less: 0.075 }
const TIED = { w: 0.19, more: 0.02, less: 0.04 }
const TRACK = { w: 0, more: 0.09, less: 0.012 }
const JOINED = { w: 0, more: 0.006, less: 0 }
const WITHOUT_SPACES = { w: 0, more: 0.012, less: 0 }
const BESIDE_LATIN = { w: 0.2, more: 0.1, less: 0.08 }
const LOOSEST = 4
export const WIDEST = 3 * LOOSEST
const LEAST_LAST = { wide: 2.4, narrow: 1.9 }
const FULL = { wide: 0.75, narrow: 1.9 }
const HANG_END = { '.': 0.7, ',': 0.7, '-': 0.5, '–': 0.3, '—': 0.2, '”': 0.55, '’': 0.55, '"': 0.55, "'": 0.55, '»': 0.3, ';': 0.35, ':': 0.35, '!': 0.2, '?': 0.12, ')': 0.15 }
const HANG_START = { '“': 0.6, '‘': 0.6, '"': 0.6, "'": 0.6, '«': 0.3, '(': 0.15, '[': 0.12 }
const HYPHEN_OUT = 0.5
const BIND = { word: 1, light: [2.2, 1.7, 1.2], follows: 2.2, first: 3, title: 120, number: 30, count: 5, single: 12, sign: 20, name: 0.6 }
const LIGHT = {
  en: 'a an the my his her its no your our their this / of to in on at by for from with / and or but nor as if is it he she we so i you they am are was were',
  fr: 'le la les un une de du des ce sa son ses cet cette ces mon ma mes ton ta tes notre nos votre vos leur leurs / au aux en par sur pour dans à avec sans sous chez vers entre / et ou où ne se si que qui il elle on y mais ni je tu nous vous ils elles est sont',
  es: 'el la los las un una su sus unos unas mi mis tu tus / de del al a en con por para sin sobre entre desde hasta / y e o u ni se que si no lo le pero es son',
  de: 'der die das den dem des ein eine einen einem einer eines mein meine dein deine sein seine ihr ihre unser unsere / zu in im am an auf von vom um aus bei beim mit nach zum zur für über unter vor durch gegen ohne / und oder er es sie ich wie als so aber wenn dass ist sind nicht du wir',
  it: 'il lo la i gli le un una uno / di da in a con per su al del della dei degli delle alla ai alle nel nella dal dalla sul sulla tra fra / e o ed che si non ma se è sono', pt: 'o a os as um uma / de do da dos das em no na por com ao à nos nas para sem / e ou que se não mas é são',
  nl: 'de het een mijn jouw haar ons onze / van in te op om aan bij met naar uit voor over onder door tot / en er ik hij dat die zo of maar niet is zijn',
  sv: 'en ett den det de min mitt mina din ditt dina sin sitt sina vår vårt våra / i på av om till från med för vid hos mot utan över under efter mellan genom / och att som eller men är inte jag du han hon vi ni',
  da: 'en et den det de min mit mine din dit dine sin sit sine vores / i på af om til fra med for ved hos mod uden over under efter mellem gennem / og at som eller men er ikke jeg du han hun vi',
  nb: 'en et den det de ei min mitt mine din ditt dine sin sitt sine vår vårt våre / i på av om til fra med for ved hos mot uten over under etter mellom gjennom / og at som eller men er ikke jeg du han hun vi', pl: 'i w z o u a / na do od za po we ze pod nad przed przez przy dla bez między / że nie się oraz ale lub albo jest są jak czy',
  cs: 'a i k s v z o u / na do od za po ke ku ve ze pod nad před při pro bez mezi přes / se si že ne ale nebo je jsou jak když', ru: 'в к с о у и а я / на по из за от до во ко со для без под над при про об обо через между перед / не но же бы то он или что ни как это',
  uk: 'в у з о і а й я / на по із за від до зі для без під над при про через між перед / к не та же би то але або що ні як це', hu: 'a az egy /  / és vagy de hogy nem', ro: 'un o niște al a ai ale / de la în din pe cu pentru prin spre fără sub peste între / și sau dar că nu se este sunt să', fi: ' /  / ja tai mutta että ei on',
  el: 'ο η το οι τα τον την τη του της των τους τις ένας μια μία ένα / σε στο στη στην στον στους στις στα από με για προς χωρίς κατά μετά / και ή αλλά που ότι να θα δεν μην είναι', tr: 'bir bu şu /  / ve veya ama', vi: 'các những một mỗi / của ở tại với cho từ trong trên dưới / và hoặc nhưng là không',
  id: 'para sebuah seorang / di ke dari pada untuk dengan oleh tanpa dalam / dan atau tetapi yang tidak adalah', he: ' / של על אל עם את בין לפני אחרי בלי / או אבל כי לא גם הוא היא', ar: ' / في من إلى على عن مع بين بعد قبل تحت فوق / أو لا لم لن ما هو هي أن', fa: ' / به از در با برای تا بر / و یا اما که این آن', hi: ' /  / और या कि लेकिन',
}
const FOLLOWS = {
  hi: 'में से को का की के ने पर तक भी ही तो', fa: 'را', tr: 'de da mi mı mu mü', hu: 'is',
  ko: '수 수가 수는 수도 수밖에 것 것이 것은 것을 것도 것으로 것이다 것이었다 때 때는 때면 때마다 때문에 때문이다 뿐 뿐이다 만큼 대로 채 채로 듯 듯이 적이 줄',
}
const SINGLES = new Set(['pl', 'cs', 'ru', 'uk'])
const TITLE = /^(?:[“"‘'«(]*)(?:mr|mrs|ms|dr|prof|st|ste|mme|mlle|m|mm|sr|sra|srta|dña|d|frl|hr|fr|no|nr|n|vol|pp?|s|fig|ch|cf|ca|г|св|им|стр?)\.?$/iu
const ITEM = /^(?:\d{1,3}[.)]|\p{L}\)|\((?:\d{1,3}|\p{L})\))$/u
const NAME = /^\p{Lu}[\p{Ll}’'-]+(?:\p{Lu}\p{Ll}+)?$/u
const LEANS = /[不没沒很最更每第这這那]$/
const TRAILS = /^[的了地得着著们們吗嗎呢吧]/
const INITIAL = /^[“"‘'«(]*\p{Lu}\.$/u
const HYPHENED = { cost: 700, name: 520, stacked: 900, tower: 20_000 }
const IN_WORD = { cost: 460, alone: 420 }
const CONTRAST = { from: 0.8, cost: 170 }
const RAG = { goal: 0.055, bow: 11_000, base: 90, alike: 0.012, block: 45, step: 0.17, leap: 2600, stair: 330, hyphen: 1500, last: [0.2, 0.9] }
const KEPT = { set: 2, rag: 5 }
const LOST = 1e7
const EMPTY = 4e5
const BEYOND = 3

export const isEast = (to) => EAST.has(to)
export const isRightFirst = (to) => RIGHT_FIRST.has(to)

const glue = (kind, extra) => ({ glue: true, ...kind, ...extra })
const strengthsOf = (words) => new Map(words.split(' / ').flatMap((part, k) => part.split(' ').filter(Boolean).map((word) => [word, BIND.light[k]])))
const lights = new Map(Object.entries(LIGHT).map(([to, words]) => [to, strengthsOf(words)]))
const followers = new Map(Object.entries(FOLLOWS).map(([to, words]) => [to, new Set(words.split(' '))]))
const segmenters = new Map()
export function tied(text, to = '') {
  const light = lights.get(to.split('-')[0])
  if (!light) return text
  const isLight = (word) => light.has(word.toLowerCase())
  return text.replace(/(?<![^\s“„«(])(\p{L}{1,3}) (?=([\p{L}\p{N}]+))/gu, (whole, word, next) => (isLight(word) && !isLight(next) ? `${word}\u00a0` : whole))
}

function wordsBy(to) {
  if (typeof Intl.Segmenter !== 'function') return null
  if (!segmenters.has(to)) segmenters.set(to, new Intl.Segmenter(to, { granularity: 'word' }))
  return segmenters.get(to)
}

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

function cutsOf(text, hyphens, isKorean) {
  const cuts = []
  for (const { 0: part, index } of text.matchAll(/[^-–—/]+[-–—/]*/gu)) {
    const [head] = /^[^\p{L}]*/u.exec(part)
    const word = part.slice(head.length).replace(/[^\p{L}]+$/u, '')
    const isName = /^\p{Lu}\p{Ll}/u.test(word)
    if (isKorean) for (let at = 1; at < word.length; at += 1) cuts.push({ at: index + head.length + at, isSoft: false, cost: IN_WORD.cost + (at === 1 || at === word.length - 1 ? IN_WORD.alone : 0) })
    else if (hyphens && word.length > 4) for (const at of hyphens.points(word)) cuts.push({ at: index + head.length + at, isSoft: true, cost: HYPHENED.cost + (isName ? HYPHENED.name : 0) })
    const end = index + part.length
    if (end < text.length && /\p{L}[-–—/]+$/u.test(part) && /^\p{L}{2}/u.test(text.slice(end))) cuts.push({ at: end, isSoft: false, cost: 40 })
  }
  return cuts.sort((one, other) => one.at - other.at)
}

function bindOf(before, next, { to: whole, isFirst }) {
  const to = whole.split('-')[0]
  const strengths = lights.get(to)
  const word = before.replace(/^[“"‘'«([]+/u, '')
  const after = next.replace(/\p{P}+$/u, '')
  if (TITLE.test(before) || INITIAL.test(before)) return BIND.title
  if (/^[-–—]$/.test(next)) return /[.…][”’»")]*$/.test(before) ? 0 : BIND.sign
  if (ITEM.test(before)) return BIND.sign
  if (/\d$/.test(before) && !strengths?.has(after)) {
    if (/^[\p{L}%°]{1,3}(?!\p{L})/u.test(next)) return BIND.number
    if (/^\p{P}*\d{1,3}(?:[.,]\d+)?$/u.test(before) && /^\p{L}/u.test(next)) return BIND.count
  }
  if (SINGLES.has(to) && /^\p{L}$/u.test(word)) return BIND.single
  if (isFirst && word.length < 4 && /\p{L}$/u.test(word)) return BIND.first
  if (followers.get(to)?.has(after) && !/\p{P}$/u.test(before)) return BIND.follows
  if (!isFirst && to !== 'de' && NAME.test(word) && NAME.test(after)) return BIND.name
  return strengths?.get(word.toLowerCase()) ?? 0
}

const hangs = (text, by, measure) => {
  const isEnd = by === HANG_END
  const [edge, next] = isEnd ? [text.at(-1), text.at(-2)] : [text[0], text[1]]
  if (!(edge in by) || text.length < 2) return 0
  return by[edge] * measure(edge) + (next in by && '”’"\'»“‘«'.includes(edge) ? 0.6 * by[next] * measure(next) : 0)
}

export function tokensOf(parts, { to, measure, hyphens = null, isJoined = true, isHung = true, isCut = true }) {
  const tokens = []
  const segmenter = NO_SPACES.has(to) ? wordsBy(to) : null
  const sense = isEast(to) && to !== 'ko' ? wordsBy(to) : null
  let last = null
  let isFirst = true
  const add = ({ text, isWide, isInner }, k) => {
    const closer = to === 'ko' && last ? (isWide && HALF_OPEN.includes(text) ? 0.5 : 0) + (last.isWide && HALF_CLOSE.includes(last.text) ? 0.5 : 0) : 0
    const before = tokens.at(-1)
    if (closer && before.glue) tokens[tokens.length - 1] = { ...before, w: before.w - closer }
    else if (last && !before.glue && to === 'ko' && last.isWide !== isWide) tokens.push(glue(JOINED, { w: -closer, canBreak: false, bind: 0 }))
    else if (last && !before.glue) {
      const wideBefore = last.isWide
      const isNote = NOTES.includes(isWide ? last.text.at(-1) : text[0])
      const squeeze = wideBefore && isWide ? besideEachOther(last.text, text) : wideBefore && isNote && HALF_CLOSE.includes(last.text) ? NOTE_CLOSER : 0
      const canBreak = !(isWide && CLOSE.includes(text[0])) && !(CLOSE.includes(text[0]) && !isWide) && !OPEN.includes(last.text.at(-1))
      const kind = wideBefore !== isWide && !isNote && /[\p{L}\p{N}.%)]/u.test(isWide ? last.text.at(-1) : text[0]) && /[\p{L}《「『（]/u.test(isWide ? text : last.text) ? BESIDE_LATIN : wideBefore || isWide ? TRACK : segmenter ? WITHOUT_SPACES : JOINED
      tokens.push(glue(kind, { w: kind.w + squeeze, canBreak, isFixed: !wideBefore && !isWide, bind: isWide && /\d$/.test(last.text) && /\p{L}/u.test(text) ? BIND.number : isInner || to.startsWith('zh') && (TRAILS.test(text) || LEANS.test(last.text) && /\p{L}/u.test(text)) ? BIND.word : 0 }))
    }
    const cuts = isWide ? [] : cutsOf(text, hyphens, to === 'ko' && isCut && HANGUL.test(text))
    const isPlain = isHung && !isWide && !isRightFirst(to)
    const box = {
      text, k, w: text === DASH ? 2 : measure(text, isWide), isWide, cuts,
      tail: isWide ? (HALF_CLOSE.includes(text) ? 0.5 : 0) : isPlain ? hangs(text, HANG_END, measure) : 0,
      head: isWide ? (HALF_OPEN.includes(text) ? 0.5 : 0) : isPlain ? hangs(text, HANG_START, measure) : 0,
    }
    tokens.push(box)
    last = box
  }
  parts.forEach(({ text, k, isBreak }, at) => {
    if (isBreak && at) {
      tokens.push({ isEnd: true })
      last = null
      isFirst = true
    }
    const plain = text.replace(/\s+/g, ' ').replace(/(?<=\p{L})'(?=\p{L}|\s|$)/gu, '’').trim()
    const words = sense ? plain.replace(/([\u2e80-\u9fff\uff00-\uff60]) (?=[\p{L}\p{N}\u2e80-\u9fff\uff00-\uff60])|([\p{L}\p{N}]) (?=[\u2e80-\u9fff\uff00-\uff60])/gu, '$1$2') : plain
    if (last && !tokens.at(-1).glue && !(sense && (WIDE.test(last.text) || WIDE.test(words[0] ?? '')))) tokens.push(glue(SPACE, { canBreak: true, bind: 0 }))
    words.split(' ').forEach((word, n) => {
      if (n && last) {
        const isTied = /^[»:;!?]/.test(word) || /«$/.test(last.text)
        if (!tokens.at(-1).glue) tokens.push(glue(isTied ? TIED : SPACE, { canBreak: !isTied, bind: bindOf(last.text, word, { to, isFirst }) }))
        isFirst = /[.!?…:]["”’»)]*$/u.test(last.text) && !TITLE.test(last.text)
      }
      if (segmenter) for (const { segment } of segmenter.segment(word)) add({ text: segment, isWide: false }, k)
      else {
        const inner = sense && WIDE.test(word) ? innerPlaces(word, sense) : null
        let place = 0
        for (const bit of bitsOf(word, to.startsWith('zh'), isJoined)) {
          add({ ...bit, isInner: !!inner?.has(place) }, k)
          place += bit.text.length
        }
      }
    })
  })
  while (tokens.at(-1)?.glue) tokens.pop()
  return tokens
}

function innerPlaces(word, segmenter) {
  const inner = new Set()
  for (const { index, segment } of segmenter.segment(word)) for (let k = 1; k < segment.length; k += 1) inner.add(index + k)
  return inner
}

function withHyphens(tokens, measure) {
  const found = []
  for (const token of tokens) {
    if (!token.cuts?.length) { found.push(token); continue }
    let from = 0
    for (const { at, isSoft, cost = 0 } of token.cuts) {
      const text = token.text.slice(from, at)
      const wide = isSoft ? measure('-') : 0
      found.push({ ...token, text, w: measure(text), cuts: [], head: from ? 0 : token.head, tail: isSoft ? 0 : hangsAfter(text, measure) }, { glue: true, w: 0, more: 0, less: 0, canBreak: true, isJoint: true, hyphen: wide, out: HYPHEN_OUT * wide, cost })
      from = at
    }
    const text = token.text.slice(from)
    found.push({ ...token, text, w: measure(text), cuts: [], head: 0 })
  }
  return found
}

const hangsAfter = (text, measure) => (/[-–—]$/.test(text) ? hangs(text, HANG_END, measure) : 0)

const edgeCost = (share) => RAG.base + RAG.bow * (1 - share - RAG.goal) ** 2

function shapeCost(share, spot, isLast) {
  if (isLast) return share < RAG.last[0] && spot.at ? 3200 * (RAG.last[0] - share) / RAG.last[0] : share > RAG.last[1] ? 60 : 0
  if (spot.share === undefined) return 0
  let cost = 0
  const step = share - spot.share
  if (Math.abs(step) < RAG.alike) cost += RAG.block
  if (Math.abs(step) > RAG.step) cost += RAG.leap * (Math.abs(step) - RAG.step)
  if (spot.step && Math.sign(step) === Math.sign(spot.step) && Math.abs(step) > RAG.alike) cost += RAG.stair * (spot.stairs + 1)
  return cost
}

export function breakPart(tokens, wide, indent, { hang = 0, isFull = false, isLoose = false, isRag = false, goal = 0, bind = isRag ? 330 : 70 } = {}) {
  const boxes = tokens.length
  const sums = { w: [0], more: [0], less: [0] }
  for (const { w = 0, more = 0, less = 0 } of tokens) {
    sums.w.push(sums.w.at(-1) + w)
    sums.more.push(sums.more.at(-1) + more)
    sums.less.push(sums.less.at(-1) + less)
  }
  const most = isRag ? KEPT.rag : KEPT.set
  const spots = [[{ at: 0, cost: 0, from: null, hyphens: 0, stairs: 0 }]]
  const ends = []
  for (let k = 0; k < boxes; k += 1) if (tokens[k].glue && tokens[k].canBreak) ends.push(k)
  ends.push(boxes)
  let first = 0
  for (const end of ends) {
    const isLast = end === boxes
    const stop = tokens[end]
    const found = []
    while (first < spots.length - 1 && sums.w[end] - sums.w[spots[first][0].at] - (sums.less[end] - sums.less[spots[first][0].at]) > wide + BEYOND) first += 1
    for (let s = first; s < spots.length; s += 1) {
      const [{ at }] = spots[s]
      const inset = at === 0 ? indent : hang
      const room = goal || wide - inset
      const last = tokens[end - 1]
      const natural = sums.w[end] - sums.w[at] + (isLast ? 0 : (stop.hyphen ?? 0) - (stop.out ?? 0)) - (last?.tail ?? 0) - (tokens[at]?.head ?? 0)
      const less = isRag ? 0 : sums.less[end] - sums.less[at]
      const slack = wide - inset - natural
      const isOver = slack < -less - 1e-6
      if (isOver && (found.length || s < spots.length - 1)) continue
      const more = sums.more[end] - sums.more[at]
      const ratio = isRag ? 0 : isLast && !isFull ? Math.min(0, slack >= 0 ? 0 : less > 0 ? slack / less : -1) : slack >= 0 ? (more > 0 ? slack / more : slack > 0.02 ? WIDEST : 0) : less > 0 ? slack / less : -1
      const own = (isOver ? LOST : 0) + (isLast ? 0 : (stop.cost ?? 0) + (stop.bind ?? 0) * bind + (isRag && stop.hyphen ? RAG.hyphen : 0))
      let least = own
      if (!isRag) {
        least += (10 + 100 * Math.min(WIDEST, Math.abs(ratio)) ** 3) ** (isLoose ? 1 : 1.2)
        if (ratio >= WIDEST) least += EMPTY * (slack / room)
      } else if (goal) least += (isLast ? 0.6 : 1) * 9000 * ((natural - goal) / wide) ** 2
      else if (!isLast) least += edgeCost(natural / room)
      for (const spot of spots[s]) {
        const worst = found.length < most ? Infinity : found[most - 1].cost
        if (spot.cost + least >= worst) break
        let cost = least
        if (isRag) cost += goal ? 0 : shapeCost(natural / room, spot, isLast)
        else {
          if (isLast && !isFull && spot.at && natural < (last?.isWide ? LEAST_LAST.wide : LEAST_LAST.narrow)) cost += 4000
          if (!isLoose && spot.ratio !== undefined && !isLast) cost += CONTRAST.cost * Math.max(0, Math.abs(ratio - spot.ratio) - CONTRAST.from) ** 2
        }
        if (stop?.hyphen && spot.hyphens) cost += spot.hyphens > 1 ? HYPHENED.tower : HYPHENED.stacked * (isRag ? 4 : 1)
        if (isLast && spot.hyphens) cost += HYPHENED.stacked / 2
        const whole = spot.cost + cost
        if (whole >= worst) continue
        const share = natural / room
        const step = spot.share === undefined ? 0 : share - spot.share
        let place = found.length
        while (place && found[place - 1].cost > whole) place -= 1
        found.splice(place, 0, {
          at: end + (isLast ? 0 : 1), end, cost: whole, from: spot, ratio, isLast, natural, share, step,
          stairs: spot.step && Math.sign(step) === Math.sign(spot.step) ? spot.stairs + 1 : 0, hyphens: stop?.hyphen ? spot.hyphens + 1 : 0,
        })
        if (found.length > most) found.pop()
      }
    }
    if (!found.length) continue
    spots.push(found)
  }
  const lines = []
  for (let spot = spots.at(-1)[0]; spot?.from; spot = spot.from) lines.unshift({ from: spot.from.at, to: spot.end, ratio: spot.ratio, hasHyphen: !!tokens[spot.end]?.hyphen, isLast: spot.isLast, natural: spot.natural, indent: spot.from.at === 0 ? indent : hang })
  return lines
}

export function breakLines(tokens, wide, { indent = 0, hang = 0, isFull = false, measure, isLoose = false, isRag = false, isBalanced = false }) {
  const parts = [[]]
  for (const token of tokens) token.isEnd ? parts.push([]) : parts.at(-1).push(token)
  return parts.filter((part) => part.length).flatMap((part, k, all) => {
    const split = withHyphens(part, measure)
    const own = k ? 0 : indent
    const how = { isLoose, isRag, hang }
    const full = !isRag && isFull && k === all.length - 1 ? breakPart(split, wide, own, { ...how, isFull: true }) : null
    const isGood = full && Math.max(...full.map(({ ratio }) => ratio)) < (split[0].isWide ? FULL.wide : FULL.narrow)
    const lines = isGood ? full.map((line) => ({ ...line, isEven: true })) : isBalanced ? balanced(split, wide, own) : breakPart(split, wide, own, how)
    return lines.map((line) => ({ ...line, tokens: split.slice(line.from, line.to) }))
  })
}

function balanced(tokens, wide, indent) {
  const plain = breakPart(tokens, wide, indent, { isRag: true, bind: 700 })
  if (plain.length < 2) return plain
  const goal = (plain.reduce((sum, { natural }) => sum + natural, 0) + indent) / plain.length
  const even = breakPart(tokens, wide, indent, { isRag: true, goal, bind: 260 })
  return even.length === plain.length ? even : plain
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
