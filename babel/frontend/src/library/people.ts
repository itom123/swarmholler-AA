const ROLE = /\s*[([](auth|authors?|eds?|editors?|hrsg|herausgeber|trans|transl|translators?|illus|comp)\.?[)\]]/gi
const EDITS = /^(?:ed|hrsg|herausgeber)/i
const ENDING = /^(?:(?:[js]r|ii|iii|iv|m\.?\s?d|ph\.?\s?d|d\.?\s?phil|m\.?\s?a|b\.?\s?a|m\.?\s?sc|b\.?\s?sc|esq|dds|rn|jd|mba|s\.?\s?j)\.?)$/i
const RANK = /^(?:(?:Prof(?:essor)?|Dr|Priv|PD|Doz|Dipl)\.?(?:-(?:Doz|Ing)\.)?(?:\s+|(?=[A-Z]))(?:(?:med|phil|rer|nat|habil|h|c|ing|jur|theol|oec|pol|sc|techn|mult|vet|dent)\.\s*)*)+/
const OTHERS = /^(?:et al\.?|and others|u\.\s?a\.)$/i
const LONE_ACCENT = /(\p{L})([\u00a8\u00b4\u0060\u02c6\u02dc\u00b8])/gu
const JOINING: Record<string, string> = { '\u00a8': '\u0308', '\u00b4': '\u0301', '\u0060': '\u0300', '\u02c6': '\u0302', '\u02dc': '\u0303', '\u00b8': '\u0327' }

export type People = { all: string[]; editors: string[] }

export const joinedAccents = (line: string) => line.replace(LONE_ACCENT, (both, letter: string, accent: string) => {
  const one = (letter + JOINING[accent]).normalize('NFC')
  return one.length === 1 ? one : both
})

const withoutRank = (name: string) => {
  const plain = name.replace(RANK, '')
  return /\S\s+\S/.test(plain) ? plain : name
}
const isOneWord = (name: string) => !/[\s.]/.test(name)
const once = (names: readonly string[]) => names.filter((name, i) => names.findIndex((other) => other.toLocaleLowerCase() === name.toLocaleLowerCase()) === i)

function namesOf(group: string): string[] | null {
  if (group.includes(';')) return group.split(';').map((name) => name.trim()).filter((name) => name && !OTHERS.test(name))
  const names: string[] = []
  for (const part of group.split(/,|\s+(?:and|&)\s+/).map((name) => name.trim()).filter(Boolean)) {
    if (OTHERS.test(part)) continue
    if (names.length && ENDING.test(part)) names[names.length - 1] += `, ${part}`
    else names.push(part)
  }
  const short = names.filter(isOneWord).length
  if (names.length === 2 && short) return group.includes(',') && !/\s(?:and|&)\s/.test(group) ? [names.join(', ')] : names
  return names.length > 2 && short * 3 > names.length ? null : names
}

export function peopleIn(line: string): People {
  const all: string[] = []
  const editors: string[] = []
  let from = 0
  const take = (group: string, role: string) => {
    const names = namesOf(group.replace(/^[\s,;]+|[\s,;]+$/g, ''))
    if (!names) return false
    const plain = names.map(withoutRank)
    all.push(...plain)
    if (EDITS.test(role)) editors.push(...plain)
    return true
  }
  const text = joinedAccents(line)
  for (const mark of text.matchAll(ROLE)) {
    if (!take(text.slice(from, mark.index), mark[1])) return { all: [], editors: [] }
    from = mark.index + mark[0].length
  }
  return take(text.slice(from), '') ? { all: once(all), editors: once(editors) } : { all: [], editors: [] }
}
