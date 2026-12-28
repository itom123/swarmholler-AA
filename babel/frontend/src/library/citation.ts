type Cited = {
  kind: string
  title: string
  subtitle?: string
  authors: readonly string[]
  year?: number | null
  publisher?: string
  journalName?: string
  volume?: string
  issue?: string
  pages?: string
  doi?: string
}

export type Citation = { text: string; html: string }

const PARTICLES = new Set(['af', 'av', 'da', 'das', 'de', 'del', 'della', 'den', 'der', 'di', 'dos', 'du', 'la', 'le', 'ten', 'ter', 'van', 'von', 'zu', 'zur'])
const SUFFIX = /^(?:jr|sr)\.?$|^(?:ii|iii|iv)$/i
const LATIN_NAME = /^[\p{Script=Latin}\p{M}.'’\- ]+$/u
const LISTED_WHOLE = 6
const LISTED_FIRST = 3

function surnameFirst(name: string): string {
  const words = name.trim().split(/\s+/)
  if (name.includes(',') || words.length < 2 || !LATIN_NAME.test(name)) return name.trim()
  const suffix = SUFFIX.test(words[words.length - 1]) && words.length > 2 ? words.pop() : undefined
  let at = words.length - 1
  while (at > 1 && PARTICLES.has(words[at - 1])) at -= 1
  return [words.slice(at).join(' '), words.slice(0, at).join(' '), suffix].filter(Boolean).join(', ')
}

function surnameLast(name: string): string {
  const [surname, given, ...rest] = name.split(',').map((part) => part.trim())
  return given ? [`${given} ${surname}`, ...rest].join(', ') : surname
}

export function authorsOf(names: readonly string[]): string {
  const [first, ...others] = names.map((name) => name.trim()).filter(Boolean)
  if (!first) return ''
  const listed = [surnameFirst(first), ...others.map(surnameLast)]
  if (listed.length > LISTED_WHOLE) return `${listed.slice(0, LISTED_FIRST).join(', ')}, et al.`
  return listed.length === 1 ? listed[0] : `${listed.slice(0, -1).join(', ')}, and ${listed[listed.length - 1]}`
}

const stop = (text: string) => (text && !/[.?!]$/.test(text) ? `${text}.` : text)
const escaped = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')

const LISTED_IN_NOTE = 2

function authorsInNote(names: readonly string[]): string {
  const listed = names.map((name) => name.trim()).filter(Boolean).map(surnameLast)
  return listed.length > LISTED_IN_NOTE ? `${listed[0]} et al.` : listed.join(' and ')
}

export function noteOf(work: Cited, page: string): Citation {
  const title = [work.title, work.subtitle].filter(Boolean).join(': ')
  const authors = authorsInNote(work.authors)
  const year = work.year ? String(work.year) : 'n.d.'
  const build = (italic: (text: string) => string, plain: (text: string) => string): string => {
    const lead = authors && plain(`${authors}, `)
    if (work.kind === 'journal' && work.journalName) {
      const issue = [work.volume, work.issue && `no. ${work.issue}`].filter(Boolean).join(', ')
      return `${lead}${plain(`“${/[?!]$/.test(title) ? title : `${title},`}” `)}${italic(work.journalName)}${plain(`${issue && ` ${issue}`} (${year}): ${page}.`)}`
    }
    return `${lead}${italic(title)}${plain(` (${[work.publisher, year].filter(Boolean).join(', ')}), ${page}.`)}`
  }
  return { text: build((text) => text, (text) => text), html: build((text) => `<i>${escaped(text)}</i>`, escaped) }
}

export function citationOf(work: Cited): Citation {
  const title = [work.title, work.subtitle].filter(Boolean).join(': ')
  const authors = stop(authorsOf(work.authors))
  const year = work.year ? String(work.year) : 'n.d.'
  const link = work.doi ? `https://doi.org/${work.doi.replace(/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:)/i, '')}` : ''
  const build = (italic: (text: string) => string, plain: (text: string) => string): string => {
    if (work.kind === 'journal' && work.journalName) {
      const pages = work.pages?.replace(/\s*[-–—]\s*/g, '–')
      const issue = [work.volume, work.issue && `no. ${work.issue}`].filter(Boolean).join(', ')
      const place = [italic(work.journalName), plain(issue)].filter(Boolean).join(' ')
      return [plain(authors), plain(`“${stop(title)}”`), `${place} ${plain(`(${year})${pages ? `: ${pages}` : ''}`)}.`, plain(stop(link))].filter(Boolean).join(' ')
    }
    return [plain(authors), italic(stop(title)), plain(stop([work.publisher, year].filter(Boolean).join(', '))), plain(stop(link))].filter(Boolean).join(' ')
  }
  return { text: build((text) => text, (text) => text), html: build((text) => `<i>${escaped(text)}</i>`, escaped) }
}
