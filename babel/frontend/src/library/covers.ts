import type { Item } from '@/proto/store'

const WIDTHS = [160, 320, 640, 1200]
const USUAL = 320

export const LARGEST = 1200

export const USUAL_SHAPE = 2 / 3

export const artOf = ({ file, jacket }: Item) => file.cover ?? jacket ?? null

export const coverPath = (item: Item, width: number) => `/api/v2/items/${item.id}/${item.file.cover ? 'cover' : 'jacket'}/${width}?v=${artOf(item)!.version}`

export function picturesOf(item: Item) {
  const { width } = artOf(item)!
  const wide = WIDTHS.filter((size, at) => at === 0 || WIDTHS[at - 1]! < width)
  return { src: coverPath(item, USUAL), srcSet: wide.map((size) => `${coverPath(item, size)} ${Math.min(size, width)}w`).join(', ') }
}
