export const LONG = 'strip'
export const SHORT = 'tab'
export const PAST = 1.15

const NIB = 0.951
const MOST_WORDS = 90
const NEXT_LINE = 0.6
const REACHES = 0.02
const BESIDE = 0.012
const MARGIN = [0.9, 0.965]
const SPARE = 0.12

const clamp = (value, low, high) => Math.min(high, Math.max(low, value))

export const isFilm = ({ tool }) => tool === LONG || tool === SHORT
export const widthFor = (high, place) => high / place / NIB
export const shorten = (words) => (words.length > MOST_WORDS ? `${words.slice(0, MOST_WORDS).replace(/\s+\S*$/, '')}…` : words)

export function boxOf({ pts, w, tip }, place) {
  const [us, vs] = [0, 1].map((way) => pts.filter((_, k) => k % 2 === way))
  const [x0, x1, top, foot] = [Math.min(...us), Math.max(...us), Math.min(...vs), Math.max(...vs)]
  if (tip === 'across') {
    const [middle, half] = [(x0 + x1) / 2, (w * NIB) / 2]
    return { x0: middle - half, x1: middle + half, y0: top, y1: foot }
  }
  const [middle, half] = [vs.reduce((sum, v) => sum + v, 0) / vs.length, (w * NIB * place) / 2]
  return { x0, x1, y0: middle - half, y1: middle + half }
}

const sameInk = (one, other) => String(one.c) === String(other.c)

function runsOf(strokes, place) {
  const boxed = strokes.map((stroke) => ({ stroke, ...boxOf(stroke, place) })).sort((a, b) => a.y0 - b.y0 || a.x0 - b.x0)
  const runs = []
  for (const piece of boxed) {
    const high = piece.y1 - piece.y0
    const run = piece.stroke.tool === LONG && runs.find(({ pieces }) => pieces[0].stroke.tool === LONG && sameInk(pieces[0].stroke, piece.stroke) && piece.y0 - pieces.at(-1).y1 < NEXT_LINE * high)
    if (run) run.pieces.push(piece)
    else runs.push({ pieces: [piece] })
  }
  return runs
}

export function layOut(strokes, { place, isRight, ends = () => null, column = null }) {
  const out = (u) => (isRight ? u : 1 - u)
  const span = (from, to) => (isRight ? { x0: from, x1: to } : { x0: 1 - to, x1: 1 - from })
  const edge = column ? Math.max(out(column.l), out(column.r)) : MARGIN[0]
  const inner = clamp(edge + BESIDE, ...MARGIN)
  return runsOf(strokes.filter(isFilm), place).map(({ pieces }) => {
    const [first] = pieces
    const { stroke, y0, y1 } = first
    const reach = Math.max(out(first.x0), out(first.x1))
    const line = ends((y0 + y1) / 2)
    const isWhole = stroke.tool === LONG && stroke.tip !== 'across' && reach >= Math.max(...(line ? [out(line.x0), out(line.x1)] : [edge])) - REACHES
    const films = stroke.tool === LONG ? pieces.map(({ x0, x1, y0, y1 }) => ({ x0, x1, y0, y1 })) : []
    if (isWhole) Object.assign(films[0], span(Math.min(out(first.x0), out(first.x1)), 1))
    else films.push({ ...span(inner, 1), y0, y1 })
    return { strokes: pieces.map((piece) => piece.stroke), films, y0, y1, c: stroke.c, a: stroke.a, words: stroke.t ?? '' }
  })
}

const isIn = ({ x0, x1, y0, y1 }, u, v) => u >= x0 && u <= x1 && v >= y0 - SPARE * (y1 - y0) && v <= y1 + SPARE * (y1 - y0)
export const under = (runs, u, v) => runs.find(({ films }) => films.some((film) => isIn(film, u, v))) ?? null

export function paint(pen, runs, wide, high) {
  for (const { films, c, a } of runs) {
    for (const { x0, x1, y0, y1 } of films) {
      const [x, y, w, h] = [x0 * wide, y0 * high, (x1 - x0) * wide, (y1 - y0) * high]
      const hair = Math.max(1, 0.035 * h)
      pen.save()
      pen.globalAlpha = a
      pen.fillStyle = `rgb(${c})`
      pen.fillRect(x, y, w, h)
      pen.globalAlpha = 0.3 * a
      pen.fillStyle = `rgb(${c.map((value) => Math.round(0.5 * value))})`
      pen.fillRect(x, y + h - hair, w, hair)
      if (x0 > 0.001) pen.fillRect(x, y, hair, h - hair)
      if (x1 < 0.999) pen.fillRect(x + w - hair, y, hair, h - hair)
      pen.restore()
    }
  }
}
