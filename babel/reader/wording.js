const AGAIN_MS = { busy: 5000, refused: 20_000, unavailable: 20_000 }
const LOST_MS = [1500, 4000, 10_000, 30_000]
const BREATH_MS = 120
const MOST_LETTERS = 36_000
const MOST_PIECES = 150
const STOPPED = new Set(['limit'])

const nameOf = ({ kind, text }) => `${kind}\u001f${text.join('\u001e')}`
const lettersIn = ({ text }) => text.reduce((sum, { length }) => sum + length, 0)

export function parcels(pieces) {
  const found = []
  let letters = Infinity
  for (const piece of pieces) {
    const own = lettersIn(piece)
    if (letters + own > MOST_LETTERS || found.at(-1).length >= MOST_PIECES) {
      found.push([])
      letters = 0
    }
    found.at(-1).push(piece)
    letters += own
  }
  return found
}

export function wording({ ask, pause, say = () => {} }) {
  const known = new Map()
  const under = (to) => {
    if (!known.has(to)) known.set(to, new Map())
    return known.get(to)
  }

  async function bringParcel(all, { book, to, at, ahead, fresh, late, isWanted }) {
    const texts = under(to)
    let left = all
    let more = { ...(fresh ? { fresh } : {}), ...(late ? { late } : {}) }
    let lost = 0
    while (left.length && isWanted()) {
      let answer = null
      try {
        answer = await ask({ book, to, at, ahead, pieces: left, ...more })
      } catch (failure) {
        if (failure.status && failure.status < 500 && failure.status !== 429) throw failure
        if (failure.code === 'disabled' || lost >= LOST_MS.length) throw failure
        await pause(LOST_MS[lost])
        lost += 1
        continue
      }
      lost = 0
      more = {}
      for (const [at, text] of Object.entries(answer.texts)) texts.set(nameOf(left[at]), text)
      left = answer.waiting.map((at) => left[at])
      if (!left.length) break
      if (answer.trouble) {
        say(answer.message, answer.trouble)
        if (STOPPED.has(answer.trouble)) return false
        await pause(AGAIN_MS[answer.trouble] ?? AGAIN_MS.busy)
      } else await pause(BREATH_MS)
    }
    return !left.length
  }

  return {
    of: (to, piece) => known.get(to)?.get(nameOf(piece)) ?? null,
    async bring(pieces, how) {
      const texts = under(how.to)
      const missing = [...new Map(pieces.map((piece) => [nameOf(piece), piece])).entries()].filter(([name]) => how.fresh || how.late || !texts.has(name)).map(([, piece]) => piece)
      const done = await Promise.all(parcels(missing).map((parcel) => bringParcel(parcel, how)))
      return done.every(Boolean)
    },
    forget: () => known.clear(),
  }
}
