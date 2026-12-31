const HAN = /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uff60]/
const HANGUL = /[\uac00-\ud7af]/
const LETTER = /[\p{L}\p{N}]/u
const CASED = /\p{Lu}|\p{Ll}/u
const HYPHENS = /[-\u2010-\u2015\u00ad¬]/
const BROKEN = /[-\u2010\u00ad¬]/
const QUOTES = /['’‘ʼ`´]/
const DOTS = /[·・‧•]/
const FRAMES = /^[《〈「『“"«‹\s]+|[》〉」』”"»›\s]+$/gu
const PARTICLES = new Set(['de', 'du', 'des', 'di', 'da', 'do', 'dos', 'del', 'della', 'von', 'zu', 'van', 'der', 'den', 'la', 'le', 'al', 'el', 'bin', 'ibn', 'ben', 'y', 'of', 'the', 'and'])
const TITLES = new Set(['jr', 'sr', 'ii', 'iii', 'iv', 'esq', 'phd', 'md'])
const BENDS = new Set(['ru', 'uk', 'pl', 'cs', 'el', 'hu', 'fi', 'tr', 'la', 'ro', 'hr', 'sr', 'sk'])
const LEANS = new Set(['ar', 'he', 'fa'])
const VOWEL_END = /[aeiouyаеиоуыэюяьйαεηιουω]$/iu
const LEAST_BENT = 4
const SHORT_BENT = /^\p{Script=Cyrillic}{2}[ая]$/u
const LEAST_FAMILY = 4
const LEAST_PLURAL = 4
const NAMED = new Set(['person', 'place', 'group', 'work'])

const plains = new Map()
function plainOf(letter) {
  if (letter < '\u00c0') return letter
  let plain = plains.get(letter)
  if (plain === undefined) plains.set(letter, plain = letter.normalize('NFD').replace(/\p{M}/gu, '').normalize('NFC') || letter)
  return plain
}

export function running(text) {
  let plain = ''
  const at = []
  const put = (letters, spot) => { for (const letter of letters) { plain += letter; for (let k = 0; k < letter.length; k += 1) at.push(spot) } }
  for (let i = 0; i < text.length; i += 1) {
    const code = text.codePointAt(i)
    const letter = String.fromCodePoint(code)
    if (/[\u0300-\u036f\u200b-\u200f\u2060\ufeff]/.test(letter)) continue
    if (BROKEN.test(letter)) {
      const goesOn = /^\s*\n\s*/.exec(text.slice(i + 1, i + 12))
      if (goesOn && LETTER.test(text[i - 1] ?? '')) {
        const next = text[i + 1 + goesOn[0].length] ?? ''
        if (letter === '\u00ad' || /\p{Ll}/u.test(next)) { i += goesOn[0].length; continue }
        put('-', i)
        i += goesOn[0].length
        continue
      }
      if (letter === '\u00ad') continue
    }
    if (/\s/.test(letter)) {
      let end = i + 1
      while (/\s/.test(text[end] ?? '')) end += 1
      const isInside = HAN.test(text[i - 1] ?? '') || HAN.test(text[end] ?? '')
      if (plain && !isInside && end < text.length) put(' ', i)
      i = end - 1
      continue
    }
    put(plainOf(letter), i)
    i += letter.length - 1
  }
  return { plain, at }
}

const keyOf = (text) => [...text].map(plainOf).join('').toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')
const escaped = (letter) => letter.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&')

function letters(word, { isLoose = false } = {}) {
  let made = ''
  for (const letter of [...word].flatMap((one) => [...plainOf(one)])) {
    if (HYPHENS.test(letter)) made += '[-\u2010-\u2015]? ?'
    else if (QUOTES.test(letter)) made += "['’‘ʼ`´]?"
    else if (DOTS.test(letter)) made += '[·・‧• ]?'
    else if (isLoose && !made && letter.toLowerCase() !== letter.toUpperCase()) made += `[${letter.toLowerCase()}${letter.toUpperCase()}]`
    else made += escaped(letter)
  }
  return made
}

function bent(word, language) {
  if (BENDS.has(language) && SHORT_BENT.test(word)) return `${letters(word.slice(0, -1))}(?:[аяыиеую]|[ое][ию])`
  if (!BENDS.has(language) || [...word].length < LEAST_BENT || !CASED.test(word)) return letters(word)
  return `${letters(VOWEL_END.test(word) ? word.slice(0, -1) : word)}\\p{L}{0,3}`
}

function shapeOf(form, { kind, language }) {
  const isEastern = HAN.test(form)
  const words = form.split(/\s+/)
  const isNamed = NAMED.has(kind)
  const isTall = words.some((word) => /\p{Lu}/u.test(word))
  const isLoose = !isNamed || words.length > 1 && isTall
  const own = words.map((word, k) => (BENDS.has(language) ? bent(word, language) : letters(word, { isLoose: !isNamed ? !k && !isTall : isLoose && k < words.length - 1 && words.length > 1 && PARTICLES.has(word.toLowerCase()) }))).join(isEastern ? ' ?' : ' ')
  const isPlural = !isNamed || kind === 'group'
  const tail = isPlural && !BENDS.has(language) && !isEastern && /\p{Script=Latin}$/u.test(form) && form.length >= LEAST_PLURAL ? (/s$/i.test(form) ? '' : '(?:e?s)?') : ''
  const single = tail === '' && isPlural && /[^s]s$/i.test(form) && form.length > LEAST_PLURAL && !BENDS.has(language) ? own.replace(/[sS]$/, 's?') : own
  const capitals = CASED.test(form) && form.length > 1 ? `|${words.map((word) => letters(word.toUpperCase())).join(' ')}` : ''
  return { side: isEastern ? 'han' : HANGUL.test(form) ? 'hangul' : 'other', shape: `${single}${tail}${capitals}` }
}

function sourceOf(shapes, language) {
  const [han, hangul, other] = ['han', 'hangul', 'other'].map((side) => shapes.filter((one) => one.side === side).map(({ shape }) => shape).join('|'))
  const before = LEANS.has(language) ? '(?<=(?:^|[^\\p{L}\\p{N}])\\p{L}{0,3})' : '(?<![\\p{L}\\p{N}])'
  return [han, hangul && `${before}(?:${hangul})`, other && `${before}(?:${other})(?![\\p{L}\\p{N}])`].filter(Boolean).join('|')
}

function turnedRound(name) {
  const words = name.split(' ')
  return words.length > 1 && words.length < 5 && CASED.test(name) ? `${words.at(-1)}, ${words.slice(0, -1).join(' ')}` : null
}

function familyOf(name) {
  const words = name.split(/[ ·・‧]/).filter((word) => !TITLES.has(word.toLowerCase().replace(/\./g, '')))
  const last = words.at(-1)
  return words.length > 1 && (last.length >= LEAST_FAMILY || HAN.test(last) && last.length > 1) && !PARTICLES.has(last.toLowerCase()) ? last : null
}

export const saidBy = (item, isSaid) => (isSaid && item.said ? item.said.name : item.name)

function formsOf(item, isSaid) {
  const { said } = item
  const names = isSaid && said ? [said.name, ...Object.values(said.also ?? {}), ...(CASED.test(item.name) && !CASED.test(said.name) ? [item.name] : [])] : [item.name, ...item.also]
  return [...new Set(names.map((name) => name.replace(FRAMES, '')).filter((name) => LETTER.test(name) && (name.length > 1 || HAN.test(name))))]
}

export function finderOf(items, { language = '', isSaid = false } = {}) {
  const owners = new Map()
  const shapes = new Map()
  const rank = new Map(items.map((item, k) => [item.id, k]))
  const kinds = new Map(items.map((item) => [item.id, item]))
  const claim = (form, item, isWhole) => {
    const key = keyOf(form)
    if (!key) return
    if (!owners.has(key)) owners.set(key, [])
    const list = owners.get(key)
    const known = list.find(({ id }) => id === item.id)
    if (known) known.isWhole ||= isWhole
    else list.push({ id: item.id, isWhole })
    const made = shapeOf(form, { kind: item.kind, language })
    if (!shapes.has(made.shape)) shapes.set(made.shape, { ...made, long: form.length, key })
  }
  const families = new Map()
  for (const item of items) {
    const forms = formsOf(item, isSaid)
    forms.forEach((form, k) => claim(form, item, !k))
    if (item.kind !== 'person' || !forms.length) continue
    const turned = turnedRound(forms[0])
    if (turned) claim(turned, item, true)
    const family = familyOf(forms[0])
    if (family) families.set(keyOf(family), families.has(keyOf(family)) ? null : { family, item })
  }
  const lastWords = new Map()
  for (const item of items) for (const word of new Set(formsOf(item, isSaid).flatMap((form) => form.split(/[ ·・‧]/)).map(keyOf))) lastWords.set(word, (lastWords.get(word) ?? new Set()).add(item.id))
  for (const [key, found] of families) if (found && !owners.has(key) && lastWords.get(key)?.size === 1) claim(found.family, found.item, false)
  const sorted = [...shapes.values()].sort((one, other) => other.long - one.long)
  const all = sorted.length ? new RegExp(sourceOf(sorted, language), 'gu') : null
  const singles = sorted.map(({ shape, key }) => ({ key, own: new RegExp(`^(?:${shape})$`, 'u') }))
  const known = new Map()
  const claimed = (found) => {
    if (!known.has(found)) known.set(found, owners.get(keyOf(found)) ?? owners.get(singles.find(({ own }) => own.test(found))?.key) ?? [])
    return known.get(found)
  }

  function find(text) {
    if (!all) return []
    const { plain, at } = running(text)
    const found = []
    const last = new Map()
    for (const match of plain.matchAll(all)) {
      const own = claimed(match[0])
      if (!own.length) continue
      const [best] = own.length === 1 ? own : [...own].sort((one, other) => (last.get(other.id) ?? -1) - (last.get(one.id) ?? -1) || other.isWhole - one.isWhole || rank.get(one.id) - rank.get(other.id))
      const end = match.index + match[0].length
      if (own.length === 1) last.set(best.id, match.index)
      found.push({ id: best.id, kind: kinds.get(best.id).kind, a: at[match.index], b: at[end - 1] + 1 })
    }
    return found
  }

  return { find, item: (id) => kinds.get(id) ?? null }
}

export function countsOf(item, pages) {
  const forms = formsOf(item, false).sort((one, other) => other.length - one.length)
  if (!forms.length) return pages.map(() => 0)
  const source = sourceOf(forms.map((form) => shapeOf(form, { kind: item.kind, language: '' })), '')
  const all = new RegExp(source.replaceAll(' ?', '\\s*').replaceAll(' ', '\\s+'), 'gu')
  return pages.map((text) => (text ? [...text.normalize('NFD').replace(/\p{M}/gu, '').normalize('NFC').matchAll(all)].length : 0))
}

export function chosen(found, { kinds, mentions = 'first', most = { term: 6, name: 14 }, isNew = () => false }) {
  const shown = found.filter(({ kind }) => kinds.has(kind))
  if (mentions === 'all') return shown
  const seen = new Set()
  const first = shown.filter(({ id }) => !seen.has(id) && seen.add(id))
  const keep = new Set()
  for (const [group, count] of [['term', most.term], ['name', most.name]]) {
    const own = first.filter(({ kind }) => (kind === 'term') === (group === 'term'))
    const worth = (one) => (isNew(one.id) ? 2 : 0) + Math.min(1, (one.b - one.a) / 24)
    for (const one of own.length > count ? [...own].sort((a, b) => worth(b) - worth(a)).slice(0, count) : own) keep.add(one)
  }
  return first.filter((one) => keep.has(one))
}
