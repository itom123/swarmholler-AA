import { contentOf, DROP, filesOf, printsIn, rewrite, SPLIT, spots, strays } from './prints.js'

export const EDITION = 2
const NUMBERS = 'one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty'
const ALONE = 'introduction|conclusions?|prologue|epilogue|foreword|preface|afterword|postscript|interlude|coda|excursus|einleitung|vorwort|nachwort|avant-propos|conclusione|introduzione|introducción'
const PARTS = 'part|chapter|book|section|act|appendix|lecture|essay|volume|teil|kapitel|buch|chapitre|partie|livre|capitolo|parte|libro|capítulo'
export const LABEL = new RegExp(`^(?:(?:(?:${PARTS})\\s+)?(?:\\d{1,3}|[ivxlc]{1,8}|${NUMBERS})|(?:${PARTS})\\s+[a-z]|${ALONE})\\s*[.:–—]?$`, 'i')
const FRONT = 12
const BACK = 4
const LONG = 160
const SHORT_LINE = 90
const ONLY_THE_ROLE = 16
const MOST_TITLE = 700
const MOST_RIGHTS = 7000
const LONGEST_RIGHTS = 1200
const MOST_AT_THE_BACK = 3500
const SHORT_LEAF = 1300
const ONE_PAGE = 3200
const PAGE_LINES = 26
const CREDITS = /^(?:(?:illustration|picture|photo(?:graph)?(?:ic|y)?|image|text|art)\s+)?(?:credits|permissions|acknowledge?ments)\s*:?$/i
const HIDDEN = /\shidden(?=[\s=/>])(?!\s*=\s*["']?(?:false|until-found))/i
const MADE_FOR = /\b(?:e-?book|copy|file)\b (?:is|was|has been) (?:prepared|licen[sc]ed|made|created) (?:for|to|by) (?!your|personal|everyone)/i
const HELPERS = /^(?:translated|edited|selected|compiled|illustrated|with (?:an?|the) |foreword|introduc|afterword|übersetzt|aus dem|herausgegeben|traduit|traduzione|traducción)/i
const HEADS = new Set(['h1', 'h2', 'h3'])
const VERSE = { lines: 4, wide: 90, close: 0.3, apart: 0.7, known: 1.8 }

const tidy = (text) => text.replace(/\s+/g, ' ').trim()

const bodyOf = ({ elements }) => elements.find(({ tag }) => tag === 'body') ?? { at: 0, first: 0 }

function linesOf(file, skip = () => false) {
  const lines = []
  const start = bodyOf(file).at
  let last = null
  file.texts.forEach((text, k) => {
    if (text.at < start || skip(text)) return
    if (last && last.block === text.block) {
      const between = file.source.slice(file.texts[last.k].end, text.at)
      last.words += /<br\b/i.test(between) ? ` ${text.text}` : text.text
      last.k = k
    } else lines.push(last = { block: text.block, words: text.text, k })
  })
  return lines.map(({ words }) => tidy(words)).filter(Boolean)
}

function kindOf(name, file, place, count) {
  const isFront = place < FRONT
  const isBack = place >= count - BACK
  if (!isFront && !isBack) return null
  const body = file.elements.findIndex(({ tag }) => tag === 'body')
  const types = file.elements.slice(Math.max(0, body), body + 4).map(({ type }) => type).join(' ')
  const stem = name.replace(/^.*\//, '').replace(/\.\w+$/, '')
  const lines = linesOf(file, ({ at }) => file.hidden.some(([from, to]) => at >= from && at < to))
  const text = lines.join(' ')
  const others = lines.filter((line) => line.length > LONG && !MADE_FOR.test(line))
  if (text.length < MOST_TITLE && !others.length) {
    if (/\bcover\b/.test(types) || /(?:^|[\W_\d])(?:front|back)?[-_ ]?cover(?:[-_ ]?page)?\d*$/i.test(stem)) return 'cover'
    if (isFront && (/\b(?:half-?title-?page|half-?title|title-?page|fulltitle)\b/.test(types) || /(?:^|[\W_\d])(?:half[-_ ]?title|title[-_ ]?page|title)(?:[-_ ]?page)?\d*$/i.test(stem))) return 'title'
  }
  const isNamed = /\bcopyright-page\b/.test(types) || /(?:^|[\W_\d])(?:copyright|imprint|colophon)/i.test(stem)
  const isSaid = /©|\(c\)|copyright/i.test(text) && /\bISBN\b|all rights reserved|alle rechte vorbehalten|tous droits réservés/i.test(text)
  if (isBack && !isFront && !(isNamed || /\bISBN\b/.test(text) && text.length < MOST_AT_THE_BACK)) return null
  if (text.length < MOST_RIGHTS && lines.every((line) => line.length < LONGEST_RIGHTS) && (isNamed && /©|\(c\)|copyright|ISBN|publish/i.test(text) || isSaid)) return 'rights'
  return null
}

function hiddenIn(file) {
  const found = []
  for (const element of file.elements) {
    if (element.tag === 'a' || element.tag === 'nav' || !HIDDEN.test(file.source.slice(element.at, element.inner))) continue
    for (const { at, end } of file.texts.slice(element.first, element.last)) found.push([at, end])
  }
  return found
}

function splitsIn(file, isGone) {
  const found = []
  for (const element of file.elements) {
    if (!HEADS.has(element.tag)) continue
    const texts = file.texts.slice(element.first, element.last).filter((text) => !isGone(text))
    const isApart = (i) => {
      const [one, two] = [texts[i - 1], texts[i]]
      if (/\s$/.test(one.text) || /^\s/.test(two.text) || /\s<|>\s|<br\b|<\/?(?:div|p)\b/i.test(file.source.slice(one.end, two.at))) return true
      return /\d\W*$/.test(one.text) || /\p{L}{4}\W*$/u.test(one.text) && /^\W*\p{Lu}\p{Ll}/u.test(two.text)
    }
    const k = texts.findIndex((_, i) => i > 0 && isApart(i) && LABEL.test(tidy(texts.slice(0, i).map(({ text }) => text).join(' '))))
    if (k > 0) found.push([texts[k].at, texts[k].at, SPLIT])
  }
  return found
}

function stampsIn(file) {
  const found = []
  for (const { at, end, block, text } of file.texts) {
    const last = found.at(-1)
    if (last?.block === block) Object.assign(last, { end, words: last.words + text })
    else found.push({ at, end, block, words: text })
  }
  return found.filter(({ words }) => words.length < 2 * LONG && MADE_FOR.test(words))
}

function dropsIn(file) {
  const found = []
  let block = null
  for (const text of file.texts.slice(bodyOf(file).first)) {
    if (text.block !== block) found.push([text.at, text.at, DROP])
    block = text.block
  }
  for (const { tag, at, inner } of file.elements) {
    if (tag !== 'img' && tag !== 'image') continue
    const written = file.source.slice(at, inner).replace(/\salt\s*=\s*(?:"[^"]*"|'[^']*')/i, '')
    found.push([at, inner, written.replace(/\s*\/?>$/, (end) => ` alt="${DROP}"${end}`)])
  }
  return found
}

function together(lines) {
  return lines.reduce((text, line, k) => {
    if (!k) return line
    const isShort = [lines[k - 1], line].every(({ length }) => length < SHORT_LINE)
    return `${text}${isShort ? '\n' : '\n\n'}${line}`
  }, '')
}

const emOf = (value) => {
  const size = parseFloat(value)
  if (!size) return 0
  return /px$/.test(value) ? size / 16 : /pt$/.test(value) ? size / 12 : /(?:em|rem)$/.test(value) ? size : 0
}

async function marginsIn(archive) {
  const margins = new Map()
  for (const name of archive.names.filter((one) => /\.css$/i.test(one))) {
    const source = (await archive.text(name) ?? '').replace(/\/\*[\s\S]*?\*\//g, '')
    for (const [, selectors, rules] of source.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      const top = /(?:^|;)\s*margin-top\s*:\s*([^;!]+)/i.exec(rules)?.[1] ?? /(?:^|;)\s*margin\s*:\s*([^\s;!]+)/i.exec(rules)?.[1]
      if (top === undefined) continue
      for (const selector of selectors.split(',')) {
        const found = /^\s*(?:p)?\.([\w-]+)\s*$/.exec(selector)?.[1]
        if (found) margins.set(found, emOf(top.trim()))
      }
    }
  }
  return margins
}

function stanzasIn(file, margins) {
  const lines = file.elements.filter(({ tag }) => tag === 'p').map((element) => ({ element, length: contentOf(file, element).trim().length, top: Math.max(0, ...(element.class ?? '').split(/\s+/).map((name) => margins.get(name) ?? 0)) }))
  const found = []
  let run = []
  const close = () => {
    const isVerse = run.length >= VERSE.lines && run.filter(({ top }) => top < VERSE.close).length > run.length / 2
    if (isVerse) for (const { element, top } of run.slice(1)) if (top >= VERSE.apart && top < VERSE.known && !element.style) found.push([element.inner - 1, element.inner - 1, ' style="margin-top:2em"'])
    run = []
  }
  for (const line of lines) {
    const isNext = !run.length || !/<(?!\/?(?:p|a|span|i|b|em|strong|sup|br|small)\b)/i.test(file.source.slice(run.at(-1).element.end, line.element.at))
    if (!line.length || line.length > VERSE.wide || !isNext) close()
    if (line.length && line.length <= VERSE.wide) run.push(line)
  }
  close()
  return found
}

function subtitleIn(file) {
  const found = file.elements.find(({ type, class: names = '' }) => /\bdoc-subtitle\b|\bsubtitle\b/.test(type) || /(?:^|[\s_-])sub-?t(?:it(?:le)?)?\d*(?:$|[\s_-])/i.test(names))
  const text = found ? tidy(contentOf(file, found)) : ''
  return text.length > 2 && text.length < LONG ? text : ''
}

export async function manuscript(archive, first = 0, edition = EDITION, more = () => []) {
  const book = await filesOf(archive)
  if (!book) return null
  const { files } = book
  const found = await printsIn(archive, book)
  const isNew = edition === EDITION
  const margins = isNew ? await marginsIn(archive) : new Map()
  const names = [...files.keys()]
  const result = { way: found?.way ?? null, labels: found ? found.marks.map(({ label }) => label) : null, changed: new Map(), taken: 0, subtitle: '', others: [], rights: '', credits: [], aside: '' }
  const gone = new Map()
  const swaps = new Map(names.map((name) => [name, []]))
  const skipped = new Map()
  const notices = []
  const rights = []
  names.forEach((name, place) => {
    const file = files.get(name)
    const mine = (marks) => marks.filter((mark) => mark.name === name)
    const cuts = found ? strays(file, mine(isNew ? found.all : found.marks)) : []
    result.taken += cuts.length
    file.hidden = isNew ? hiddenIn(file) : []
    gone.set(name, [...cuts, ...file.hidden])
    skipped.set(name, gone.get(name))
    if (!isNew) return
    const isGone = ({ at, end }) => gone.get(name).some(([from, to]) => at >= from && end <= to)
    const kind = kindOf(name, file, place, names.length)
    if (!kind) {
      const words = linesOf(file).join('\n')
      if (words.length < SHORT_LEAF && /©|\(c\)|\bISBN\b/i.test(words)) result.aside += `${words}\n`
      const stamped = stampsIn(file)
      notices.push(...stamped.map(({ words }) => tidy(words)))
      swaps.get(name).push(...splitsIn(file, isGone), ...stanzasIn(file, margins), ...stamped.map(({ at }) => [at, at, DROP]))
      skipped.set(name, [...gone.get(name), ...stamped.map(({ at, end }) => [at, end])])
      return
    }
    const lines = linesOf(file, isGone)
    if (kind === 'rights') rights.push(...lines)
    if (kind === 'title') {
      result.subtitle ||= subtitleIn(file)
      result.others.push(...lines.flatMap((line, k) => (!HELPERS.test(line) ? [] : line.length > ONLY_THE_ROLE ? [line] : lines[k + 1] ? [`${line} ${lines[k + 1]}`] : [])))
    }
    notices.push(...(kind === 'cover' ? lines.filter((line) => MADE_FOR.test(line)) : []))
    swaps.get(name).push(...dropsIn(file))
    skipped.set(name, file.texts.map(({ at, end }) => [at, end]))
  })
  const start = rights.findIndex((line) => CREDITS.test(line))
  const isLong = rights.join('').length > ONE_PAGE
  if (isLong && start > 0) result.credits = rights.splice(start)
  else if (isLong) result.credits = ['Copyright', ...rights.splice(PAGE_LINES)]
  if (result.credits.length < 2) result.credits = []
  result.rights = together([...rights, ...new Set(notices)])
  const signs = found ? spots(files, found.marks, first, skipped) : new Map(names.map((name) => [name, new Map()]))
  for (const [name, file] of files) swaps.get(name).push(...more(name, file, gone.get(name)))
  for (const [name, file] of files) if (gone.get(name).length || signs.get(name).size || swaps.get(name).length) result.changed.set(name, rewrite(file, signs.get(name), gone.get(name), swaps.get(name)))
  return result
}
