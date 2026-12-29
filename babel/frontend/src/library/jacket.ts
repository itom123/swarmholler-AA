import { jacketWithDesign, type Jacket } from './cloth.ts'
import { columnsOf, EAST, initialsOf, languageOf, linesOf, titleParts, typeface } from './lettering.ts'
import type { Book } from './user-library.ts'

type Pen = CanvasRenderingContext2D
type Columns = NonNullable<ReturnType<typeof columnsOf>>
const WIDTH = 1000
const LEFT = 102
const RIGHT = 938
const MEASURE = RIGHT - LEFT
const CENTRE = (LEFT + RIGHT) / 2
const TITLE = [510, 440, 380, 332, 294, 260, 232, 208, 186, 166, 148, 132, 118, 105, 94, 84, 75, 67, 60, 53, 47]
const AUTHOR = [76, 68, 61, 55, 49]
const GROTESK = '"Helvetica Neue", Arial, sans-serif'
const DISPLAY = 'Baskerville, "Baskerville Old Face", "Times New Roman", serif'
const LARGEST = { quiet: 186, display: 294, poster: 510 }
const DROP = { high: 0, middle: 0.5, low: 1 }

export function inkOf(hex: string) {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255)
  const linear = (v: number) => v < 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b) > 0.18 ? '#111214' : '#faf9f4'
}

function setFont(pen: Pen, face: string, size: number, bold: boolean, tight: boolean) {
  pen.font = `${bold ? 700 : 400} ${size}px ${face}`
  pen.letterSpacing = `${tight ? size * (bold ? -0.052 : -0.024) : 0}px`
}

function typeset(pen: Pen, text: string, face: string, sizes: number[], room: number, bold = false, width = MEASURE) {
  const measure = (line: string) => pen.measureText(line).width
  const first = text.match(/\p{L}/u)?.[0] ?? ''
  const rtl = /[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}]/u.test(first)
  const tight = /^[\p{Script=Latin}\p{Script=Cyrillic}\p{Script=Greek}\p{N}\p{P}\p{Z}]+$/u.test(text)
  const leading = tight ? bold ? 0.94 : 1.01 : 1.2
  pen.direction = rtl ? 'rtl' : 'ltr'
  pen.textAlign = 'start'
  for (const size of sizes) {
    setFont(pen, face, size, bold, tight)
    const last = size === sizes.at(-1)
    const limit = Math.max(1, Math.floor(room / (size * leading)))
    const set = linesOf(text, measure, width, limit, last || size <= 105)
    if (!last && (set.shortened || size > room)) continue
    if (size > 130 && set.lines.length > 1 && set.lines.some((line) => measure(line) < width * 0.32 || /^(?:of|an?|in|on|to|du|la|de|le|et)$/i.test(line))) continue
    const metrics = set.lines.map((line) => pen.measureText(line))
    const ascent = Math.max(0, ...metrics.map((m) => m.actualBoundingBoxAscent))
    const descent = Math.max(0, ...metrics.map((m) => m.actualBoundingBoxDescent))
    const step = Math.max(size * leading, ascent + descent + size * 0.06)
    const height = metrics.length ? ascent + descent + step * (metrics.length - 1) : 0
    if (!last && height > room) continue
    return {
      height, size, rtl, shortened: set.shortened,
      print(y: number, align: 'start' | 'end' | 'step' = 'start', inset = 0) {
        setFont(pen, face, size, bold, tight)
        pen.direction = rtl ? 'rtl' : 'ltr'
        pen.textAlign = 'start'
        set.lines.forEach((line, i) => {
          const m = metrics[i]
          const space = MEASURE - m.actualBoundingBoxLeft - m.actualBoundingBoxRight
          const offset = align === 'step' ? i / Math.max(1, set.lines.length - 1) : align === 'end' ? 1 : 0
          const x = LEFT + m.actualBoundingBoxLeft + space * (rtl ? 1 - offset : offset)
          pen.fillText(line, x + (rtl ? -inset : inset), y + ascent + i * step)
        })
      },
    }
  }
  throw new Error('No type sizes')
}

function upright(pen: Pen, { style, columns }: Columns, face: string, top: number, room: number, secondary = false) {
  const rows = Math.max(...columns.map((column) => column.length))
  const hangul = style === 'hangul'
  const gap = hangul ? 1.34 : style === 'kana' ? 1.03 : 1.13
  const size = Math.min(secondary ? 142 : hangul ? 208 : 410, room / (rows * gap), MEASURE / (columns.length * 1.18))
  setFont(pen, face, size, false, false)
  pen.textAlign = 'center'
  const start = !secondary && columns.length === 1 ? (hangul ? 718 : style === 'kana' ? 628 : LEFT + size * 0.6) : RIGHT - size * 0.56
  columns.forEach((column, index) => {
    const x = start - index * size * 1.18
    const y = top + (room - column.length * gap * size) * (secondary ? 1 : hangul ? 0.53 : index ? 0.75 : 0.08)
    column.forEach((letter, at) => pen.fillText(letter, x, y + (at * gap + 0.87) * size))
  })
}

