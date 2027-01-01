import { current, type Item } from '@/proto/store'
import { writersOf } from './beyond'
import { ownFinds, spotOf, type PageFind, type PageLine, type Spot } from './book-pages'
import { jacketOf } from './cloth'
import { artOf, coverPath, USUAL_SHAPE } from './covers'
import { paint } from './jacket'
import { bookAt, indexed, isArrival, itemNamed } from './user-library'

const SMALLEST = 160

export type OwnCard = { id: string; title: string; by: string; line: PageLine; find: PageFind }
type OpenAt = (item: Item, line: string, spot: Spot) => void

export function itemAt(id: string): Item | null {
  const book = bookAt(id, { ...current(), arrivals: [] })
  return book && !isArrival(book) ? book : null
}

export function ownCards(finds: readonly PageFind[], open: string): OwnCard[] {
  const { items, viewerId } = current()
  const shown = itemNamed(open, { items, viewerId })
  return ownFinds(finds, items, viewerId, new Set(shown ? [shown.id] : [])).map(({ item, find }) => {
    const { name, meta } = indexed(item)
    return { id: item.id, title: name, by: writersOf(meta.authors), line: find.line, find }
  })
}

function jacketFor(item: Item, width: number, isWhole: boolean): HTMLCanvasElement {
  const canvas = document.createElement('canvas')
  paint(canvas, jacketOf(item), USUAL_SHAPE, width, !isWhole)
  return canvas
}

export const ownPicture = (id: string) => pictureOf(itemAt(id))

export function pictureOf(item: Item | null, width = SMALLEST, isWhole = false): HTMLElement {
  const art = item && artOf(item)
  if (!item) return document.createElement('canvas')
  if (!art) return jacketFor(item, width, isWhole)
  const picture = Object.assign(new Image(art.width, art.height), { alt: '', decoding: 'async', draggable: false, src: coverPath(item, width) })
  picture.style.backgroundColor = `#${art.tint}`
  picture.addEventListener('error', () => picture.replaceWith(jacketFor(item, width, isWhole)), { once: true })
  return picture
}

export function openOwn(find: PageFind, isLine: boolean, open: OpenAt) {
  const item = itemAt(find.item)
  if (item) open(item, find.line.seek, spotOf(find, isLine))
}
