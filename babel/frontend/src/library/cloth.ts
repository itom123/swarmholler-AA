import { indexed, isArrival, labelOf, normalizeUploadText, type Book } from './user-library.ts'

const DYES: [string, string, RegExp][] = [
  ['#2444b4', '#b6cdf4', /^(?:science|sciences)$|\b(?:natural sciences?|physics|mathematics|astronomy|mathematiques|physique)\b|^(?:科学|科學|과학)$|物理|数学|數學|天文|수학/u],
  ['#721e3c', '#f3bcbf', /\b(?:literature|fiction|novels?|poetry|litterature|roman|poesie|poesia|literatura)\b|文学|文學|小说|小說|詩|诗|문학|소설/u],
  ['#104332', '#d6eb54', /\b(?:nature|biology|ecology|environment|botany|medicine|biologie|ecologie|medecine)\b|自然|生物|生态|生態|环境|環境|医学|醫學|생물|의학/u],
  ['#6a3826', '#f1f0e9', /\b(?:history|biography|archaeology|histoire|historia|geschichte|biographie)\b|历史|歷史|歴史|传记|傳記|考古|역사/u],
  ['#412873', '#d2c3ee', /\b(?:philosophy|religion|ethics|psychology|philosophie|psychologie|philosophical)\b|哲学|哲學|宗教|心理|伦理|倫理|철학|심리/u],
  ['#19191b', '#dedfdc', /\b(?:politics|political|law|society|sociology|economics|politique|droit|sociologie|economie)\b|政治|经济|經濟|法律|社会|社會|사회|정치/u],
  ['#b21b26', '#ff996e', /\b(?:arts?|design|architecture|music|cinema|painting|photography|musique|kunst)\b|艺术|藝術|芸術|设计|設計|音楽|音乐|音樂|美术|美術|建築|建筑|예술|음악/u],
  ['#004e58', '#91dbd5', /\b(?:computing|computer|technology|engineering|programming|informatics|informatique|software)\b|技术|技術|計算機|计算机|工程|编程|編程|기술|컴퓨터/u],
]

const colourNumber = (word: string) => {
  let n = 17
  for (const letter of word) n = (Math.imul(n, 31) + letter.codePointAt(0)!) >>> 0
  return n
}

const terms = (values: string[]) => [...new Set(values.map((value) => normalizeUploadText(value).normalize('NFC')).filter((word) => word && word !== 'excerpt'))].sort()

function family(subjects: string[], keywords: string[], seed: number) {
  for (const labels of [subjects, keywords]) {
    const votes = DYES.map(([, , pattern]) => labels.filter((label) => pattern.test(label)).length)
    const most = Math.max(...votes)
    if (most) return votes.indexOf(most)
  }
  const first = subjects[0] ?? keywords[0]
  return first ? colourNumber(first) % DYES.length : Math.floor(seed / 45) % DYES.length
}

const known = new WeakMap<Book, Jacket>()

export function jacketOf(book: Book): Jacket {
  const made = known.get(book)
  if (made) return made
  const jacket = design(book)
  known.set(book, jacket)
  return jacket
}

export function jacketWithDesign(book: Book): Jacket {
  const base = jacketOf(book)
  if (!('jacket' in book) || !book.jacket) return base
  const { tone, face, weight, align, position, scale } = book.jacket
  return { ...base, cloth: tone === 'pale' ? shade(base.cloth, 22) : shade(base.cloth, -12), design: { tone, face, weight, align, position, scale } }
}

function design(book: Book) {
  const meta = isArrival(book) ? null : indexed(book).meta
  const { title, authors } = labelOf(book)
  const subjects = terms(meta?.subjects ?? [])
  const keywords = terms(meta?.keywords ?? [])
  const seed = Math.abs(Math.floor(book.coverHue || 0)) % 360
  const [dark, pale] = DYES[family(subjects, keywords, seed)]
  const tone = keywords.length ? colourNumber(keywords.join('|')) : seed
  const paper = book.kind !== 'book'
  const cloth = paper ? '#f6f4ee' : shade(tone % 5 < 2 ? pale : dark, tone % 13 - 6)
  return { title, author: authors.join(', '), language: meta?.language || '', cloth, paper }
}

function shade(hex: string, change: number) {
  return '#' + [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) + change
    return Math.max(0, Math.min(255, channel)).toString(16).padStart(2, '0')
  }).join('')
}

type Design = { tone: 'pale' | 'deep'; face: 'serif' | 'grotesk'; weight: 'regular' | 'bold'; align: 'start' | 'end' | 'step'; position: 'high' | 'middle' | 'low'; scale: 'quiet' | 'display' | 'poster' }

export type Jacket = Readonly<ReturnType<typeof design> & { design?: Design }>
