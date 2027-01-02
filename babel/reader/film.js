export const LONG = 'strip'
export const SHORT = 'tab'
export const PAST = 1.2
export const TALL = 0.5

const NIB = 0.951
const MOST_WORDS = 90
const NEXT_LINE = 0.6
const NEXT_COLUMN = 1.1
const REACHES = 0.02
const BESIDE = 0.012
const MARGIN = 0.9
const STUCK = { least: 0.55, most: 2.2 }
const [OVER, LEAST, APART] = [1.12, 0.6, 0.95]
const SPARE = 0.12
const STEP = 0.1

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
const isDown = ({ stroke }) => stroke.tip === 'across'
const meets = (one, other) => one.x0 <= other.x1 && other.x0 <= one.x1 && one.y0 <= other.y1 && other.y0 <= one.y1

function isOnLineOf(one, other) {
  const [from, to] = isDown(one) ? ['x0', 'x1'] : ['y0', 'y1']
  return Math.abs(one[from] + one[to] - other[from] - other[to]) < one[to] - one[from]
}

function join(pieces, piece) {
  const twin = pieces.find((other) => meets(other, piece) && isOnLineOf(other, piece))
  if (!twin) return pieces.push(piece)
  twin.strokes.push(piece.stroke)
  const [from, to] = isDown(piece) ? ['y0', 'y1'] : ['x0', 'x1']
  Object.assign(twin, { [from]: Math.min(twin[from], piece[from]), [to]: Math.max(twin[to], piece[to]) })
}

function follows(before, piece) {
  if (isDown(before) !== isDown(piece)) return false
  return isDown(piece) ? before.x0 - piece.x1 < NEXT_COLUMN * (piece.x1 - piece.x0) : piece.y0 - before.y1 < NEXT_LINE * (piece.y1 - piece.y0)
}

function runsOf(strokes, place) {
  const boxed = strokes.map((stroke) => ({ stroke, strokes: [stroke], ...boxOf(stroke, place) })).sort((a, b) => isDown(a) - isDown(b) || (isDown(a) ? b.x0 - a.x0 || a.y0 - b.y0 : a.y0 - b.y0 || a.x0 - b.x0))
  const runs = []
  for (const piece of boxed) {
    const run = piece.stroke.tool === LONG && runs.find(({ pieces }) => pieces[0].stroke.tool === LONG && sameInk(pieces[0].stroke, piece.stroke) && follows(pieces.at(-1), piece))
    if (run) join(run.pieces, piece)
    else runs.push({ pieces: [piece] })
  }
  return runs
}

const PAGE = { wide: 13, high: 20 }

function filmOver(piece, pieces, { tall, across }) {
  const { x0, x1, y0, y1 } = piece
  if (isDown(piece)) {
    const [middle, half] = [(x0 + x1) / 2, Math.min(across, OVER * (x1 - x0)) / 2]
    return { x0: middle - half, x1: middle + half, y0, y1 }
  }
  const middle = (y0 + y1) / 2
  const room = Math.min(...pieces.filter((other) => !isOnLineOf(piece, other)).map((other) => Math.abs((other.y0 + other.y1) / 2 - middle)))
  const half = Math.min(tall, APART * room, Math.max(LEAST * tall, OVER * (y1 - y0))) / 2
  return { x0, x1, y0: middle - half, y1: middle + half }
}

function standApart(runs) {
  const down = runs.filter(({ isAcross }) => isAcross)
  for (const [k, { tab }] of down.entries()) {
    const high = tab.y1 - tab.y0
    while (down.slice(0, k).some(({ tab: other }) => tab.y0 < other.y1 && other.y0 < tab.y1)) Object.assign(tab, { y0: tab.y0 + STEP * high, y1: tab.y1 + STEP * high })
  }
  return runs.map(({ isAcross, ...run }) => ({ ...run, y0: run.tab.y0, y1: run.tab.y1 }))
}

export function layOut(strokes, { place, isRight, ends = () => null, column = null, size: { wide, high } = PAGE }) {
  const out = (u) => (isRight ? u : 1 - u)
  const span = (from, to) => (isRight ? { x0: from, x1: to } : { x0: 1 - to, x1: 1 - from })
  const edge = column ? Math.max(out(column.l), out(column.r)) : MARGIN
  const inner = clamp(edge + BESIDE, 1 - STUCK.most / wide, 1 - STUCK.least / wide)
  const real = { tall: TALL / high, across: TALL / wide }
  return standApart(runsOf(strokes.filter(isFilm), place).map(({ pieces }) => {
    const [first] = pieces
    const { stroke } = first
    const isAlong = !isDown(first)
    const middle = isAlong ? (first.y0 + first.y1) / 2 : first.y0 + real.tall / 2
    const reach = Math.max(out(first.x0), out(first.x1))
    const line = ends((first.y0 + first.y1) / 2)
    const isWhole = stroke.tool === LONG && isAlong && reach >= Math.max(...(line ? [out(line.x0), out(line.x1)] : [edge])) - REACHES
    const films = stroke.tool === LONG ? pieces.map((piece) => filmOver(piece, pieces, real)) : []
    const tab = isWhole ? films[0] : { y0: middle - real.tall / 2, y1: middle + real.tall / 2 }
    if (isWhole) Object.assign(tab, span(Math.min(out(first.x0), out(first.x1)), 1))
    else films.push(Object.assign(tab, span(inner, 1)))
    return { strokes: pieces.flatMap((piece) => piece.strokes), films, tab, line, c: stroke.c, words: stroke.t ?? '', isAcross: !isAlong }
  }))
}

const isIn = ({ x0, x1, y0, y1 }, u, v) => u >= x0 && u <= x1 && v >= y0 - SPARE * (y1 - y0) && v <= y1 + SPARE * (y1 - y0)
export const under = (runs, u, v) => runs.find(({ films }) => films.some((film) => isIn(film, u, v))) ?? null
