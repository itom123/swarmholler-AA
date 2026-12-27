import type { Item } from '@/proto/store'

const WIDTHS = [160, 320, 640, 1200]
const USUAL = 320

export const LARGEST = 1200

export const USUAL_SHAPE = 2 / 3

export const coverPath = ({ id, file }: Item, width: number) => `/api/v2/items/${id}/cover/${width}?v=${file.cover!.version}`

export function picturesOf(item: Item) {
  const { width } = item.file.cover!
  const wide = WIDTHS.filter((size, at) => at === 0 || WIDTHS[at - 1]! < width)
  return { src: coverPath(item, USUAL), srcSet: wide.map((size) => `${coverPath(item, size)} ${Math.min(size, width)}w`).join(', ') }
}
