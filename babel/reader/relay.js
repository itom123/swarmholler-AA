const FRONT = 0

const placeOf = ({ places }, page) => [places[2 * page - 2], places[2 * page - 1]]
const countOf = ({ places }) => places.length / 2
const isAfter = ([block, letter], [other, place]) => block > other || block === other && letter > place

function frontOf(map) {
  let page = 1
  while (page <= countOf(map) && placeOf(map, page)[0] < FRONT) page += 1
  return page - 1
}

function pageWith(map, place) {
  let best = 1
  for (let page = 1; page <= countOf(map); page += 1) if (!isAfter(placeOf(map, page), place)) best = page
  return best
}

export function samePage(was, now, page, place = null) {
  const [last, front] = [countOf(now), frontOf(now)]
  const here = place ?? placeOf(was, Math.min(countOf(was), Math.max(1, page)))
  return here[0] < FRONT ? Math.max(1, Math.min(page, front || 1)) : Math.min(last, pageWith(now, here))
}

const leafWith = (page) => page >> 1

export function carry({ spread = 0, side, bookmarks = [], flagNames = {}, at = {} }, was, now) {
  const isWords = (page) => page <= countOf(was) && placeOf(was, page)[0] >= FRONT
  const first = (leaf) => (leaf > 0 && (isWords(2 * leaf) || !isWords(2 * leaf + 1)) ? 2 * leaf : 2 * leaf + 1)
  const move = (leaf, page = first(leaf)) => samePage(was, now, page, at[leaf])
  const isRight = side === 1 && !at[spread]
  const page = move(spread, isRight ? 2 * spread + 1 : undefined)
  const flags = new Map(bookmarks.map((leaf) => [leaf, leafWith(move(leaf))]))
  return {
    spread: leafWith(page),
    side: side === undefined ? undefined : page % 2,
    bookmarks: [...new Set(flags.values())].sort((a, b) => a - b),
    flagNames: Object.fromEntries(Object.entries(flagNames).map(([leaf, name]) => [flags.get(Number(leaf)) ?? leaf, name])),
  }
}
