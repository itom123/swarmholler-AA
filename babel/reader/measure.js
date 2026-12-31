const LETTERS = /\p{L}/gu

const textOf = (block) => block?.text ?? ''
const letterCount = (text) => text.match(LETTERS)?.length ?? 0

function boxOf(line, sheet) {
  if (line.isDown && Number.isFinite(line.x) && Number.isFinite(line.size)) {
    const tops = (line.boxes ?? []).map((box) => box.y)
    const feet = (line.boxes ?? []).map((box) => box.y + box.w)
    return { x0: line.x - 0.5 * line.size, x1: line.x + 0.5 * line.size, y0: tops.length ? Math.min(...tops) : 0, y1: feet.length ? Math.max(...feet) : 0 }
  }
  const x0 = Number(line.x0)
  const x1 = Number(line.x1)
  if (Number.isFinite(line.y0) && Number.isFinite(line.y1)) return { x0, x1, y0: line.y0, y1: line.y1 }
  if (Number.isFinite(line.y) && Number.isFinite(line.size)) return { x0, x1, y0: line.y - 0.78 * line.size, y1: line.y + 0.12 * line.size }
  if (Number.isFinite(line.base) && Number.isFinite(line.h)) return { x0, x1, y0: sheet.H * (line.base - 0.78 * line.h), y1: sheet.H * (line.base + 0.12 * line.h) }
  return { x0, x1, y0: 0, y1: 0 }
}

function blockOf(line, blocks) {
  if (line.block) return line.block
  return blocks.find((block) => block.lines?.includes(line))
}

function usualSize(lines, blocks, sheet) {
  const sizes = blocks.flatMap((block) => {
    const size = Number(block.h) * sheet.H
    return size > 0 && Number.isFinite(size) ? Array(Math.max(1, Math.ceil(textOf(block).length / 20))).fill(size) : []
  })
  if (sizes.length) return sizes.sort((one, other) => one - other)[sizes.length >> 1]
  const lineSizes = lines.map((line) => Number(line.size)).filter((size) => size > 0 && Number.isFinite(size))
  return lineSizes.length ? lineSizes.sort((one, other) => one - other)[lineSizes.length >> 1] : 0
}

function sameBlock(one, other) {
  return one === other || one && other && one.source === other || one && other && other.source === one
}

function levelOf(line) {
  return line.isDown ? line.x : line.y ?? line.base ?? 0
}

function placed(block, lines, sheet) {
  return lines.some((line) => sameBlock(line.block, block)) || sheet.blocks?.some((one) => sameBlock(one, block))
}

function leftShare(sheet, blocks) {
  const total = blocks.reduce((sum, block) => sum + letterCount(textOf(block)), 0)
  const left = (sheet.left ?? []).reduce((sum, block) => sum + letterCount(textOf(block)), 0)
  return total ? left / total : 0
}

function isOver(one, other, small) {
  return Math.min(one.x1, other.x1) - Math.max(one.x0, other.x0) > 0.6 * small && Math.min(one.y1, other.y1) - Math.max(one.y0, other.y0) > 0.2 * small
}

function keptOf(sheet, blocks) {
  const taken = blocks.flatMap((block) => block?.lines ?? [])
  return (sheet.others ?? []).filter((line) => Number.isFinite(line?.base) && line.h > 0).flatMap((line) => taken
    .filter((one) => one.a < line.b && one.b > line.a)
    .reduce((parts, one) => parts.flatMap(([from, to]) => [[from, Math.min(to, one.x0)], [Math.max(from, one.x1), to]]).filter(([from, to]) => to > from), [[line.x0, line.x1]])
    .map(([from, to]) => ({ size: line.h * sheet.H, box: { x0: from * sheet.W, x1: to * sheet.W, y0: (line.base - 0.7 * line.h) * sheet.H, y1: line.base * sheet.H } })))
}

export function numbersOf(sheet, blocks = sheet.blocks ?? []) {
  const lines = (sheet.lines ?? []).filter((line) => line && !line.isImage)
  const own = blocks ?? []
  const boxes = lines.map((line) => ({ line, box: boxOf(line, sheet), block: blockOf(line, own) }))
  const kept = keptOf(sheet, own)
  const touching = boxes.reduce((sum, one, k) => sum + boxes.slice(k + 1).filter((other) => {
    if (sameBlock(one.block, other.block) && Math.abs(levelOf(one.line) - levelOf(other.line)) < 0.01) return false
    return isOver(one.box, other.box, Math.min(one.line.size ?? 0, other.line.size ?? 0))
  }).length + kept.filter((other) => isOver(one.box, other.box, Math.min(one.line.size ?? 0, other.size))).length, 0)
  const usual = usualSize(lines, own, sheet)
  const giant = boxes.filter(({ line, block }) => (line.size ?? 0) > 1.7 * usual && letterCount(textOf(block)) > 60).length
  const tiny = boxes.filter(({ line, block }) => block?.kind !== 'head' && Number(block?.h) > 0 && line.size < 0.52 * block.h * sheet.H).length
  const outside = boxes.filter(({ box }) => box.x0 < 0 || box.x1 > sheet.W || box.y0 < 0 || box.y1 > sheet.H).length
  const lost = own.filter((block) => !placed(block, lines, sheet) && !(sheet.left ?? []).some((one) => sameBlock(one, block))).length
  return { lines: lines.length, touching, giant, tiny, outside, left: leftShare(sheet, own), lost }
}

export function isSuspicious(numbers) {
  return numbers.touching + numbers.giant + numbers.tiny + numbers.outside + numbers.lost > 0 || numbers.left > 0.25
}
