const LANGUAGES = new Intl.DisplayNames(['en'], { type: 'language', fallback: 'none' })
const CODE = /^[a-z]{2,3}(?:-[a-z]{2,4})?$/i
const NO_LANGUAGE = /^(?:other|unknown|none|und|mis|zxx)$/i
const NO_TYPE = /^(?:other|unknown)$/i
const LINE_BREAK = /<br\s*\/?>/gi
const TAG = /<\/?(?:p|b|i|u|em|strong|italic|sub|sup|span|div|font|small|scp)(?:\s+[\w:-]+=[^<>]*)?\s*\/?>/gi
const FIRST_AUTHORS = 3
const LETTERS = [...'abcdefghijklmnopqrstuvwxyz']
const CODES = new Map<string, string>()

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

function languageOf(word: string): string {
  if (NO_LANGUAGE.test(word)) return ''
  return CODE.test(word) ? LANGUAGES.of(word) ?? word.toUpperCase() : sentence(word)
}

export const languageName = (value: string) => value.split(/[;,/|]/).map((word) => languageOf(word.trim())).filter(Boolean).join(', ')

export function languageCode(names: string): string {
  if (!CODES.size) {
    for (const code of [...LETTERS.flatMap((first) => LETTERS.map((second) => first + second)), 'zh-Hans', 'zh-Hant']) {
      const name = LANGUAGES.of(code)
      if (name) CODES.set(name, Intl.getCanonicalLocales(code)[0])
    }
  }
  return CODES.get(names.split(',')[0]) ?? ''
}

export function typeName(value: string): string {
  const type = value.replace(/_/g, ' ').replace(/^book\b/i, '').trim()
  return NO_TYPE.test(type) ? '' : sentence(type)
}

export const plainTitle = (value: string) => value.replace(LINE_BREAK, ' ').replace(TAG, '').replace(/\s+/g, ' ').trim()

export function shortAuthors(line: string, words: readonly string[]): string {
  const names = line.split(';').map((name) => name.trim()).filter(Boolean)
  if (names.length <= FIRST_AUTHORS + 1) return line
  const asked = names.slice(FIRST_AUTHORS).filter((name) => words.some((word) => name.toLowerCase().includes(word)))
  return `${[...names.slice(0, FIRST_AUTHORS), ...asked.slice(0, FIRST_AUTHORS)].join('; ')}; et al.`
}
