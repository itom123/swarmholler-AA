import { jacketWithDesign, type Jacket } from './cloth.ts'
import { initialsOf, languageOf, linesOf, typeface, uprightTitle } from './lettering.ts'
import type { Book } from './user-library.ts'

type Pen = CanvasRenderingContext2D
const WIDTH = 1000
const MEASURE = 800
const CENTRE = 520
const TITLE = [288, 249, 220, 198, 178, 160, 144, 130, 116, 104, 94, 84, 75, 67, 60, 53]
const AUTHOR = [85, 76, 68, 61, 55]

export function inkOf(hex: string) {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255)
  const linear = (v: number) => v < 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b) > 0.18 ? '#182333' : '#fffbee'
}

function typeset(pen: Pen, text: string, face: string, sizes: number[], height: number, leading: number, bold = false) {
  const measure = (line: string) => pen.measureText(line).width
  const first = text.match(/\p{L}/u)?.[0] ?? ''
  const rtl = /[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}]/u.test(first)
  pen.direction = rtl ? 'rtl' : 'ltr'
  for (const size of sizes) {
    pen.font = `${bold ? '700 ' : ''}${size}px ${face}`
    const step = size * leading
    const last = size === sizes.at(-1)
    if (!last && step > height) continue
    const set = linesOf(text, measure, MEASURE, Math.max(1, Math.floor(height / step)), last || size <= 114)
    if (set.shortened && !last) continue
    if (size > 130 && set.lines.length > 1 && set.lines.some((line) => measure(line) < MEASURE * 0.31)) continue
    const font = pen.font
    return {
      height: step * set.lines.length,
      print(y: number, centre = false) {
        pen.font = font
        pen.direction = rtl ? 'rtl' : 'ltr'
        pen.textAlign = centre ? 'center' : 'start'
        for (const line of set.lines) {
          pen.fillText(line, centre ? CENTRE : rtl ? 920 : 120, y + step * 0.77, MEASURE)
          y += step
        }
      },
    }
  }
  throw new Error('No type sizes')
}

export function paint(canvas: HTMLCanvasElement, jacket: Jacket, aspect: number, width: number, small = false) {
  const { cloth, title, author, language, paper, design } = jacket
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
  const serif = `Baskerville, "Baskerville Old Face", "Palatino Linotype", Georgia, ${typeface(lang)}`
  const made = design
  const face = made?.face === 'grotesk' ? 'system-ui, sans-serif' : serif
  const bold = made?.weight === 'bold'
  const align = made?.align === 'end' ? 'end' : made?.align === 'step' ? 'step' : 'start'
  if (small) {
    pen.font = `380px ${serif}`
    pen.textAlign = 'center'
    pen.fillText(initialsOf(title), CENTRE, height * 0.58, MEASURE)
    return
  }
  const top = height * (made?.position === 'low' ? 0.2 : made?.position === 'middle' ? 0.14 : 0.115)
  const bottom = height * (made?.position === 'high' ? 0.84 : 0.91)
  const scale = Math.min(1, 0.88 / aspect)
  const by = typeset(pen, author, 'system-ui, sans-serif', AUTHOR.map((n) => n * scale), height * 0.16, 1.25, true)
  const room = bottom - top - by.height - (author ? height * 0.085 : 0)
  const column = !paper && aspect < 0.9 && uprightTitle(title)
  if (column) {
    const step = Math.min(284, room / column.length)
    pen.font = `${step * 0.88}px ${typeface(lang)}`
    pen.textAlign = 'center'
    const start = top + (room - step * column.length) * 0.4
    column.forEach((letter, at) => pen.fillText(letter, CENTRE, start + step * (at + 0.8)))
    by.print(bottom - by.height, true)
  } else {
    const east = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u.test(title)
    const sizes = TITLE.filter((n) => n <= (paper ? 144 : east ? 220 : made?.scale === 'quiet' ? 180 : made?.scale === 'poster' ? 340 : 288)).map((n) => n * scale)
    const name = typeset(pen, title, face, sizes, room, east ? 1.22 : 1.08, bold)
    name.print(top, align === 'step')
    by.print(paper ? top + name.height + height * 0.06 : bottom - by.height)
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