function single(pen: Pen, title: string, face: string, top: number, room: number) {
  pen.textAlign = 'center'
  setFont(pen, face, WIDTH, false, false)
  const m = pen.measureText(title)
  const scale = Math.min(1.45, MEASURE / (m.actualBoundingBoxLeft + m.actualBoundingBoxRight), room / (m.actualBoundingBoxAscent + m.actualBoundingBoxDescent))
  setFont(pen, face, WIDTH * scale, false, false)
  const ink = pen.measureText(title)
  pen.fillText(title, CENTRE + (ink.actualBoundingBoxLeft - ink.actualBoundingBoxRight) / 2, top + (room + ink.actualBoundingBoxAscent - ink.actualBoundingBoxDescent) / 2)
}

export function paint(canvas: HTMLCanvasElement, jacket: Jacket, aspect: number, width: number, small = false) {
  const { cloth, title, author, language, paper, design: made } = jacket
  const height = WIDTH / aspect
  const lang = languageOf(language, title)
  canvas.lang = lang
  canvas.width = width
  canvas.height = Math.round(width / aspect)
  const pen = canvas.getContext('2d')
  if (!pen) return
  pen.scale(width / WIDTH, width / WIDTH)
  pen.fillStyle = cloth
  pen.fillRect(0, 0, WIDTH, height + 2)
  pen.fillStyle = inkOf(cloth)
  const east = EAST.test(title)
  const serifOf = (text: string) => EAST.test(text) ? typeface(lang) : DISPLAY
  const faceOf = (text: string) => made?.face === 'serif' ? serifOf(text) : GROTESK
  const heavy = made?.weight !== 'regular'
  const serif = serifOf(title)
  if (small) {
    single(pen, initialsOf(title), serif, height * 0.14, height * 0.72)
    return
  }
  const top = height * 0.068
  const bottom = height - top
  const scale = Math.min(1, 0.88 / aspect)
  const words = title.trim().split(/\s+/)
  const stack = !paper && !made && !east && words.length >= 4 && words.length <= 7 && words.every((word) => /^[\p{Script=Latin}\p{P}]{1,6}$/u.test(word))
  const by = typeset(pen, author, GROTESK, AUTHOR.map((n) => n * scale), height * 0.16, true, stack ? MEASURE - 98 : MEASURE)
  const room = bottom - top - by.height - (author ? height * 0.066 : 0)
  const largest = made ? LARGEST[made.scale] : TITLE[0]
  const sizes = (max: number) => TITLE.filter((n) => n <= Math.min(max, largest)).map((n) => n * scale)
  const column = !paper && aspect < 0.9 && columnsOf(title, lang)
  const pair = !paper && titleParts(title)
  if (!paper && /^\p{L}\p{M}*$/u.test(title)) {
    single(pen, title, serif, top, room)
    by.print(bottom - by.height, 'end')
  } else if (column) {
    upright(pen, column, serif, top, room)
    by.print(bottom - by.height, column.style === 'han' ? 'end' : 'start')
  } else if (pair) {
    const head = typeset(pen, pair[0], faceOf(pair[0]), sizes(294), room * 0.54, heavy)
    const lower = !EAST.test(pair[0]) && aspect < 0.9 && columnsOf(pair[1], lang)
    if (lower && !head.shortened && lower.style !== 'hangul') {
      head.print(top)
      upright(pen, lower, serif, top + head.height + room * 0.09, room * 0.91 - head.height, true)
      by.print(bottom - by.height)
      return
    }
    const rest = typeset(pen, pair[1], serifOf(pair[1]), sizes(Math.max(84, Math.min(148, head.size * 0.74))), room * 0.9 - head.height)
    if (!head.shortened && !rest.shortened) {
      head.print(top, made?.align)
      rest.print(top + room - rest.height, made?.align ?? 'end')
      by.print(bottom - by.height)
      return
    }
    typeset(pen, title, serif, sizes(148), room).print(top)
    by.print(bottom - by.height)
  } else {
    const bold = made ? heavy : !paper && title.length <= 48
    const name = typeset(pen, title, made || bold ? faceOf(title) : serif, sizes(paper ? 148 : east ? 232 : stack ? 186 : 510), room, bold, stack ? 592 : MEASURE)
    if (paper || stack) {
      const inset = stack ? 98 : 0
      name.print(top, 'start', inset)
      by.print(top + name.height + height * 0.05, 'start', inset)
    } else if (made) {
      name.print(top + Math.max(0, room - name.height) * DROP[made.position], made.align)
      by.print(bottom - by.height)
    } else if (words.length === 1 && !east) {
      by.print(top, 'end')
      name.print(bottom - room + (room - name.height) * 0.32)
    } else {
      name.print(top, bold && !east && !name.rtl && words.length >= 3 ? 'step' : 'start')
      by.print(bottom - by.height)
    }
  }
}

const printing = new WeakMap<Book, { shape: number; print: Promise<Blob | null> }>()

export function printJacket(book: Book, aspect: number) {
  const shape = Math.min(2, Math.max(0.4, aspect))
  const recent = printing.get(book)
  if (recent?.shape === shape) return recent.print
  const canvas = document.createElement('canvas')
  paint(canvas, jacketWithDesign(book), shape, 1024)
  const print = new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.94)).catch(() => null)
  printing.set(book, { shape, print })
  print.finally(() => { if (printing.get(book)?.print === print) printing.delete(book) })
  return print
}
