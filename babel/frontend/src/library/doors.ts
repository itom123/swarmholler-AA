import type { Item } from '@/proto/store'
import { cardsOf, take, writersOf, type FindCard, type Row } from './beyond'
import { jacketNamed } from './cloth'
import { USUAL_SHAPE } from './covers'
import { bestDoor, shortTitle } from './door-choice'
import { paint } from './jacket'
import { itemAt, pictureOf } from './own-books'
import { indexed } from './user-library'

export type Volume = { id: string; title: string; by: string }
export type DoorCard = FindCard & { row: Row }

const PRINT = 320
const SPINE = 160

export function volumesOf(ids: readonly string[]): Volume[] {
  const items = [...new Set(ids.map((id) => itemAt(id)).filter((item): item is Item => item?.deletedAt === null))]
  return items.map((item) => {
    const { name, meta } = indexed(item)
    return { id: item.id, title: name, by: writersOf(meta.authors) }
  })
}

export function doorOf(rows: readonly Row[], isFar: boolean): DoorCard | null {
  const cards = cardsOf(rows, !isFar).map((card, k) => ({ ...card, row: rows[k] }))
  return bestDoor(cards)
}

export const doorPicture = (id: string) => pictureOf(itemAt(id), PRINT, true)
export const doorSpine = (id: string) => pictureOf(itemAt(id), SPINE, true)

export function doorJacket({ title, by, row }: DoorCard): HTMLCanvasElement {
  const canvas = document.createElement('canvas')
  paint(canvas, jacketNamed(shortTitle(title), by, String(row.lang ?? '')), USUAL_SHAPE, PRINT)
  return canvas
}

export function enter(id: string, open: (item: Item) => void) {
  const item = itemAt(id)
  if (item) open(item)
}

export const fetchDoor = (row: Row, isFar: boolean, open: (item: Item) => void) => take(row, open, !isFar)
