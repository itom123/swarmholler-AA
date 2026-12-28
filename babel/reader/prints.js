const FIRST = 0x100000
const MOST = 0x4000
const GONE = '\u{10fffd}'
const FEWEST = 8
const LETTERS = 12
const NEAR = 60
const WORDS = [20, 1500]
const RISING = 0.9
const BY_ONE = 0.75
const FALL = -3
const FALLS = 0.02
const COVERED = 0.8
const LISTED = 0.4
const AGREED = 0.5
const HEADS = ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']
const NOT_IN = new Set(['figure', 'figcaption', 'svg', 'math', 'head', 'script', 'style', 'title'])
const BLOCKS = new Set(['p', 'div', 'section', 'article', 'aside', 'body', 'blockquote', 'li', 'ul', 'ol', 'dl', 'dt', 'dd', 'pre', 'td', 'th', 'tr', 'header', 'footer', 'main', 'table', ...HEADS, ...NOT_IN])
const VOID = new Set(['br', 'hr', 'img', 'wbr', 'image', 'link', 'meta', 'col', 'input'])
const RAW = new Set(['script', 'style'])
const TOKEN = /<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<[!?][^>]*>|<(\/?)([a-zA-Z][\w:.-]*)((?:"[^"]*"|'[^']*'|[^'">])*?)(\/?)>/g
const ATTRIBUTE = /([\w:.-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g
const ROMAN = /^(?=[ivxlc])(?:c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$/i
const LABEL = /^(?:\d{1,4}|[ivxlc]{1,9})$/i
const SAID = /^[\s[({|–—-]*(?:(?:page|pages|pg|pag|seite|página|pagina|p)\b\.?[\s\u00a0]*)?(\d{1,4}|[ivxlc]{1,9})[\s\])}|.–—-]*$/i
const NAMED = /^((?:.*[-_.])?(?:page|pg|pagebreak|page-?break|pagenum|print-?page|pagebreak-[a-z]+)[-_.]?|(?:p|pb|pag|folio|seite)[-_.]?)(\d{1,4}|[ivxlc]{1,9})$/i
const VAGUE = /^(?:p|pb|pag|folio|seite)[-_.]?$/i
const COUNTED = /^0\d{3}$/
const CLASS = /(?:^|\s)(?:page-?break|pagebreak|page-?num(?:ber)?|page-?no|pgnum|page-?marker|print-?page|epub-?page|x-ebookmaker-pageno)(?:\s|$)/i
export const OPENING = /^\s*(?:[([]?(?:\d{1,3}|[a-z]|[ivxlc]{1,6})[.)\]]+\s+|\p{Lu}[\p{Lu}\p{M}.'’ -]{0,30}[:.]\s+|\p{Lu}{2,12}\s+(?=\p{Lu}))(?=\S)/u
export const ALOUD = /^(?=.*\p{Lu})[^\p{Ll}]{2,40}$/u
const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0', ndash: '–', mdash: '—' }

const VALUES = { i: 1, v: 5, x: 10, l: 50, c: 100 }
const bare = (text) => text.replace(/&(#x[\da-f]+|#\d+|\w+);/gi, (whole, name) => {
  if (name[0] !== '#') return ENTITIES[name] ?? whole
  const code = /^#x/i.test(name) ? parseInt(name.slice(2), 16) : Number(name.slice(1))
  return code > 0 && code < 0x110000 ? String.fromCodePoint(code) : ''
})
const median = (list) => [...list].sort((a, b) => a - b)[list.length >> 1] ?? 0

function decode(text) {
  try { return decodeURIComponent(text) } catch { return text }
}

export function resolve(base, address) {
  const [path, id = ''] = bare(address).split('#')
  if (!path) return [base, decode(id)]
  const parts = []
  for (const part of (base.replace(/[^/]*$/, '') + decode(path)).split('/')) {
    if (part === '..') parts.pop()
    else if (part && part !== '.') parts.push(part)
  }
  return [parts.join('/'), decode(id)]
}

export function attributesOf(source) {
  const found = {}
  for (const [, name, one, two] of source.matchAll(ATTRIBUTE)) found[name.toLowerCase()] ??= bare(one ?? two ?? '')
  return found
}

function* tagsOf(source) {
  let raw = null
  TOKEN.lastIndex = 0
  for (const found of source.matchAll(TOKEN)) {
    const [whole, close, name, attributes, empty] = found
    if (!name) continue
    const tag = name.toLowerCase().replace(/^\w+:/, '')
    if (raw && !(close && tag === raw)) continue
    raw = !close && !empty && RAW.has(tag) ? tag : null
    yield { tag, at: found.index, end: found.index + whole.length, isEnd: !!close, isEmpty: !!empty || VOID.has(tag), attributes }
  }
}

export function valueOf(label) {
  if (/^\d+$/.test(label)) return { value: Number(label), roman: false }
  if (!ROMAN.test(label)) return null
  const digits = [...label.toLowerCase()].map((letter) => VALUES[letter])
  return { value: digits.reduce((sum, digit, k) => sum + (digit < (digits[k + 1] ?? 0) ? -digit : digit), 0), roman: true }
}

const labelIn = (text) => {
  const label = SAID.exec(bare(text ?? '').trim())?.[1]
  return label && valueOf(label) ? label : null
}

function read(source) {
  const elements = []
  const texts = []
  const open = []
  let block = { letters: 0 }
  let at = 0
  const say = (end) => {
    const text = source.slice(at, end)
    if (!text.trim()) return
    const words = bare(text)
    const letters = words.match(/[\p{L}\p{N}]/gu)?.length ?? 0
    block.letters += letters
    texts.push({ at, end, block, text: words, isBad: open.some(({ tag, isNote }) => NOT_IN.has(tag) || isNote) })
  }
  for (const token of tagsOf(source)) {
    say(token.at)
    at = token.end
    const { tag, isEnd, isEmpty } = token
    if (BLOCKS.has(tag)) block = { letters: 0, isHead: !isEnd && HEADS.includes(tag) }
    if (isEnd) {
      const k = open.findLastIndex((element) => element.tag === tag)
      if (k < 0) continue
      for (const element of open.splice(k)) Object.assign(element, { inner: element.end, close: token.at, end: token.end, last: texts.length })
      continue
    }
    const attributes = attributesOf(token.attributes)
    const type = `${attributes['epub:type'] ?? ''} ${attributes.role ?? ''}`
    const element = { ...token, ...attributes, attributes, tag, type, first: texts.length, inner: token.end, close: token.end, last: texts.length, isNote: /\b(?:footnotes?|endnotes?|rearnotes?|doc-footnote|doc-endnotes?)\b/.test(type) }
    elements.push(element)
    if (!isEmpty) open.push(element)
  }
  say(source.length)
  return { source, elements, texts }
}

const contentOf = (file, element) => file.texts.slice(element.first, element.last).map(({ text }) => text).join('')

function listIn(name, source) {
  const found = []
  if (/\.ncx$/i.test(name)) {
    for (const [, inner] of source.matchAll(/<(?:\w+:)?pageTarget\b[^>]*>([\s\S]*?)<\/(?:\w+:)?pageTarget>/gi)) {
      const text = /<(?:\w+:)?text\b[^>]*>([\s\S]*?)<\/(?:\w+:)?text>/i.exec(inner)?.[1]
      const to = /<(?:\w+:)?content\b([^>]*)>/i.exec(inner)?.[1]
      if (to) found.push({ to: attributesOf(to).src ?? '', label: labelIn(text) })
    }
    return found
  }
  if (/<page-map\b/i.test(source)) {
    for (const [, inner] of source.matchAll(/<page\b([^>]*)>/gi)) {
      const { name: label, href } = attributesOf(inner)
      if (href) found.push({ to: href, label: labelIn(label) })
    }
    return found
  }
  for (const [, head, inner] of source.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/gi)) {
    if (!/\b(?:page-list|doc-pagelist)\b/i.test(head)) continue
    for (const [, link, text] of inner.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) found.push({ to: attributesOf(link).href ?? '', label: labelIn(text.replace(/<[^>]*>/g, '')) })
  }
  return found
}

async function outlineOf(archive) {
  const box = await archive.text('META-INF/container.xml')
  const root = [...tagsOf(box ?? '')].find(({ tag }) => tag === 'rootfile')
  const name = root ? decode(attributesOf(root.attributes)['full-path'] ?? '') : archive.names.find((one) => /\.opf$/i.test(one))
  const source = name && await archive.text(name)
  if (!source) return null
  const items = new Map()
  const order = []
  let ncx = null
  for (const { tag, isEnd, attributes } of tagsOf(source)) {
    if (isEnd) continue
    const about = attributesOf(attributes)
    if (tag === 'item' && about.href) items.set(about.id, { name: resolve(name, about.href)[0], type: about['media-type'] ?? '', isNav: /\bnav\b/.test(about.properties ?? '') })
    if (tag === 'spine') ncx = about.toc
    if (tag === 'itemref') order.push(about.idref)
  }
  const all = [...items.values()]
  const lists = [...all.filter(({ isNav }) => isNav), items.get(ncx), ...all.filter(({ type }) => /ncx|page-map/i.test(type))].filter(Boolean)
  return { lists: [...new Set(lists.map((item) => item.name))], spine: order.map((id) => items.get(id)).filter((item) => item && /html|xml/i.test(item.type)).map((item) => item.name) }
}

const isWithin = ([low, high], value) => value >= low && value <= high
const shareOf = (list, test) => list.filter(test).length / Math.max(1, list.length)

function mostCommon(list) {
  const times = new Map()
  for (const one of list) times.set(one, (times.get(one) ?? 0) + 1)
  return [...times].sort((a, b) => b[1] - a[1])[0] ?? [0, 0]
}

export function isNumbering(marks, { isDeclared = false, isVague = false, links = [] } = {}) {
  const pages = marks.filter(({ number }) => !number.roman)
  if (pages.length < FEWEST || marks.length > MOST || pages.some(({ number }) => !number.value)) return false
  const values = pages.map(({ number }) => number.value)
  const steps = values.slice(1).map((value, k) => value - values[k])
  const room = Math.max(...values) - Math.min(...values) + 1
  if (shareOf(steps, (step) => step > 0) < RISING || new Set(values).size < (isDeclared ? LISTED : COVERED) * room) return false
  const [apart, times] = mostCommon(links)
  const isTold = times >= FEWEST && times >= AGREED * links.length
  if (isTold && apart) return false
  if (isDeclared) return true
  if (shareOf(steps, (step) => step < FALL) > FALLS) return false
  const words = median(pages.slice(1).map((mark, k) => mark.words - pages[k].words))
  if (!isWithin(WORDS, words) || shareOf(steps, (step) => step === 1) < BY_ONE) return false
  if (isTold) return true
  if (pages.some(({ label }) => COUNTED.test(label))) return false
  return !isVague || pages.length < marks.length || new Set(values).size < room
}

const nameOf = ({ id, attributes }) => id ?? attributes.name ?? ''
const kindOf = (element) => NAMED.exec(nameOf(element))?.[1].toLowerCase().replace(/\d+/g, '#')
const neat = (label) => label.replace(/^0+(?=\d)/, '')

function markOf(name, file, element, label) {
  const content = contentOf(file, element)
  const own = labelIn(content)
  const isMark = !content.trim() || !!own
  const said = label ?? labelIn(element.title) ?? labelIn(element['aria-label']) ?? own ?? NAMED.exec(nameOf(element))?.[2]
  const number = said && LABEL.test(said) ? valueOf(said) : null
  return number && { name, element, label: said, number, isMark, isShown: isMark && !!own }
}

function place(marks, files) {
  let words = 0
  const before = new Map()
  for (const [name, file] of files) {
    before.set(name, file.texts.map(({ text }) => { const now = words; words += text.split(/\s+/).filter(Boolean).length; return now }))
    before.get(name).push(words)
  }
  for (const mark of marks) {
    const { element, name } = mark
    const { texts, source } = files.get(name)
    mark.words = before.get(name)[element.first]
    const [was, next] = [texts[element.first - 1], texts[mark.isMark ? element.last : element.first]]
    mark.isInside = !!was && !!next && was.block === next.block && !/<\/?(?:p|div|li|h\d)\b/i.test(source.slice(was.end, element.at))
  }
}

function inOrder(marks, files) {
  const names = [...files.keys()]
  const kept = new Map()
  for (const mark of marks.filter(Boolean).sort((a, b) => names.indexOf(a.name) - names.indexOf(b.name) || a.element.at - b.element.at)) {
    const last = [...kept.values()].at(-1)
    if (last?.label.toLowerCase() === mark.label.toLowerCase()) continue
    kept.set(mark.element, mark)
  }
  const list = [...kept.values()]
  place(list, files)
  return list
}

function longestRise(marks) {
  const best = marks.map(() => 1)
  const back = marks.map(() => -1)
  marks.forEach(({ number }, k) => {
    for (let i = 0; i < k; i += 1) if (marks[i].number.value < number.value && best[i] >= best[k]) [best[k], back[k]] = [best[i] + 1, i]
  })
  const kept = new Set()
  for (let k = best.indexOf(Math.max(...best)); k >= 0; k = back[k]) kept.add(marks[k])
  return kept
}

function inPlace(marks) {
  const rises = [true, false].map((roman) => marks.filter(({ number }) => number.roman === roman)).filter((list) => list.length).map(longestRise)
  return marks.filter((mark) => mark.number.roman && mark.element.first === 0 || rises.some((rise) => rise.has(mark)))
}

function choose(files, listed) {
  const of = (test, label = () => null) => inOrder([...files].flatMap(([name, file]) => file.elements.flatMap((element) => (test(element, name) ? [markOf(name, file, element, label(element, name))] : []))), files)
  const targets = new Map(listed.filter(({ label }) => label).map(({ name, id, label }) => [`${name}#${id}`, label]))
  const labelAt = ({ id, attributes, tag }, name) => targets.get(`${name}#${id}`) ?? (tag === 'a' ? targets.get(`${name}#${attributes.name}`) : undefined) ?? (tag === 'body' ? targets.get(`${name}#`) : undefined)
  const typed = ({ type }) => /\b(?:pagebreak|doc-pagebreak)\b/.test(type)
  const isMarker = ({ tag }) => tag === 'a' || tag === 'span' || tag === 'div'
  const kinds = new Map()
  for (const { elements } of files.values()) for (const element of elements) if (isMarker(element) && kindOf(element)) kinds.set(kindOf(element), (kinds.get(kindOf(element)) ?? 0) + 1)
  const usual = [...kinds].sort((a, b) => b[1] - a[1])[0]?.[0]
  const ways = [
    ['list', { isDeclared: true }, () => (targets.size ? of((element, name) => labelAt(element, name) !== undefined, labelAt) : [])],
    ['type', { isDeclared: true }, () => of(typed)],
    ['class', {}, () => of(({ class: names = '', tag }) => CLASS.test(names) && !BLOCKS.has(tag))],
    ['name', { isVague: VAGUE.test(usual ?? '') }, () => (usual ? of((element) => isMarker(element) && kindOf(element) === usual).filter(({ isMark }) => isMark) : [])],
  ]
  for (const [way, how, marksOf] of ways) {
    const marks = marksOf()
    if (isNumbering(marks, { ...how, links: linksTo(marks, files) })) return { way, marks: inPlace(marks).map((mark) => ({ ...mark, label: neat(mark.label) })) }
  }
  return null
}

function linksTo(marks, files) {
  const labels = new Map(marks.filter(({ element }) => nameOf(element)).map(({ name, element, label }) => [`${name}#${nameOf(element)}`, neat(label).toLowerCase()]))
  const found = []
  for (const [name, file] of files) {
    for (const element of file.elements) {
      if (element.tag !== 'a' || !element.attributes.href?.includes('#')) continue
      const label = labels.get(resolve(name, element.attributes.href).join('#'))
      const said = label && /^\s*(\d{1,4})(?:\s*[-–]\s*\d+)?\s*$/.exec(contentOf(file, element))?.[1]
      if (said && /^\d+$/.test(label)) found.push(label - said)
    }
  }
  return found
}

function strays(file, marks) {
  const gone = []
  const linked = new Map()
  for (const { element, label } of marks) for (const id of (element['aria-labelledby'] ?? '').split(/\s+/).filter(Boolean)) linked.set(id, label)
  for (const { element, isShown } of marks) if (isShown) gone.push([element.inner, element.close])
  const all = file.elements
  for (const { element, label } of marks) {
    for (let k = all.indexOf(element) + 1; k < all.length && all[k].at <= element.end + NEAR; k += 1) {
      const other = all[k]
      const isSaid = labelIn(contentOf(file, other))?.toLowerCase() === label.toLowerCase()
      if (isSaid && ('hidden' in other.attributes || /\bhidden\b/.test(file.source.slice(other.at, other.inner)) || linked.get(other.id) === label || CLASS.test(other.class ?? ''))) gone.push([other.inner, other.close])
    }
  }
  return gone
}

const isGone = ({ at, end }, gone) => gone.some(([from, to]) => at >= from && end <= to)

function startIn({ source, texts }, t, gone) {
  const next = texts[t]
  const was = texts.slice(0, t).findLast((text) => !isGone(text, gone))
  const written = source.slice(next.at, next.end)
  const lead = /^(?:\s|&nbsp;|&#160;|&#xa0;)*/i.exec(written)[0].length
  const isBroken = !lead && was?.block === next.block && /[\p{L}\p{N}]$/u.test(was.text) && /^[\p{L}\p{N}]/u.test(next.text)
  const after = isBroken ? /^\S+\s+(?=\S)/.exec(written)?.[0].length : OPENING.exec(written)?.[0].length
  return next.at + (after ?? lead)
}

function spots(files, marks, first, gone) {
  const names = [...files.keys()]
  const signs = new Map(names.map((name) => [name, new Map()]))
  marks.forEach((mark, k) => {
    for (let f = names.indexOf(mark.name), t = mark.isMark ? mark.element.last : mark.element.first; f < names.length; f += 1, t = 0) {
      const file = files.get(names[f])
      const left = gone.get(names[f])
      const next = file.texts.findIndex(({ isBad, block, text, ...where }, i) => i >= t && !isBad && !isGone(where, left) && !(ALOUD.test(text.trim()) && block.letters > text.length) && (block.isHead ? block.letters : block.letters >= LETTERS && !labelIn(text)) && text.trim())
      if (next < 0) continue
      const at = startIn(file, next, left)
      const here = signs.get(names[f])
      here.set(at, (here.get(at) ?? '') + String.fromCodePoint(FIRST + first + k))
      return
    }
  })
  return signs
}

function rewrite({ source }, signs, gone) {
  const cuts = gone.toSorted((a, b) => a[0] - b[0]).filter(([from, to], k, all) => to > from && !all.slice(0, k).some(([low, high]) => from < high && to > low))
  const changes = [...cuts.map(([from, to]) => [from, to, GONE]), ...[...signs].map(([at, sign]) => [at, at, sign])].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  let [at, text] = [0, '']
  for (const [from, to, by] of changes) {
    text += source.slice(at, Math.max(at, from)) + by
    at = Math.max(at, to)
  }
  return text + source.slice(at)
}

export const signsIn = (text) => [...text].flatMap((letter) => (letter.codePointAt(0) >= FIRST && letter !== GONE ? [letter.codePointAt(0) - FIRST] : []))
export const SIGNS = /[\u{100000}-\u{10fffd}]+/gu
export const ROOM = 0xfff0 - MOST

export async function printsOf(archive, first = 0) {
  const outline = await outlineOf(archive)
  if (!outline) return null
  const files = new Map()
  for (const name of outline.spine) {
    const source = files.has(name) ? null : await archive.text(name)
    if (source) files.set(name, read(source.replace(SIGNS, '')))
  }
  let found = null
  for (const name of [...outline.lists, null]) {
    const listed = name ? listIn(name, await archive.text(name) ?? '').map(({ to, label }) => { const [file, id] = resolve(name, to); return { name: file, id, label } }) : []
    if (name && !listed.length) continue
    found = choose(files, listed)
    if (found) break
  }
  if (!found) return null
  const { way, marks } = found
  const gone = new Map([...files].map(([name, file]) => [name, strays(file, marks.filter((mark) => mark.name === name))]))
  const signs = spots(files, marks, first, gone)
  const changed = new Map()
  let taken = 0
  for (const [name, file] of files) {
    taken += gone.get(name).length
    if (gone.get(name).length || signs.get(name).size) changed.set(name, rewrite(file, signs.get(name), gone.get(name)))
  }
  return { way, labels: marks.map(({ label }) => label), changed, taken }
}
