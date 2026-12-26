export type Region = { left: number; top: number; right: number; bottom: number }
export type View = { picture: HTMLCanvasElement; region: Region; box: Region }

const SAMPLE = 2
const STROKE = 18
const STROKES = 8
const LINES = 3
const SPREAD = 0.15
const LEAST = 60

function strokesIn(data: Uint8ClampedArray, start: number, columns: number): number[] {
  const strokes: number[] = []
  let before = 0
  for (let column = 0; column < columns; column += 1) {
    const at = 4 * (start + column)
    const light = 0.3 * data[at] + 0.59 * data[at + 1] + 0.11 * data[at + 2]
    if (column && Math.abs(light - before) > STROKE) strokes.push(column)
    before = light
  }
  return strokes
}

export function findPrint(views: View[]): boolean[] {
  const sizes = views.map(({ box }) => [Math.round((box.right - box.left) / SAMPLE), Math.round((box.bottom - box.top) / SAMPLE)])
  const width = Math.max(0, ...sizes.map(([w]) => w))
  const height = sizes.reduce((sum, [, h]) => sum + h, 0)
  const paper = width && height ? Object.assign(document.createElement('canvas'), { width, height }).getContext('2d') : null
  if (!paper) return views.map(() => false)
  let foot = 0
  const rows = views.map(({ picture, region, box }, k) => {
    const [w, h] = sizes[k]
    const scale = picture.width / (region.right - region.left)
    const top = foot
    foot += h
    paper.drawImage(picture, (box.left - region.left) * scale, (box.top - region.top) * scale, (box.right - box.left) * scale, (box.bottom - box.top) * scale, 0, top, w, h)
    return [top, foot]
  })
  const { data } = paper.getImageData(0, 0, width, height)
  return rows.map(([top, bottom], k) => {
    const [columns] = sizes[k]
    const spread = Math.max(LEAST, Math.min(SPREAD * innerHeight, (2 / 3) * columns * SAMPLE)) / SAMPLE
    let lines = 0
    for (let row = top; row < bottom; row += 1) {
      const strokes = strokesIn(data, row * width, columns)
      if (strokes.length >= STROKES && strokes.at(-1)! - strokes[0] >= spread) lines += 1
    }
    return lines >= LINES
  })
}
