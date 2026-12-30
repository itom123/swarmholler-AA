import { forDarkPages, isLikeInk } from './ink'
import { ask } from './useNotes'
import type { Hung } from './notebooks'

export type Picture = { light: CanvasImageSource; dark: CanvasImageSource; wide: number; high: number }
export type Placed = { picture: Picture | null; corners: Hung[1]; part: Hung[2] }

const LONGEST = 2048

async function made(type: string, data: string): Promise<Picture> {
  const image = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (letter) => letter.charCodeAt(0))], { type }))
  const share = Math.min(1, LONGEST / Math.max(image.width, image.height))
  const [wide, high] = [image.width, image.height].map((size) => Math.max(1, Math.round(size * share))) as [number, number]
  const sheet = () => Object.assign(document.createElement('canvas'), { width: wide, height: high })
  const light = sheet()
  const pen = light.getContext('2d', { willReadFrequently: true })!
  pen.imageSmoothingQuality = 'high'
  pen.drawImage(image, 0, 0, wide, high)
  image.close()
  const seen = pen.getImageData(0, 0, wide, high)
  if (isLikeInk(seen.data)) return { light, dark: light, wide, high }
  const dark = sheet()
  forDarkPages(seen.data)
  dark.getContext('2d')!.putImageData(seen, 0, 0)
  return { light, dark, wide, high }
}

export async function placed(revision: string, pictures: readonly Hung[] = []): Promise<Placed[]> {
  return Promise.all(pictures.map(async ([name, corners, part]) => {
    const picture = await ask<{ type: string; data: string }>('picture', { revision, name }).then(({ type, data }) => made(type, data)).catch(() => null)
    return { picture, corners, part }
  }))
}
