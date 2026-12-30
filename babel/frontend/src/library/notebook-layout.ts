import type { SheetSize } from './notebooks'

export type Box = { left: number; top: number; width: number; height: number }
export type Laid = Box & { isFolded: boolean }

const SCREEN = 4 / 3
export const FOLD_AT = 2.4
const [NARROW, USUAL] = [96, 148]
const [SMALL_GAP, GAP] = [12, 22]
const MOST_COLUMNS = 14
const PHONE = 640

export function layOut(pages: readonly SheetSize[], room: number): { boxes: Laid[]; height: number } {
  const [least, gap] = room < PHONE ? [NARROW, SMALL_GAP] : [USUAL, GAP]
  const columns = Math.max(2, Math.min(MOST_COLUMNS, Math.floor((room + gap) / (least + gap))))
  const width = Math.min((room - gap * (columns - 1)) / columns, least * 1.35)
  const used = Math.min(columns, pages.length)
  const start = (room - used * width - (used - 1) * gap) / 2
  const most = width * SCREEN * FOLD_AT
  const boxes: Laid[] = []
  let top = 0
  for (let at = 0; at < pages.length; at += columns) {
    let tallest = 0
    pages.slice(at, at + columns).forEach(({ wide, high }, column) => {
      const whole = (width * high) / wide
      const height = Math.min(whole, most)
      tallest = Math.max(tallest, height)
      boxes.push({ left: start + column * (width + gap), top, width, height, isFolded: whole > most + 1 })
    })
    top += tallest + gap
  }
  return { boxes, height: Math.max(0, top - gap) }
}

const [PEEK, CLOSE, SIDE] = [64, 44, 12]
const LARGEST = 0.68

export type Reading = { room: number; tall: number; width: number; edge: number; gap: number }

export function readingIn(room: number, tall: number): Reading {
  const width = Math.round(room < PHONE ? room - 2 * SIDE : Math.min(room * 0.72, Math.max(560, tall * 0.92), 940))
  const edge = (room - width) / 2
  return { room, tall, width, edge, gap: room < PHONE ? 2 * SIDE : Math.max(CLOSE, edge - PEEK) }
}

export const sheetWidth = ({ wide }: SheetSize, { width }: Reading) => Math.round(Math.min(width, wide * LARGEST))

export const [ZOOM_LEAST, ZOOM_MOST, ZOOM_CLOSE] = [1, 4, 2.2]
const SNAP = 1.06

export const zoomed = (zoom: number): number => {
  const held = Math.min(ZOOM_MOST, Math.max(ZOOM_LEAST, zoom))
  return held < SNAP ? ZOOM_LEAST : held
}
